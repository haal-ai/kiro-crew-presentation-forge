"""
Visual helpers for the native PPTX renderer.

Mermaid / ECharts / SVG cannot be expressed as editable PowerPoint objects.
We rasterize them with Playwright into PNG picture shapes. Surrounding slide
chrome (titles, bullets, captions, tables) stays native and human-editable.

Requires: playwright (+ chromium installed via `playwright install chromium`).
"""

from __future__ import annotations

import hashlib
import html as html_lib
import io
import json
import re
from pathlib import Path
from typing import Any

from PIL import Image

SCRIPT_DIR = Path(__file__).parent
# tools → render-presentation-slide → presentation-forge
REPO_ROOT = SCRIPT_DIR.parents[1]
ICONS_DIR = SCRIPT_DIR.parent / "icons"
SHARED_IMAGES_DIR = REPO_ROOT / "assets" / "images"
LOGOS_DIR = REPO_ROOT / "assets" / "logos"

_MERMAID_CDN = "https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.min.js"
_ECHARTS_CDN = "https://cdn.jsdelivr.net/npm/echarts@5/dist/echarts.min.js"

# Per-process cache: fingerprint → PNG bytes
_PNG_CACHE: dict[str, bytes] = {}
_BROWSER = None
_PLAYWRIGHT = None


def _theme_is_dark(theme: dict) -> bool:
    bg = str(theme.get("bg", "ffffff")).lstrip("#")
    if len(bg) != 6:
        return True
    r, g, b = int(bg[0:2], 16), int(bg[2:4], 16), int(bg[4:6], 16)
    # relative luminance
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) < 140


def _fp(*parts: str) -> str:
    h = hashlib.sha1()
    for p in parts:
        h.update(p.encode("utf-8", errors="replace"))
        h.update(b"\0")
    return h.hexdigest()


def _ensure_browser():
    global _BROWSER, _PLAYWRIGHT
    if _BROWSER is not None:
        return _BROWSER
    from playwright.sync_api import sync_playwright

    _PLAYWRIGHT = sync_playwright().start()
    _BROWSER = _PLAYWRIGHT.chromium.launch()
    return _BROWSER


def shutdown_visuals() -> None:
    """Close the shared Chromium instance (call at end of a PPTX build)."""
    global _BROWSER, _PLAYWRIGHT
    try:
        if _BROWSER is not None:
            _BROWSER.close()
    except Exception:
        pass
    try:
        if _PLAYWRIGHT is not None:
            _PLAYWRIGHT.stop()
    except Exception:
        pass
    _BROWSER = None
    _PLAYWRIGHT = None


def render_html_to_png(
    body_html: str,
    *,
    width: int = 1600,
    height: int = 900,
    bg: str = "#1a1a2e",
    wait_ms: int = 400,
    wait_selector: str | None = None,
    screenshot_selector: str | None = None,
    device_scale_factor: float = 2.5,
    omit_background: bool = False,
    cache_key: str | None = None,
) -> io.BytesIO | None:
    """Render an HTML body fragment to a cropped PNG buffer."""
    key = cache_key or _fp(
        body_html, str(width), str(height), bg,
        screenshot_selector or "", str(device_scale_factor),
        "omit" if omit_background else "bg",
    )
    if key in _PNG_CACHE:
        return io.BytesIO(_PNG_CACHE[key])

    page_html = f"""<!DOCTYPE html>
<html><head>
<meta charset="utf-8"/>
<style>
  html, body {{
    margin: 0; padding: 0;
    background: {bg};
    width: {width}px; height: {height}px;
    overflow: hidden;
    font-family: "Segoe UI", "Helvetica Neue", Arial, sans-serif;
    -webkit-font-smoothing: antialiased;
  }}
  #stage {{
    width: {width}px; height: {height}px;
    display: flex; align-items: center; justify-content: center;
    box-sizing: border-box; padding: 28px;
  }}
  #stage > * {{ max-width: 100%; max-height: 100%; }}
  .mermaid {{
    display: flex; align-items: center; justify-content: center;
    width: 100%; height: 100%;
  }}
  .mermaid svg {{
    max-width: 100%; max-height: 100%;
    height: auto !important;
  }}
  svg {{ max-width: 100%; max-height: 100%; }}
</style>
</head>
<body><div id="stage">{body_html}</div></body></html>"""

    try:
        browser = _ensure_browser()
        page = browser.new_page(
            viewport={"width": width, "height": height},
            device_scale_factor=device_scale_factor,
        )
        page.set_content(page_html, wait_until="load", timeout=60000)
        if wait_selector:
            page.wait_for_selector(wait_selector, timeout=30000)
        if wait_ms:
            page.wait_for_timeout(wait_ms)
        # Prefer element screenshot (SVG) so we don't bake in empty letterbox
        target = None
        if screenshot_selector:
            try:
                target = page.query_selector(screenshot_selector)
            except Exception:
                target = None
        if target is not None:
            png = target.screenshot(type="png", omit_background=omit_background)
        else:
            png = page.screenshot(
                type="png", full_page=False, omit_background=omit_background
            )
        page.close()
    except Exception as exc:
        print(f"  [pptx_visuals] HTML render failed: {exc}", flush=True)
        return None

    # Trim excess letterboxing while keeping a little padding
    try:
        img = Image.open(io.BytesIO(png)).convert("RGBA")
        # For opaque backgrounds getbbox won't shrink; for SVG screenshots with
        # transparent corners it removes waste so PPTX fit looks tighter.
        bbox = img.getbbox()
        if bbox:
            pad = 16
            l, t, r, b = bbox
            l = max(0, l - pad)
            t = max(0, t - pad)
            r = min(img.width, r + pad)
            b = min(img.height, b + pad)
            # Only crop if we remove meaningful empty margin
            if (r - l) < img.width * 0.98 or (b - t) < img.height * 0.98:
                img = img.crop((l, t, r, b))
        out = io.BytesIO()
        img.save(out, format="PNG", optimize=True)
        data = out.getvalue()
    except Exception:
        data = png

    _PNG_CACHE[key] = data
    return io.BytesIO(data)


def _mermaid_theme_vars(theme: dict) -> dict[str, str]:
    """Match HTML renderer's Mermaid themeVariables so PPTX diagrams look finished."""
    dark = _theme_is_dark(theme)
    accent = "#" + str(theme.get("accent", "00b4d8")).lstrip("#")
    accent2 = "#" + str(theme.get("accent2", "7c4dff")).lstrip("#")
    text = "#" + str(theme.get("text", "e0e0e0" if dark else "1a1a2e")).lstrip("#")
    bg = "#" + str(theme.get("bg", "1a1a2e" if dark else "ffffff")).lstrip("#")
    line = "#" + str(theme.get("mermaid_line_color",
                               theme.get("subheading", "94a3b8" if dark else "666666"))).lstrip("#")
    node_bg = "#" + str(theme.get("mermaid_node_bg",
                                  "1e293b" if dark else "f0f6ff")).lstrip("#")
    mm_text = "#" + str(theme.get("mermaid_text", "#ffffff" if dark else text)).lstrip("#")
    return {
        "primaryColor": accent,
        "primaryTextColor": "#ffffff",
        "primaryBorderColor": accent,
        "lineColor": line,
        "secondaryColor": accent2,
        "tertiaryColor": node_bg,
        "signalColor": line,
        "signalTextColor": mm_text,
        "actorTextColor": "#ffffff",
        "actorBkg": accent,
        "actorBorder": accent,
        "actorLineColor": line,
        "noteBkgColor": "#fff8dc" if not dark else "#334155",
        "noteTextColor": "#333333" if not dark else "#f1f5f9",
        "noteBorderColor": "#e0d68a" if not dark else "#64748b",
        "activationBkgColor": "#e8effb" if not dark else "#273549",
        "activationBorderColor": accent,
        "mainBkg": node_bg,
        "nodeBorder": accent,
        "clusterBkg": bg,
        "titleColor": mm_text,
        "edgeLabelBackground": bg,
        "fontFamily": '"Segoe UI", "Helvetica Neue", Arial, sans-serif',
    }


def render_mermaid_to_png(mermaid_code: str, theme: dict,
                          *, width: int = 1920, height: int = 1080) -> io.BytesIO | None:
    """Render Mermaid source to a PNG suitable for a PPTX picture shape."""
    code = (mermaid_code or "").strip()
    if not code:
        return None

    bg = "#" + str(theme.get("bg", "1a1a2e")).lstrip("#")
    vars_ = _mermaid_theme_vars(theme)
    vars_json = json.dumps(vars_, ensure_ascii=False)
    escaped = html_lib.escape(code)
    body = f"""
<script src="{_MERMAID_CDN}"></script>
<pre class="mermaid">{escaped}</pre>
<script>
  mermaid.initialize({{
    startOnLoad: true,
    theme: 'base',
    securityLevel: 'loose',
    themeVariables: {vars_json},
    flowchart: {{ htmlLabels: true, curve: 'basis', padding: 20, useMaxWidth: true }},
    sequence: {{
      actorMargin: 80, messageMargin: 50, useMaxWidth: true,
      mirrorActors: true, showSequenceNumbers: false
    }},
    fontSize: 18
  }});
</script>
"""
    key = _fp("mermaid-v2", code, vars_json, bg, str(width), str(height))
    return render_html_to_png(
        body,
        width=width,
        height=height,
        bg=bg,
        wait_ms=900,
        wait_selector=".mermaid svg",
        screenshot_selector=".mermaid svg",
        device_scale_factor=2.5,
        cache_key=key,
    )


def render_echarts_to_png(option: dict, theme: dict,
                          *, width: int = 1600, height: int = 900) -> io.BytesIO | None:
    """Render an ECharts option dict to PNG via Playwright."""
    if not option:
        return None
    dark = _theme_is_dark(theme)
    bg = "#" + str(theme.get("bg", "1a1a2e")).lstrip("#")
    text = "#" + str(theme.get("text", "e0e0e0" if dark else "1a1a2e")).lstrip("#")
    option_json = json.dumps(option, ensure_ascii=False)
    body = f"""
<script src="{_ECHARTS_CDN}"></script>
<div id="chart" style="width:{width - 48}px;height:{height - 48}px;"></div>
<script>
  const opt = {option_json};
  opt.backgroundColor = opt.backgroundColor || '{bg}';
  opt.textStyle = Object.assign({{ color: '{text}' }}, opt.textStyle || {{}});
  const chart = echarts.init(document.getElementById('chart'), null, {{ renderer: 'canvas' }});
  chart.setOption(opt);
  window.__echartsReady = true;
</script>
"""
    key = _fp("echarts-v2", option_json, bg, str(width), str(height))
    return render_html_to_png(
        body,
        width=width,
        height=height,
        bg=bg,
        wait_ms=600,
        wait_selector="#chart canvas",
        screenshot_selector="#chart",
        device_scale_factor=2.5,
        cache_key=key,
    )


def svg_text_to_png(svg: str, size_px: int = 256, bg: str = "transparent") -> io.BytesIO | None:
    """Rasterize SVG markup (already recoloured, e.g. for a native icon's PNG fallback)."""
    if "viewBox" not in svg and "<svg" in svg:
        w = re.search(r'<svg\b[^>]*\bwidth="(\d+(?:\.\d+)?)', svg)
        h = re.search(r'<svg\b[^>]*\bheight="(\d+(?:\.\d+)?)', svg)
        vb = f'0 0 {w.group(1) if w else 96} {h.group(1) if h else 96}'
        svg = re.sub(r"<svg\b", f'<svg viewBox="{vb}"', svg, count=1)
    transparent = bg == "transparent"
    body = (
        f'<div style="width:{size_px}px;height:{size_px}px;'
        f'display:flex;align-items:center;justify-content:center;">'
        + re.sub(r"<svg\b", f'<svg style="width:{size_px}px;height:{size_px}px"', svg, count=1)
        + "</div>"
    )
    return render_html_to_png(
        body,
        width=size_px + 8,
        height=size_px + 8,
        bg="rgba(0,0,0,0)" if transparent else bg,
        wait_ms=60,
        wait_selector="svg",
        screenshot_selector="svg",
        device_scale_factor=2,
        omit_background=transparent,
        cache_key=_fp("svg-text-v1", svg, str(size_px), bg),
    )


def svg_path_to_png(svg_path: Path, *, size_px: int = 256,
                    bg: str = "transparent") -> io.BytesIO | None:
    """Rasterize an SVG file to PNG (Playwright; no system cairo required)."""
    if not svg_path.exists():
        return None
    svg = svg_path.read_text(encoding="utf-8", errors="replace")
    # Ensure a viewBox so scaling works
    if "viewBox" not in svg and "<svg" in svg:
        svg = re.sub(r"<svg\b", '<svg viewBox="0 0 96 96"', svg, count=1)
    key = _fp("svg-v2", str(svg_path), str(svg_path.stat().st_mtime_ns), str(size_px), bg)
    transparent = bg == "transparent"
    page_bg = "rgba(0,0,0,0)" if transparent else bg
    body = (
        f'<div style="width:{size_px}px;height:{size_px}px;'
        f'display:flex;align-items:center;justify-content:center;">{svg}</div>'
    )
    return render_html_to_png(
        body,
        width=size_px + 8,
        height=size_px + 8,
        bg=page_bg,
        wait_ms=100,
        wait_selector="svg",
        screenshot_selector="svg",
        device_scale_factor=2,
        omit_background=transparent,
        cache_key=key,
    )


def resolve_icon_path(name: str) -> Path | None:
    """Resolve a built-in icon or logo name to an SVG/PNG file."""
    if not name:
        return None
    stem = Path(name).stem
    candidates = [
        ICONS_DIR / "brands" / f"{stem}.png",
        ICONS_DIR / "brands" / f"{stem}.svg",
        ICONS_DIR / f"{stem}.svg",
        ICONS_DIR / f"{stem}.png",
        LOGOS_DIR / f"{stem}.svg",
        LOGOS_DIR / f"{stem}.png",
        LOGOS_DIR / name,
        ICONS_DIR / name,
    ]
    for p in candidates:
        if p.exists() and p.is_file():
            return p
    # fuzzy: github-copilot vs githubcopilot
    compact = stem.replace("-", "").replace("_", "").lower()
    for folder in (LOGOS_DIR, ICONS_DIR):
        if not folder.exists():
            continue
        for p in folder.iterdir():
            if p.stem.replace("-", "").replace("_", "").lower() == compact:
                return p
    return None


def resolve_image_path(ref: str, json_dir: Path | None = None) -> Path | None:
    """Resolve a local image reference the same way the HTML renderer does."""
    if not ref or ref.startswith(("http://", "https://", "data:")):
        return None
    name = Path(ref).name
    stem = Path(ref).stem
    candidates: list[Path] = []
    if json_dir:
        candidates.append(json_dir / ref)
        candidates.append(json_dir / name)
    candidates.extend([
        SHARED_IMAGES_DIR / name,
        SHARED_IMAGES_DIR / ref,
        LOGOS_DIR / name,
        ICONS_DIR / name,
        ICONS_DIR / f"{stem}.svg",
        ICONS_DIR / f"{stem}.png",
        REPO_ROOT / ref,
    ])
    for p in candidates:
        try:
            resolved = p.resolve()
            if resolved.exists() and resolved.is_file():
                return resolved
        except Exception:
            continue
    return None


def image_ref_to_png_buf(ref: str, json_dir: Path | None = None,
                         *, max_edge: int = 1600) -> io.BytesIO | None:
    """Load a local image (or SVG) into a PNG BytesIO for pptx.add_picture."""
    path = resolve_image_path(ref, json_dir)
    if path is None:
        return None
    if path.suffix.lower() == ".svg":
        return svg_path_to_png(path, size_px=min(max_edge, 800))
    try:
        img = Image.open(path).convert("RGBA")
        w, h = img.size
        scale = min(1.0, max_edge / max(w, h))
        if scale < 1.0:
            img = img.resize((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        buf.seek(0)
        return buf
    except Exception as exc:
        print(f"  [pptx_visuals] image load failed ({ref}): {exc}", flush=True)
        return None


def try_native_category_chart(option: dict) -> tuple[str, Any] | None:
    """
    If echarts_option looks like a simple bar/line/pie chart, return
    (chart_kind, CategoryChartData | list) for python-pptx native charts.
    Otherwise return None (caller should rasterize).
    """
    from pptx.chart.data import CategoryChartData

    if not isinstance(option, dict):
        return None

    series_list = option.get("series") or []
    if not series_list:
        return None

    # Pie: series[0].type == pie and data is [{name,value}] or parallel arrays
    s0 = series_list[0] if isinstance(series_list[0], dict) else {}
    stype = (s0.get("type") or option.get("chart_type") or "").lower()

    if stype == "pie":
        data = s0.get("data") or []
        names, values = [], []
        if data and isinstance(data[0], dict):
            for d in data:
                names.append(str(d.get("name", "")))
                values.append(float(d.get("value", 0)))
        elif data:
            # categories from legend / xAxis
            cats = (option.get("legend") or {}).get("data") or []
            xax = option.get("xAxis") or {}
            if isinstance(xax, dict):
                cats = cats or xax.get("data") or []
            names = [str(c) for c in cats] or [str(i) for i in range(len(data))]
            values = [float(v) for v in data]
        if not values:
            return None
        cd = CategoryChartData()
        cd.categories = names[: len(values)]
        cd.add_series(s0.get("name") or "Series", values)
        return ("pie", cd)

    # Bar / line with category axis
    xax = option.get("xAxis")
    if isinstance(xax, list):
        xax = xax[0] if xax else {}
    if not isinstance(xax, dict):
        return None
    cats = xax.get("data")
    if not cats:
        return None

    kinds = {(s.get("type") or stype or "bar").lower() for s in series_list if isinstance(s, dict)}
    if not kinds.issubset({"bar", "line"}):
        return None

    cd = CategoryChartData()
    cd.categories = [str(c) for c in cats]
    for s in series_list:
        if not isinstance(s, dict):
            continue
        vals = s.get("data") or []
        # skip object-form points
        if vals and isinstance(vals[0], dict):
            return None
        nums = []
        for v in vals:
            try:
                nums.append(float(v))
            except (TypeError, ValueError):
                nums.append(0.0)
        # pad / trim to categories
        if len(nums) < len(cats):
            nums.extend([0.0] * (len(cats) - len(nums)))
        cd.add_series(str(s.get("name") or "Series"), nums[: len(cats)])

    kind = "line" if kinds == {"line"} else "bar"
    return (kind, cd)
