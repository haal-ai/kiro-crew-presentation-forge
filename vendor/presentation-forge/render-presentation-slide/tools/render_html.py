"""
PPTX Forge — HTML Presenter Mode
==================================
Renders a self-contained HTML presentation with:
  - Keyboard/click slide navigation (← → Space)
  - CSS transitions between slides
  - Interactive Mermaid diagrams (hover, click)
  - Hover tooltips on any element
  - Speaker notes panel (toggle with N)
  - Annotation panel with localStorage persistence (A)
  - Progress bar
  - Full-screen mode (F)
  - Overview/grid mode (O)
  - Print to PDF via Ctrl+P
  - LibreOffice headless export to PDF / PPTX (--pdf, --pptx)

Same JSON input as render_pptx.py → single .html file output.

Usage:
    python pptx_forge/render_html.py slides.json
    python pptx_forge/render_html.py slides.json -o presentation.html
    python pptx_forge/render_html.py slides.json --theme dark
    python pptx_forge/render_html.py slides.json --open   # open in browser
    python pptx_forge/render_html.py slides.json --pdf    # export PDF via LibreOffice
    python pptx_forge/render_html.py slides.json --pptx   # export PPTX via LibreOffice
"""

import argparse
import base64
import hashlib
import math
import json
import sys
import io
import os
import html as html_mod
import shutil
import subprocess
import tempfile
from pathlib import Path
from portable_assets import custom_theme, normalize_theme

# Force UTF-8 on Windows
if sys.stdout.encoding != "utf-8":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

SCRIPT_DIR = Path(__file__).parent
OUTPUT_DIR = SCRIPT_DIR / "output"
ICONS_DIR = SCRIPT_DIR.parent / "icons"
# Shared asset folders at the bundled renderer root:
# tools/ → render-presentation-slide/ → presentation-forge/
_REPO_ROOT = SCRIPT_DIR.parent.parent
SHARED_LOGOS_DIR = _REPO_ROOT / "assets" / "logos"
SHARED_IMAGES_DIR = _REPO_ROOT / "assets" / "images"

# ── Image embedding ────────────────────────────────────────────────────────────
# Set to the directory of the input JSON before calling build_html() so that
# relative image paths are resolved correctly regardless of where the HTML ends up.
_JSON_DIR: Path = Path(".")


def sanitize_cdn_script_guards(html: str) -> str:
    """Make Mermaid CDN usage safe when the script fails to load.

    Cursor ``about:srcdoc`` previews and some SharePoint viewers block CDNs.
    Bare ``mermaid.initialize(...)`` then throws ``ReferenceError: mermaid is not
    defined`` and breaks the whole deck (including narration). Idempotent.
    """
    # goTo() re-render path
    html = html.replace(
        "if (unrendered.length) {\n"
        "      try { mermaid.run({ nodes: unrendered }); } catch(e) {}",
        "if (unrendered.length && typeof mermaid !== 'undefined') {\n"
        "      try { mermaid.run({ nodes: unrendered }); } catch(e) {}",
    )

    needle = "mermaid.initialize("
    pos = 0
    guard = "if (typeof mermaid !== 'undefined') {\n"
    while True:
        i = html.find(needle, pos)
        if i < 0:
            break
        lookback = html[max(0, i - 96) : i]
        if "typeof mermaid" in lookback:
            pos = i + len(needle)
            continue
        html = html[:i] + guard + html[i:]
        start = i + len(guard)
        paren = html.find("(", start)
        if paren < 0:
            break
        depth = 0
        j = paren
        while j < len(html):
            ch = html[j]
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    end = j + 1
                    if end < len(html) and html[end] == ";":
                        end += 1
                    # Avoid double-closing if already guarded by a later pass
                    after = html[end : end + 4]
                    if not after.lstrip().startswith("}"):
                        html = html[:end] + "\n}" + html[end:]
                        pos = end + 2
                    else:
                        pos = end
                    break
            j += 1
        else:
            break
    return html


def assert_cdn_script_guards(html: str) -> None:
    """Fail the render if any unguarded mermaid.initialize remains."""
    pos = 0
    while True:
        i = html.find("mermaid.initialize(", pos)
        if i < 0:
            return
        lookback = html[max(0, i - 96) : i]
        if "typeof mermaid" not in lookback:
            raise RuntimeError(
                "Unguarded mermaid.initialize() in HTML output — CDN load "
                "failures (Cursor preview / SharePoint) would crash the deck. "
                "sanitize_cdn_script_guards() should have wrapped it."
            )
        pos = i + len("mermaid.initialize(")


def _embed_image(url: str) -> str:
    """Return a self-contained data URI for a local file path, or the original URL unchanged."""
    if not url or url.startswith(("data:", "http://", "https://")):
        return url
    # Resolve relative to JSON directory first, then shared images dir
    candidates = [
        _JSON_DIR / url,
        SHARED_IMAGES_DIR / Path(url).name,
    ]
    for p in candidates:
        try:
            resolved = p.resolve()
            if resolved.exists():
                suffix = resolved.suffix.lower()
                mime = {
                    ".svg": "image/svg+xml",
                    ".png": "image/png",
                    ".jpg": "image/jpeg",
                    ".jpeg": "image/jpeg",
                    ".gif": "image/gif",
                    ".webp": "image/webp",
                }.get(suffix, "image/png")
                b64 = base64.b64encode(resolved.read_bytes()).decode("ascii")
                return f"data:{mime};base64,{b64}"
        except Exception:
            pass
    return url  # fallback: leave as-is

# ── Icons ─────────────────────────────────────────────────────────────────────
# Module-level store, populated once per build_html() call
_ICONS: dict = {}
_THEME_TINTABLE_ICONS: set[str] = set()
_LOGO_ICON_NAMES: set[str] = set()
_LIGHT_SURFACE_LOGO_NAMES: set[str] = {
  "aws",
  "aws-kiro",
  "github-copilot",
  "githubcopilot",
  "github",
  "github-svgrepo-com",
  "github-svgrepo-com (1)",
  "github-text-svgrepo-com",
}

def _load_icons(folder: Path) -> dict:
    """Read all SVGs from folder → {stem: svg_content}."""
    result = {}
    if folder and folder.exists():
        for p in folder.glob("*.svg"):
            result[p.stem] = p.read_text(encoding="utf-8")
    return result


def _load_brand_icons() -> dict:
    result = _load_icons(ICONS_DIR / 'brands')
    if custom_theme().get('wordmark_svg'):
        result['custom-wordmark'] = str(custom_theme()['wordmark_svg'])
    for path in (ICONS_DIR / 'brands').glob('*.png'):
        data = base64.b64encode(path.read_bytes()).decode('ascii')
        result[path.stem] = f'<svg xmlns="http://www.w3.org/2000/svg" width="160" height="160" viewBox="0 0 160 160"><image width="160" height="160" href="data:image/png;base64,{data}"/></svg>'
    return result

import re as _re


def _escape_and_linkify(text: str) -> str:
  """Escape plain text and convert bare HTTP(S)/www URLs into clickable links."""
  if not text:
    return ""
  escaped = html_mod.escape(text)

  def _replace(match):
    url = match.group(0)
    href = url if url.startswith(("http://", "https://")) else f"https://{url}"
    safe_href = html_mod.escape(href, quote=True)
    return (
      f'<a href="{safe_href}" target="_blank" rel="noopener" '
      f'style="color:inherit;text-decoration:underline;text-underline-offset:2px;">{url}</a>'
    )

  return _re.sub(r'(?:https?://|www\.|[A-Za-z0-9.-]+\.[A-Za-z]{2,}/)[^\s<>"]*', _replace, escaped)

# ── Neural TTS defaults ───────────────────────────────────────────────────────
DEFAULT_EDGE_VOICE = "en-US-GuyNeural"

def _merge_svg_root(svg: str, classes: list[str] | None = None, attrs: dict[str, str] | None = None) -> str:
  """Add or replace attributes on the root <svg> tag without touching inner content."""
  classes = [c for c in (classes or []) if c]
  attrs = attrs or {}

  def _replace(match):
    tag = match.group(0)
    if classes:
      cls_match = _re.search(r'class="([^"]*)"', tag)
      if cls_match:
        existing = [c for c in cls_match.group(1).split() if c]
        merged = " ".join(dict.fromkeys(existing + classes))
        tag = tag.replace(cls_match.group(0), f'class="{merged}"', 1)
      else:
        tag = tag[:-1] + f' class="{" ".join(classes)}">'
    for attr, value in attrs.items():
      attr_re = rf'{attr}="[^"]*"'
      if _re.search(attr_re, tag):
        tag = _re.sub(attr_re, f'{attr}="{value}"', tag, count=1)
      else:
        tag = tag[:-1] + f' {attr}="{value}">'
    return tag

  return _re.sub(r"<svg\b[^>]*>", _replace, svg, count=1)


def _normalize_tint_mode(value, default: str = "auto") -> str:
  mode = str(value or default).strip().lower()
  if mode in {"auto", "none", "light", "force"}:
    return mode
  if mode in {"off", "false", "no"}:
    return "none"
  if mode in {"on", "true", "yes", "always"}:
    return "light"
  return default


def _should_tint_icon(name: str, tint_mode: str = "auto") -> bool:
  tint_mode = _normalize_tint_mode(tint_mode)
  if tint_mode in {"light", "force"}:
    return True
  if tint_mode == "none":
    return False
  return name in _THEME_TINTABLE_ICONS


def _should_tint_image(image_url: str, tint_mode: str = "auto") -> bool:
  tint_mode = _normalize_tint_mode(tint_mode)
  if tint_mode in {"light", "force"}:
    return True
  if tint_mode == "none":
    return False
  return False


def _normalize_asset_fit(value, default: str = "auto") -> str:
    fit = str(value or default).strip().lower()
    if fit in {"auto", "icon", "logo"}:
        return fit
    return default


def _resolve_asset_fit(name: str, fit: str = "auto") -> str:
    fit = _normalize_asset_fit(fit)
    if fit != "auto":
        return fit
    if name.startswith("brand-"): return "icon"
    return "logo" if name in _LOGO_ICON_NAMES else "icon"


def _resolve_logo_surface(name: str, surface: str = "auto") -> str:
  surface = str(surface or "auto").strip().lower()
  if surface in {"light", "dark"}:
    return surface
  return "light" if name in _LIGHT_SURFACE_LOGO_NAMES else "dark"


def _should_render_icon_as_image(name: str) -> bool:
  svg = _ICONS.get(name, "")
  if not svg:
    return False
  # Some shared "SVGs" are wrappers around embedded raster images with no stable viewBox.
  # Keeping them as <img> preserves their native geometry better than inlining them.
  return "<image" in svg and "viewBox" not in svg


def _get_icon_image(name: str, size: int = 80, fit: str = "auto") -> str:
  svg = _ICONS.get(name, "")
  if not svg:
    return ""
  asset_fit = _resolve_asset_fit(name, fit=fit)
  if asset_fit == "logo":
    width = int(size * 2.6)
    height = int(size * 1.15)
    classes = "pf-inline-image pf-logo-mark"
  else:
    width = size
    height = size
    classes = "pf-inline-image"
  b64 = base64.b64encode(svg.encode("utf-8")).decode("ascii")
  alt = html_mod.escape(name.replace("-", " ").strip())
  return (
    f'<img src="data:image/svg+xml;base64,{b64}" alt="{alt}" '
    f'class="{classes}" width="{width}" height="{height}">'
  )


def _get_icon_svg(name: str, size: int = 80, tint_mode: str = "auto", fit: str = "auto") -> str:
    """Return a resizable inline SVG for the named icon, or empty string."""
    svg = _ICONS.get(name, "")
    if not svg:
        return ""
    # Inject viewBox="0 0 96 96" if missing so the browser scales the paths
    if "viewBox" not in svg:
        svg = svg.replace("<svg ", '<svg viewBox="0 0 96 96" ', 1)
    attrs = {"preserveAspectRatio": "xMidYMid meet"}
    asset_fit = _resolve_asset_fit(name, fit=fit)
    if size > 0:
        if asset_fit == "logo":
            attrs["width"] = str(int(size * 2.6))
            attrs["height"] = str(int(size * 1.15))
        else:
            attrs["width"] = str(size)
            attrs["height"] = str(size)
    classes = ["pf-inline-svg"]
    if _should_tint_icon(name, tint_mode=tint_mode):
        classes.append("pf-theme-tint")
    if asset_fit == "logo":
        classes.append("pf-logo-mark")
    return _merge_svg_root(svg, classes=classes, attrs=attrs)


def _render_icon_asset(icon_file: str, icon_emoji: str = "", size: int = 80,
                       fit: str = "auto", tint_mode: str = "auto",
                       wrapper_class: str = "") -> str:
    """Render an icon or logo with classes that preserve aspect ratio and readability."""
    if not icon_file:
      if icon_emoji:
        return f'<span style="font-size:{size}px; line-height:1;">{icon_emoji}</span>'
      return ""

    if icon_file == "brand-github": size = min(size, 48)
    asset_fit = _resolve_asset_fit(icon_file, fit=fit)
    asset_markup = _get_icon_image(icon_file, size=size, fit=asset_fit) if _should_render_icon_as_image(icon_file) else _get_icon_svg(icon_file, size=size, tint_mode=tint_mode, fit=asset_fit)
    if not asset_markup:
      return f'<span style="font-size:{size}px; line-height:1;">{icon_emoji}</span>' if icon_emoji else ""

    classes = ["pf-icon-asset", f"pf-icon-asset--{asset_fit}"]
    if asset_fit == "logo":
        classes.append(f'pf-icon-asset--logo-{_resolve_logo_surface(icon_file)}')
    if wrapper_class:
      classes.append(wrapper_class)
    return f'<div class="{" ".join(classes)}" style="--asset-size:{size}px;">{asset_markup}</div>'


# ── Narration mode helpers ────────────────────────────────────────────────────

def _resolve_html_narration_mode(deck: dict, force_browser_tts: bool = False) -> str:
    """Decide whether to embed neural audio ('audio') or use Web Speech API ('browser')."""
    if force_browser_tts:
        return "browser"
    meta = deck.get("meta", {}) or {}
    mode = str(meta.get("narration_mode", "")).strip().lower()
    if mode in {"browser", "webspeech", "web-speech", "speech"}:
        return "browser"
    if mode in {"audio", "embedded-audio", "neural", "edge-tts"}:
        return "audio"
    return "audio"   # default: embedded neural audio for cross-platform consistency


def _resolve_narration_voice(deck: dict, cli_voice: str = "") -> str:
    """Pick the edge-tts voice from CLI flag, deck narrator field, or default."""
    if cli_voice:
        return cli_voice
    narrator = deck.get("narrator")
    if isinstance(narrator, str) and narrator.strip():
        return narrator.strip()
    if isinstance(narrator, dict):
        voice = narrator.get("voice")
        if isinstance(voice, str) and voice.strip():
            return voice.strip()
    return DEFAULT_EDGE_VOICE


async def _edge_tts_to_bytes(text: str, voice: str) -> bytes:
    """Generate MP3 bytes from text using edge-tts (Microsoft neural TTS)."""
    import ssl
    import edge_tts
    import edge_tts.communicate as _comm
    # Corporate proxy uses self-signed cert — disable SSL verification
    _ctx = ssl.create_default_context()
    _ctx.check_hostname = False
    _ctx.verify_mode = ssl.CERT_NONE
    _comm._SSL_CTX = _ctx
    comm = edge_tts.Communicate(text, voice=voice)
    buf = b""
    async for chunk in comm.stream():
        if chunk["type"] == "audio":
            buf += chunk["data"]
    return buf


# ── Control dock icons ────────────────────────────────────────────────────────
# Inline SVG (no external fetch, works offline and under strict CSP). Stroke icons
# follow currentColor so every theme recolours them through CSS alone.
def _pf_svg(body: str) -> str:
    return ('<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" '
            'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" '
            f'focusable="false">{body}</svg>')


_PF_ICONS = {
    "play": _pf_svg('<path d="M7 4.8v14.4a.8.8 0 0 0 1.2.7l11.5-7.2a.8.8 0 0 0 0-1.4L8.2 4.1A.8.8 0 0 0 7 4.8z" fill="currentColor" stroke="none"/>'),
    "pause": _pf_svg('<rect x="6" y="4.5" width="4" height="15" rx="1.2" fill="currentColor" stroke="none"/>'
                     '<rect x="14" y="4.5" width="4" height="15" rx="1.2" fill="currentColor" stroke="none"/>'),
    "stop": _pf_svg('<rect x="6" y="6" width="12" height="12" rx="2.2" fill="currentColor" stroke="none"/>'),
    "captions": _pf_svg('<rect x="3" y="5" width="18" height="14" rx="3"/><path d="M7 15h4M15 15h2M7 11h2M13 11h4"/>'),
    "palette": _pf_svg('<path d="M12 2C6.5 2 2 6.5 2 12s4.5 10 10 10c.93 0 1.65-.75 1.65-1.69 0-.44-.18-.84-.44-1.13'
                       '-.29-.29-.44-.65-.44-1.13a1.64 1.64 0 0 1 1.67-1.67h2c3.05 0 5.55-2.5 5.55-5.55C21.97 6.01 '
                       '17.46 2 12 2z"/><circle cx="13.5" cy="6.5" r="1" fill="currentColor"/>'
                       '<circle cx="17.5" cy="10.5" r="1" fill="currentColor"/><circle cx="8.5" cy="7.5" r="1" '
                       'fill="currentColor"/><circle cx="6.5" cy="12.5" r="1" fill="currentColor"/>'),
    "pencil": _pf_svg('<path d="M21.17 6.81a2.82 2.82 0 0 0-3.99-3.99L3.84 16.17a2 2 0 0 0-.5.83l-1.32 4.35a.5.5 0 '
                      '0 0 .62.62l4.35-1.32a2 2 0 0 0 .83-.5z"/><path d="m15 5 4 4"/>'),
    "keyboard": _pf_svg('<rect x="2" y="5" width="20" height="14" rx="2"/>'
                        '<path d="M6 9h.01M10 9h.01M14 9h.01M18 9h.01M8 13h.01M12 13h.01M16 13h.01M7 16h10"/>'),
    "info": _pf_svg('<circle cx="12" cy="12" r="9.5"/><path d="M12 16v-4.5M12 8h.01"/>'),
}


def _generate_embedded_audio_sources(slides: list, voice: str, narrate: bool) -> list:
    """Generate base64 MP3 data URIs for each slide's narration text.

    Returns a list of strings (one per slide): either a data:audio/mp3;base64,...
    URI or "" if the slide has no narration.
    """
    import asyncio
    import base64

    if not narrate:
        return [""] * len(slides)

    sources = []
    for i, slide in enumerate(slides):
        text = slide.get("narration") or slide.get("notes", "")
        if not text.strip():
            sources.append("")
            continue
        print(f"    Generating audio for slide {i + 1}/{len(slides)}...")
        mp3 = asyncio.run(_edge_tts_to_bytes(text, voice))
        b64 = base64.b64encode(mp3).decode("ascii")
        sources.append(f"data:audio/mp3;base64,{b64}")
    return sources


# ── Themes ────────────────────────────────────────────────────────────────────

# CSS always embedded so the JS cycler can switch between all three themes live.
# Uses body class (theme-dark / theme-light / theme-hc) + !important to beat
# compiled theme CSS and Python-renderer inline styles.
SWITCHABLE_THEME_CSS = """
/* ══ Live-switchable theme overrides ════════════════════════════════════════ */

/* ── CUSTOM ─────────────────────────────────────────────────────────────── */


/* Links in custom captions: bright sky-blue, always readable on dark bg */



/* ── DARK ────────────────────────────────────────────────────────────────── */
body.theme-dark, body.theme-dark .deck { background: #0f172a !important; }
body.theme-dark .slide { background: #0f172a !important; }
body.theme-dark .slide h1, body.theme-dark .slide h2 { color: #38bdf8 !important; }
body.theme-dark .slide h3 { color: #94a3b8 !important; }
/* inline text_color / subheading_color overrides from rendered light source */
body.theme-dark [style*="color:#0f172a"], body.theme-dark [style*="color:#1a1a2e"],
body.theme-dark [style*="color:#212121"], body.theme-dark [style*="color:#2d2d2d"] { color: #f1f5f9 !important; }
body.theme-dark [style*="color:#475569"], body.theme-dark [style*="color:#333333"],
body.theme-dark [style*="color:#37474f"], body.theme-dark [style*="color:#4e342e"] { color: #94a3b8 !important; }
body.theme-dark [style*="color:#1d4ed8"], body.theme-dark [style*="color:#0078d4"],
body.theme-dark [style*="color:#1565c0"], body.theme-dark [style*="color:#e65100"] { color: #38bdf8 !important; }
body.theme-dark [style*="color:#7c3aed"], body.theme-dark [style*="color:#00b4d8"],
body.theme-dark [style*="color:#0277bd"]  { color: #818cf8 !important; }
body.theme-dark .card { background: #1e293b !important; border-color: #334155 !important; }
body.theme-dark .card h3 { color: #94a3b8 !important; }
body.theme-dark .card p, body.theme-dark .card li { color: #cbd5e1 !important; }
body.theme-dark .image-text-visual { background: linear-gradient(180deg, rgba(30,41,59,0.92), rgba(15,23,42,0.92)) !important; border-color: rgba(148,163,184,0.18) !important; box-shadow: inset 0 1px 0 rgba(255,255,255,0.06), 0 20px 50px rgba(0,0,0,0.28) !important; }
body.theme-dark .pf-theme-tint,
body.theme-dark .pf-theme-filter { filter: brightness(0) saturate(100%) invert(96%) sepia(8%) saturate(844%) hue-rotate(176deg) brightness(103%) contrast(97%) drop-shadow(0 10px 24px rgba(0,0,0,0.4)); }
body.theme-dark .pf-icon-asset--logo-light { background:rgba(255,255,255,0.95); border-color:rgba(148,163,184,0.14); }
body.theme-dark .pf-icon-asset--logo-dark { background:linear-gradient(180deg, rgba(15,23,42,0.98), rgba(2,6,23,0.94)); border-color:rgba(148,163,184,0.2); }
body.theme-dark .callout { background: #0f2744 !important; border-left-color: #38bdf8 !important; color: #bae6fd !important; }
body.theme-dark .pros { background: #052e16 !important; border-color: #166534 !important; }
body.theme-dark .pros h3 { color: #4ade80 !important; } body.theme-dark .pros li { color: #bbf7d0 !important; }
body.theme-dark .cons { background: #2d0a0a !important; border-color: #991b1b !important; }
body.theme-dark .cons h3 { color: #f87171 !important; } body.theme-dark .cons li { color: #fecaca !important; }
body.theme-dark .timeline-phase { background: #1e293b !important; }
body.theme-dark .timeline-phase h3, body.theme-dark .timeline-phase li { color: #e2e8f0 !important; }
body.theme-dark .nav-arrow { background: rgba(30,41,59,0.92) !important; color: #94a3b8 !important; border-color: #334155 !important; }
body.theme-dark tr:nth-child(even) td { background: #1e293b !important; }
body.theme-dark .slide-content[style*="linear-gradient"] { background: linear-gradient(135deg,#38bdf8,#818cf8) !important; }
/* Section slide: keep text white on the gradient — must beat the generic h1 color rule above */
body.theme-dark .slide-content[style*="linear-gradient"] h1,
body.theme-dark .slide-content[style*="linear-gradient"] h2 { color: #ffffff !important; }
body.theme-dark .slide-content[style*="linear-gradient"] p { color: rgba(255,255,255,0.9) !important; }
body.theme-dark pre { background: rgba(0,0,0,0.35) !important; }

/* ── LIGHT ───────────────────────────────────────────────────────────────── */
body.theme-light, body.theme-light .deck { background: #f8fafc !important; }
body.theme-light .slide { background: #f8fafc !important; color: #0f172a !important; }
/* Base inherited text: li/td/p get dark text (body has color:#f1f5f9 hardcoded in base CSS) */
body.theme-light .slide li { color: #0f172a !important; }
body.theme-light .slide td { color: #0f172a !important; border-bottom-color: #cbd5e1 !important; }
body.theme-light .slide tr:hover td { background: #e0f2fe !important; }
body.theme-light .slide p { color: #0f172a !important; }
body.theme-light .slide h1, body.theme-light .slide h2 { color: #1d4ed8 !important; }
body.theme-light .slide h3 { color: #475569 !important; }
/* inline text_color / subheading_color overrides from rendered dark source */
body.theme-light [style*="color:#f1f5f9"], body.theme-light [style*="color:#e2e8f0"],
body.theme-light [style*="color:#cbd5e1"] { color: #0f172a !important; }
body.theme-light [style*="color:#c5d5f9"] { color: #475569 !important; }
body.theme-light [style*="color:#94a3b8"], body.theme-light [style*="color:#64748b"],
body.theme-light [style*="color:#6b7280"] { color: #475569 !important; }
body.theme-light [style*="color:#38bdf8"], body.theme-light [style*="color:#0ea5e9"] { color: #1d4ed8 !important; }
body.theme-light [style*="color:#818cf8"], body.theme-light [style*="color:#a78bfa"] { color: #7c3aed !important; }
body.theme-light .card { background: #ffffff !important; border-color: #cbd5e1 !important; }
body.theme-light .card h3 { color: #1d4ed8 !important; }
body.theme-light .card p, body.theme-light .card li { color: #475569 !important; }
body.theme-light .callout { background: #eff6ff !important; border-left-color: #1d4ed8 !important; color: #1e40af !important; }
body.theme-light .pros { background: #f0fdf4 !important; border-color: #bbf7d0 !important; }
body.theme-light .pros h3 { color: #15803d !important; } body.theme-light .pros li { color: #166534 !important; }
body.theme-light .cons { background: #fef2f2 !important; border-color: #fecaca !important; }
body.theme-light .cons h3 { color: #dc2626 !important; } body.theme-light .cons li { color: #991b1b !important; }
body.theme-light .timeline-phase { background: #ffffff !important; box-shadow: 0 2px 8px rgba(0,0,0,0.06) !important; }
body.theme-light .timeline-phase h3, body.theme-light .timeline-phase li { color: #0f172a !important; }
body.theme-light .nav-arrow { background: rgba(255,255,255,0.92) !important; color: #475569 !important; border-color: #cbd5e1 !important; }
body.theme-light tr:nth-child(even) td { background: #f1f5f9 !important; } body.theme-light th { background: #1d4ed8 !important; color: #fff !important; }
body.theme-light .slide-content[style*="linear-gradient"] { background: linear-gradient(135deg,#1d4ed8,#7c3aed) !important; }
/* Section slide: keep text white on gradient — beats the generic h1 color:#1d4ed8 rule */
body.theme-light .slide-content[style*="linear-gradient"] h1,
body.theme-light .slide-content[style*="linear-gradient"] h2 { color: #ffffff !important; }
body.theme-light .slide-content[style*="linear-gradient"] p { color: rgba(255,255,255,0.9) !important; }
body.theme-light pre { background: #f3f4f6 !important; } body.theme-light code { color: #111827 !important; }
body.theme-light .accent-bar { background: linear-gradient(90deg,#1d4ed8,#7c3aed) !important; }
body.theme-light #progress { background: #1d4ed8 !important; }
body.theme-light #notes-panel, body.theme-light #anno-panel { background: #ffffff !important; color: #0f172a !important; }
body.theme-light #search-overlay { background: rgba(200,210,225,0.92) !important; }
body.theme-light #search-input { background: #ffffff !important; color: #0f172a !important; border-color: #1d4ed8 !important; }
body.theme-light .search-result-item { background: #f1f5f9 !important; }
body.theme-light .search-result-item:hover { background: #e0f2fe !important; }
body.theme-light .search-result-title { color: #0f172a !important; }
body.theme-light .canvas-board {
  background:
    radial-gradient(circle at top left, rgba(59,130,246,0.14), transparent 34%),
    radial-gradient(circle at bottom right, rgba(124,58,237,0.12), transparent 28%),
    linear-gradient(180deg, rgba(255,255,255,0.96), rgba(239,246,255,0.9)) !important;
  border-color: rgba(148,163,184,0.28) !important;
  box-shadow: inset 0 1px 0 rgba(255,255,255,0.8), 0 24px 44px rgba(148,163,184,0.18) !important;
}
body.theme-light .canvas-item-inner {
  background: rgba(255,255,255,0.96) !important;
  border-color: rgba(59,130,246,0.24) !important;
  box-shadow: 0 18px 36px rgba(148,163,184,0.24), inset 0 1px 0 rgba(255,255,255,0.8) !important;
  color: #0f172a !important;
}
body.theme-light .canvas-item--accent .canvas-item-inner {
  background: linear-gradient(180deg, rgba(219,234,254,0.98), rgba(191,219,254,0.9)) !important;
  border-color: rgba(59,130,246,0.36) !important;
}
body.theme-light .canvas-item--outline .canvas-item-inner {
  background: rgba(49,46,129,0.58) !important;
  border-color: var(--canvas-accent, #1d4ed8) !important;
  color: #f8fafc !important;
}
body.theme-light .canvas-item-title { color: #0f172a !important; }
body.theme-light .canvas-item--outline .canvas-item-title { color: #f8fafc !important; }
body.theme-light .canvas-item-body { color: #475569 !important; }
body.theme-light .canvas-item--outline .canvas-item-body { color: rgba(248,250,252,0.9) !important; }
body.theme-light .canvas-link-label { stroke: rgba(255,255,255,0.9); }
/* White-transparent panel/row backgrounds → near-invisible on white → flip to dark-transparent */
body.theme-light [style*="rgba(255,255,255,0.04)"] { background: rgba(0,0,0,0.05) !important; }
body.theme-light [style*="rgba(255,255,255,0.03)"] { background: rgba(0,0,0,0.03) !important; }
body.theme-light [style*="rgba(255,255,255,0.05)"] { background: rgba(0,0,0,0.05) !important; }
body.theme-light [style*="rgba(255,255,255,0.08)"] { background: rgba(0,0,0,0.07) !important; }
/* Row/panel borders that use rgba(255,255,255,...) */
body.theme-light [style*="border-bottom:1px solid rgba(255,255,255"] { border-bottom-color: rgba(0,0,0,0.1) !important; }
/* Badge: dark-navy bg + sky-blue text */
body.theme-light [style*="background:#0f1a2e"] { background: #dbeafe !important; }
body.theme-light [style*="color:#60a5fa"] { color: #1e40af !important; }
/* Other inline accent colors not yet covered */
body.theme-light [style*="color:#7c4dff"] { color: #6d28d9 !important; }
body.theme-light [style*="color:#e65100"] { color: #c2410c !important; }
body.theme-light [style*="color:#666"], body.theme-light [style*="color:#888"] { color: #374151 !important; }
/* Links in light captions: dark blue */
body.theme-light .slide a { color: #1d4ed8 !important; text-decoration: underline; text-underline-offset: 3px; }
body.theme-light .slide a:hover { color: #1e40af !important; }
/* Mermaid: custom deck diagrams often use dark node fills. In light mode Mermaid's HTML
   labels can remain dark/black, becoming unreadable. Force node labels light while
   keeping edge labels dark on the white canvas. */
body.theme-light .mermaid .node .label,
body.theme-light .mermaid .nodeLabel,
body.theme-light .mermaid .nodeLabel *,
body.theme-light .mermaid foreignObject .nodeLabel,
body.theme-light .mermaid foreignObject .nodeLabel * { color: #f8fafc !important; fill: #f8fafc !important; }
body.theme-light .mermaid .node text,
body.theme-light .mermaid .node tspan { fill: #f8fafc !important; }
body.theme-light .mermaid .edgeLabel,
body.theme-light .mermaid .edgeLabel *,
body.theme-light .mermaid .edgeLabel span { color: #0f172a !important; fill: #0f172a !important; background: rgba(255,255,255,0.78) !important; }

/* ── HIGH CONTRAST ───────────────────────────────────────────────────────── */
body.theme-hc, body.theme-hc .deck { background: #000 !important; }
body.theme-hc .slide { background: #000 !important; color: #ffffff !important; }
/* Base inherited text */
body.theme-hc .slide li { color: #ffffff !important; }
body.theme-hc .slide td { color: #ffffff !important; border-bottom-color: rgba(255,255,0,0.3) !important; }
body.theme-hc .slide tr:hover td { background: #1a1a00 !important; }
body.theme-hc .slide p { color: #ffffff !important; }
body.theme-hc .slide h1, body.theme-hc .slide h2, body.theme-hc .slide h3 { color: #ffff00 !important; }
/* All inline text colors → white */
body.theme-hc [style*="color:#f1f5f9"], body.theme-hc [style*="color:#e2e8f0"],
body.theme-hc [style*="color:#cbd5e1"], body.theme-hc [style*="color:#94a3b8"],
body.theme-hc [style*="color:#0f172a"], body.theme-hc [style*="color:#1a1a2e"],
body.theme-hc [style*="color:#475569"], body.theme-hc [style*="color:#333333"],
body.theme-hc [style*="color:#212121"], body.theme-hc [style*="color:#2d2d2d"] { color: #ffffff !important; }
body.theme-hc .pf-theme-tint,
body.theme-hc .pf-theme-filter { filter: brightness(0) saturate(100%) invert(100%); }
body.theme-hc .pf-icon-asset--logo-light { background:#ffffff; border-color:#ffff00; box-shadow:none; }
body.theme-hc .pf-icon-asset--logo-dark { background:#000000; border-color:#ffff00; box-shadow:none; }
body.theme-hc .canvas-board { background: #000 !important; border-color: #ffff00 !important; box-shadow:none !important; }
body.theme-hc .canvas-item-inner { background:#111 !important; border-color:#ffff00 !important; color:#fff !important; box-shadow:none !important; }
body.theme-hc .canvas-item-title, body.theme-hc .canvas-item-body { color:#fff !important; }
body.theme-hc .canvas-link-label { stroke:#000; }
/* Accent colors → yellow/cyan */
body.theme-hc [style*="color:#38bdf8"], body.theme-hc [style*="color:#1d4ed8"],
body.theme-hc [style*="color:#0078d4"] { color: #ffff00 !important; }
body.theme-hc [style*="color:#818cf8"], body.theme-hc [style*="color:#7c3aed"] { color: #00ffff !important; }
/* Keep status colors readable */
body.theme-hc [style*="color:#22c55e"] { color: #00ff00 !important; }
body.theme-hc [style*="color:#ef4444"] { color: #ff4444 !important; }
body.theme-hc [style*="color:#f59e0b"] { color: #ffd700 !important; }
body.theme-hc .card { background: #111 !important; border: 2px solid #ffff00 !important; }
body.theme-hc .card h3 { color: #ffff00 !important; }
body.theme-hc .callout { background: #1a1a00 !important; border-left-color: #ffff00 !important; color: #ffff00 !important; }
body.theme-hc .pros { background: #001a00 !important; border-color: #00ff00 !important; }
body.theme-hc .pros h3 { color: #00ff00 !important; } body.theme-hc .pros li { color: #ccffcc !important; }
body.theme-hc .cons { background: #1a0000 !important; border-color: #ff4444 !important; }
body.theme-hc .cons h3 { color: #ff4444 !important; } body.theme-hc .cons li { color: #ffcccc !important; }
body.theme-hc .timeline-phase { background: #111 !important; border-top-color: #ffff00 !important; }
body.theme-hc .timeline-phase h3, body.theme-hc .timeline-phase li { color: #fff !important; }
body.theme-hc .nav-arrow { background: #111 !important; border-color: #ffff00 !important; color: #ffff00 !important; }
body.theme-hc .accent-bar { background: #ffff00 !important; }
body.theme-hc #progress { background: #ffff00 !important; }
body.theme-hc tr:nth-child(even) td { background: #111 !important; }
body.theme-hc th { background: #ffff00 !important; color: #000 !important; }
body.theme-hc .slide-content[style*="linear-gradient"] { background: #000 !important; border: 3px solid #ffff00; }
body.theme-hc .slide-content[style*="linear-gradient"] h1,
body.theme-hc .slide-content[style*="linear-gradient"] h2 { color: #ffff00 !important; }
body.theme-hc .slide-content[style*="linear-gradient"] p { color: #00ffff !important; }
body.theme-hc pre { background: #111 !important; } body.theme-hc code { color: #fff !important; }
body.theme-hc #notes-panel, body.theme-hc #anno-panel { background: #000 !important; color: #fff !important; border-color: #ffff00 !important; }
body.theme-hc #search-input { background: #000 !important; color: #fff !important; border-color: #ffff00 !important; }
body.theme-hc .search-result-item { background: #111 !important; }
body.theme-hc .search-result-item:hover { background: #1a1a00 !important; }
body.theme-hc .search-result-title { color: #fff !important; }
body.theme-hc .search-result-num { color: #ffff00 !important; }
/* White-transparent panel backgrounds → near-black panels */
body.theme-hc [style*="rgba(255,255,255,0.04)"] { background: #0d0d0d !important; outline: 1px solid rgba(255,255,0,0.25) !important; }
body.theme-hc [style*="rgba(255,255,255,0.03)"] { background: #0d0d0d !important; }
body.theme-hc [style*="rgba(255,255,255,0.05)"] { background: #0d0d0d !important; }
body.theme-hc [style*="rgba(255,255,255,0.08)"] { background: #111 !important; }
body.theme-hc [style*="border-bottom:1px solid rgba(255,255,255"] { border-bottom-color: rgba(255,255,0,0.3) !important; }
/* Badge */
body.theme-hc [style*="background:#0f1a2e"] { background: #000 !important; outline: 1px solid #ffff00 !important; }
body.theme-hc [style*="color:#60a5fa"] { color: #ffff00 !important; }
body.theme-hc [style*="color:#7c4dff"] { color: #00ffff !important; }
body.theme-hc [style*="color:#e65100"] { color: #ffd700 !important; }
body.theme-hc [style*="color:#666"], body.theme-hc [style*="color:#888"] { color: #ffffff !important; }
/* Links in high-contrast captions: yellow */
body.theme-hc .slide a { color: #ffd700 !important; text-decoration: underline; text-underline-offset: 3px; }
body.theme-hc .slide a:hover { color: #ffff00 !important; }
"""

THEMES = {'default': {'bg_color': '#ffffff',
             'text_color': '#1a1a2e',
             'heading_color': '#0078d4',
             'subheading_color': '#333333',
             'accent': '#0078d4',
             'accent2': '#00b4d8'},
 'dark': {'bg_color': '#0f172a',
          'text_color': '#f1f5f9',
          'heading_color': '#38bdf8',
          'subheading_color': '#94a3b8',
          'accent': '#38bdf8',
          'accent2': '#818cf8',
          'mermaid_line_color': '#94a3b8',
          'mermaid_node_bg': '#1e293b',
          'mermaid_text': '#f1f5f9',
          'css_overrides': '\n'
                           '/* -- Dark theme overrides: replace hardcoded light surfaces -- */\n'
                           '.card {\n'
                           '  background: #1e293b !important;\n'
                           '  border: 1px solid #334155 !important;\n'
                           '  color: #f1f5f9;\n'
                           '}\n'
                           '.card p, .card li { color: #cbd5e1; }\n'
                           '.card h3 { color: #94a3b8; }\n'
                           '.kp-icon { color: #38bdf8; }\n'
                           '.points-grid .card p { color: #94a3b8 !important; }\n'
                           '\n'
                           'td { color: #f1f5f9; border-bottom: 1px solid #334155; }\n'
                           'tr:nth-child(even) td { background: #1e293b !important; }\n'
                           'tr:hover td { background: #273549 !important; }\n'
                           '\n'
                           '.callout {\n'
                           '  background: #0f2744 !important;\n'
                           '  border-left-color: #38bdf8;\n'
                           '  color: #bae6fd;\n'
                           '}\n'
                           '\n'
                           '.pros {\n'
                           '  background: #052e16 !important;\n'
                           '  border: 1px solid #166534;\n'
                           '}\n'
                           '.pros h3 { color: #4ade80 !important; }\n'
                           '.pros li { color: #bbf7d0; }\n'
                           '\n'
                           '.cons {\n'
                           '  background: #2d0a0a !important;\n'
                           '  border: 1px solid #991b1b;\n'
                           '}\n'
                           '.cons h3 { color: #f87171 !important; }\n'
                           '.cons li { color: #fecaca; }\n'
                           '\n'
                           '.timeline-phase {\n'
                           '  background: #1e293b !important;\n'
                           '  border-top-color: #38bdf8;\n'
                           '}\n'
                           '.timeline-phase h3, .timeline-phase li { color: #e2e8f0; }\n'
                           '.timeline-phase .phase-time { color: #38bdf8; }\n'
                           '\n'
                           '.nav-arrow {\n'
                           '  background: rgba(30,41,59,0.92) !important;\n'
                           '  border-color: #334155 !important;\n'
                           '  color: #94a3b8 !important;\n'
                           '}\n'
                           '\n'
                           '.mermaid .messageText, .mermaid text.messageText { fill: #f1f5f9 !important; }\n'
                           '.mermaid .label, .mermaid text { fill: #f1f5f9; }\n'
                           '\n'
                           '.slide-number { color: #475569; }\n'},
 'warm': {'bg_color': '#fffbf0',
          'text_color': '#2d2d2d',
          'heading_color': '#e65100',
          'subheading_color': '#4e342e',
          'accent': '#e65100',
          'accent2': '#ff8f00'},
 'corporate': {'bg_color': '#f5f5f5',
               'text_color': '#212121',
               'heading_color': '#1565c0',
               'subheading_color': '#37474f',
               'accent': '#1565c0',
               'accent2': '#0277bd'},
 'light': {'bg_color': '#f8fafc',
           'text_color': '#0f172a',
           'heading_color': '#1d4ed8',
           'subheading_color': '#475569',
           'accent': '#1d4ed8',
           'accent2': '#7c3aed',
           'css_overrides': '\n'
                            '.card { background: #ffffff !important; border: 1px solid #cbd5e1 !important; '
                            '}\n'
                            '.card h3 { color: #1d4ed8; }\n'
                            '.card p, .card li { color: #475569; }\n'
                            '.kp-icon { color: #1d4ed8; }\n'
                            '.points-grid .card p { color: #64748b !important; }\n'
                            '\n'
                            'td { color: #0f172a; border-bottom: 1px solid #e2e8f0; }\n'
                            'tr:nth-child(even) td { background: #f1f5f9 !important; }\n'
                            'tr:hover td { background: #e0f2fe !important; }\n'
                            'th { background: #1d4ed8 !important; color: #fff !important; }\n'
                            '\n'
                            '.callout { background: #eff6ff !important; border-left-color: #1d4ed8; color: '
                            '#1e40af; }\n'
                            '\n'
                            '.pros { background: #f0fdf4 !important; border: 1px solid #bbf7d0; }\n'
                            '.pros h3 { color: #15803d !important; }\n'
                            '.pros li { color: #166534; }\n'
                            '\n'
                            '.cons { background: #fef2f2 !important; border: 1px solid #fecaca; }\n'
                            '.cons h3 { color: #dc2626 !important; }\n'
                            '.cons li { color: #991b1b; }\n'
                            '\n'
                            '.timeline-phase { background: #ffffff !important; border-top-color: #1d4ed8; '
                            'box-shadow: 0 2px 8px rgba(0,0,0,0.06); }\n'
                            '.timeline-phase h3, .timeline-phase li { color: #0f172a; }\n'
                            '.timeline-phase .phase-time { color: #1d4ed8; }\n'
                            '\n'
                            '.nav-arrow { background: rgba(255,255,255,0.92) !important; border-color: '
                            '#cbd5e1 !important; color: #475569 !important; }\n'
                            '.slide-number { color: #94a3b8; }\n'
                            '.accent-bar { background: linear-gradient(90deg, #1d4ed8, #7c3aed) !important; '
                            '}\n'},
 'high-contrast': {'bg_color': '#000000',
                   'text_color': '#ffffff',
                   'heading_color': '#ffff00',
                   'subheading_color': '#ffffff',
                   'accent': '#ffff00',
                   'accent2': '#00ffff',
                   'css_overrides': '\n'
                                    '/* High-contrast: pure black bg, white text, yellow/cyan accents */\n'
                                    'html, body, .deck { background: #000 !important; }\n'
                                    '.slide { background: #000 !important; border: 2px solid #333; }\n'
                                    '\n'
                                    'h1, h2, h3 { color: #ffff00 !important; }\n'
                                    'p, li, td, span, div { color: #ffffff; }\n'
                                    '\n'
                                    '.card { background: #111 !important; border: 2px solid #ffff00 '
                                    '!important; }\n'
                                    '.card h3 { color: #ffff00 !important; }\n'
                                    '.card p, .card li { color: #ffffff !important; }\n'
                                    '.kp-icon { color: #00ffff !important; }\n'
                                    '.points-grid .card p { color: #e2e2e2 !important; }\n'
                                    '\n'
                                    'td { color: #fff; border-bottom: 2px solid #444; }\n'
                                    'tr:nth-child(even) td { background: #111 !important; }\n'
                                    'tr:hover td { background: #1f1f00 !important; }\n'
                                    'th { background: #ffff00 !important; color: #000 !important; '
                                    'font-weight: 900; }\n'
                                    '\n'
                                    '.callout { background: #1a1a00 !important; border-left: 4px solid '
                                    '#ffff00; color: #ffff00; }\n'
                                    '\n'
                                    '.pros { background: #001a00 !important; border: 2px solid #00ff00; }\n'
                                    '.pros h3 { color: #00ff00 !important; }\n'
                                    '.pros li { color: #ccffcc; }\n'
                                    '\n'
                                    '.cons { background: #1a0000 !important; border: 2px solid #ff4444; }\n'
                                    '.cons h3 { color: #ff4444 !important; }\n'
                                    '.cons li { color: #ffcccc; }\n'
                                    '\n'
                                    '.timeline-phase { background: #111 !important; border-top: 3px solid '
                                    '#ffff00; }\n'
                                    '.timeline-phase h3, .timeline-phase li { color: #fff; }\n'
                                    '.timeline-phase .phase-time { color: #00ffff; }\n'
                                    '\n'
                                    '.nav-arrow { background: #111 !important; border: 2px solid #ffff00 '
                                    '!important; color: #ffff00 !important; }\n'
                                    '\n'
                                    '.icon-list li::before { color: #ffff00 !important; }\n'
                                    '.accordion-panel { background: #111 !important; border: 2px solid #444; '
                                    '}\n'
                                    '.slide-number { color: #888; }\n'
                                    '\n'
                                    '.accent-bar { background: #ffff00 !important; height: 4px; }\n'
                                    '\n'
                                    '/* Section slides: pure yellow on black */\n'
                                    '.slide .slide-content[style*="linear-gradient"] {\n'
                                    '  background: #000 !important;\n'
                                    '  border: 3px solid #ffff00;\n'
                                    '}\n'
                                    '.slide .slide-content[style*="linear-gradient"] h1 { color: #ffff00 '
                                    '!important; }\n'
                                    '.slide .slide-content[style*="linear-gradient"] p { color: #00ffff '
                                    '!important; }\n'
                                    '\n'
                                    '.mermaid .label, .mermaid text { fill: #fff !important; }\n'
                                    '.mermaid .messageText, .mermaid text.messageText { fill: #ffff00 '
                                    '!important; }\n'
                                    '\n'
                                    '.search-result-item { background: #111 !important; border-bottom: 1px '
                                    'solid #333; }\n'
                                    '.search-result-item:hover { background: #1a1a00 !important; }\n'
                                    '.search-result-num { color: #ffff00 !important; }\n'
                                    '.search-result-title { color: #ffffff !important; }\n'
                                    '\n'
                                    '/* Checklist status colours: keep high-contrast variants */\n'}}
THEMES["custom"] = dict(THEMES["light"])
THEMES["custom"].update(custom_theme().get('html', {}))

# ── Slide HTML Renderers ──────────────────────────────────────────────────────

def _render_title(s, num, t):
    subtitle = s.get("subtitle", "")
    badge = s.get("badge", "")
    badge_html = f'<span class="badge" style="background:{s.get("badge_color","#e3f2fd")};color:{s.get("badge_text_color",t["accent"])}">{badge}</span>' if badge else ""
    return f'''<div class="slide-content center-content" style="text-align:center; flex-direction:column;">
      {badge_html}
      <h1 style="font-size:64px; margin-bottom:24px;">{s["title"]}</h1>
      <p style="font-size:30px; color:#666; max-width:1200px;">{subtitle}</p>
    </div>'''


def _render_section(s, num, t):
    return f'''<div class="slide-content center-content"
      style="background:linear-gradient(135deg, {t["accent"]}, {t["accent2"]});">
      <div style="text-align:center;">
        <h1 style="color:white; font-size:60px;">{s["title"]}</h1>
        <p style="color:rgba(255,255,255,0.8); font-size:28px; margin-top:16px;">{s.get("subtitle","")}</p>
      </div>
    </div>'''


def _render_bullets(s, num, t):
    raw = s.get("bullets", [])
    items = ""
    for b in raw:
        if isinstance(b, dict):
            tip = f' data-tip="{b["tooltip"]}"' if b.get("tooltip") else ""
            items += f'<li{tip}>{b.get("text","")}</li>'
        else:
            items += f"<li>{b}</li>"
    callout = ""
    if s.get("callout"):
        callout = f'<div class="callout">{s["callout"]}</div>'
    side = s.get("side_visual", "")
    if side:
        return f'''<div class="slide-content">
          <h2>{s["title"]}</h2>
          <div class="two-col grow">
            <div>
              <ul class="animated-list">{items}</ul>
              {callout}
            </div>
            <div class="center-content">
              <div class="mermaid">{side}</div>
            </div>
          </div>
        </div>'''
    return f'''<div class="slide-content">
      <h2>{s["title"]}</h2>
      <ul class="animated-list">{items}</ul>
      {callout}
    </div>'''


def _render_two_column(s, num, t):
    left = s.get("left", {})
    right = s.get("right", {})
    def _col(col):
        parts = []
        if col.get("title"):
            parts.append(f"<h3>{col['title']}</h3>")
        if col.get("text"):
            parts.append(f"<p style='margin-top:12px;'>{col['text']}</p>")
        # Accept both "bullets" and "points" so JSON authors can use either name
        bullet_items = col.get("bullets") or col.get("points") or []
        if bullet_items:
            items = "".join(f"<li>{b}</li>" for b in bullet_items)
            parts.append(f"<ul class='animated-list'>{items}</ul>")
        if col.get("mermaid"):
            parts.append(f'<div class="mermaid">{col["mermaid"]}</div>')
        return "\n".join(parts)
    return f'''<div class="slide-content">
      <h2>{s["title"]}</h2>
      <div class="two-col grow">
        <div class="card">{_col(left)}</div>
        <div class="card">{_col(right)}</div>
      </div>
    </div>'''


def _render_comparison(s, num, t):
    def _items(lst, icon):
        return "".join(f'<li data-icon="{icon}">{b}</li>' for b in lst)
    return f'''<div class="slide-content">
      <h2>{s["title"]}</h2>
      <div class="two-col grow">
        <div class="pros">
          <h3>{s.get("left_title", "Pros")}</h3>
          <ul class="icon-list animated-list">{_items(s.get("pros",[]), "✓")}</ul>
        </div>
        <div class="cons">
          <h3>{s.get("right_title", "Cons")}</h3>
          <ul class="icon-list animated-list">{_items(s.get("cons",[]), "✗")}</ul>
        </div>
      </div>
    </div>'''


def _render_diagram(s, num, t):
    mermaid_code = s.get("mermaid", "")
    caption = s.get("caption", "")
    side_text = s.get("side_text", "")
    tooltips = s.get("tooltips", {})
    tip_attr = f" data-tooltips='{json.dumps(tooltips, ensure_ascii=False)}'" if tooltips else ""
    if side_text:
        return f'''<div class="slide-content">
          <h2>{s["title"]}</h2>
          <div class="two-col grow" style="gap:40px;">
            <div style="flex:1.3;" class="center-content">
              <div class="mermaid"{tip_attr}>{mermaid_code}</div>
            </div>
            <div style="display:flex; flex-direction:column; justify-content:center;">
              <p>{side_text}</p>
            </div>
          </div>
        </div>'''
    return f'''<div class="slide-content">
      <h2>{s["title"]}</h2>
      <div class="grow center-content" style="padding:20px;">
        <div class="mermaid"{tip_attr}>{mermaid_code}</div>
      </div>
      {"<p style='text-align:center; color:#666; font-size:20px;'>" + caption + "</p>" if caption else ""}
    </div>'''


def _render_table(s, num, t):
    headers = s.get("headers", [])
    rows = s.get("rows", [])
    th = "".join(f"<th>{h}</th>" for h in headers)
    trs = ""
    for row in rows:
        tds = "".join(f"<td>{c}</td>" for c in row)
        trs += f"<tr>{tds}</tr>"
    return f'''<div class="slide-content">
      <h2>{s["title"]}</h2>
      <div class="grow" style="overflow:auto;display:flex;flex-direction:column;">
        <table style="height:100%;"><thead><tr>{th}</tr></thead><tbody>{trs}</tbody></table>
      </div>
    </div>'''


def _render_timeline(s, num, t):
    phases = s.get("phases", [])
    colors = [t["accent"], t["accent2"], "#7c4dff", "#e65100", "#2e7d32"]
    cards = ""
    for i, ph in enumerate(phases):
        color = colors[i % len(colors)]
        items = "".join(f"<li>{b}</li>" for b in ph.get("items", []))
        cards += f'''<div class="timeline-phase" style="border-top-color:{color};">
          <h3 style="color:{color};">{ph["name"]}</h3>
          <div class="phase-time">{ph.get("time","")}</div>
          <ul>{items}</ul>
        </div>'''
    return f'''<div class="slide-content">
      <h2>{s["title"]}</h2>
      <div class="timeline">{cards}</div>
    </div>'''


def _render_quote(s, num, t):
    quote_text = s.get("text") or s.get("quote", "")
    return f'''<div class="slide-content center-content" style="flex-direction:column;">
      <div style="max-width:1400px; text-align:center;">
        <div style="font-size:80px; color:{t["accent"]}; margin-bottom:16px;">&#10077;</div>
        <p style="font-size:36px; line-height:1.5; font-style:italic;">{quote_text}</p>
        <p style="font-size:22px; color:#888; margin-top:24px;">— {s.get("attribution","")}</p>
      </div>
    </div>'''


def _render_key_points(s, num, t):
    points = s.get("points", [])
    cols = min(len(points), 3)
    accent = t["accent"]
    muted  = t.get("subheading_color", "#888")
    align_content = "stretch" if len(points) >= 4 else "center"
    min_card_height = "320px" if len(points) <= 3 else "240px"
    grid = ""
    for pt in points:
        icon      = pt.get("icon", "→")
        icon_file = pt.get("icon_file", "")
        text      = pt.get("text", pt.get("body", ""))
        tooltip   = pt.get("tooltip", "")
        tip_attr  = f' data-tip="{tooltip}"' if tooltip else ""
        cursor    = "pointer" if tooltip else "default"
        if icon_file:
            icon_html = _render_icon_asset(
                icon_file,
                icon,
                size=54,
                fit=pt.get("asset_fit", "auto"),
                wrapper_class="kp-icon-asset",
            )
            icon_block = f'<div class="kp-icon" style="margin-bottom:10px;">{icon_html}</div>'
        else:
            icon_block = f'<div class="kp-icon" style="font-size:36px; margin-bottom:8px;">{icon}</div>'
        text_html = f'<p style="font-size:17px; color:{muted}; margin:8px 0 0; line-height:1.5;">{_escape_and_linkify(text)}</p>' if text else ""
        hover_hint = f'<div style="font-size:12px;color:{accent};margin-top:auto;padding-top:10px;opacity:0.7;">hover for more ↑</div>' if tooltip else ""
        grid += f'''<div class="card card-accent hover-lift icon-flow-cell" style="cursor:{cursor};display:flex;flex-direction:column;justify-content:center;min-height:{min_card_height};padding:20px 22px;"{tip_attr}>
          {icon_block}
          <h3 style="font-size:21px; margin-bottom:4px;">{pt["title"]}</h3>
          {text_html}
          {hover_hint}
        </div>'''
    return f'''<div class="slide-content">
      <h2>{s["title"]}</h2>
      <div class="points-grid" style="grid-template-columns:repeat({cols},1fr);align-content:{align_content};">
        {grid}
      </div>
    </div>'''


def _render_icon_grid(s, num, t):
    """Grid of icon + label items. Good for concept maps like 'Users → Agent → LLMs'."""
    items = s.get("items", [])
    cols = s.get("cols", min(len(items), 5))
    icon_size = s.get("icon_size", 96)
    arrows = s.get("arrows", [])  # list of dicts: {from, to, label, color}
    cards = ""
    for it in items:
        icon_file = it.get("icon_file", "")
        icon_emoji = it.get("icon", "")
        label = it.get("label", "")
        sublabels = it.get("sublabels", [])
        if icon_file:
          icon_html = _render_icon_asset(
            icon_file,
            icon_emoji,
            size=icon_size,
            fit=it.get("asset_fit", "auto"),
            wrapper_class="icon-grid-asset",
          )
        elif icon_emoji:
            icon_html = f'<span style="font-size:{icon_size}px; line-height:1;">{icon_emoji}</span>'
        else:
            icon_html = ""
        sub_html = ""
        for sub in sublabels:
            sub_html += f'<div style="font-size:18px; color:{t["accent"]}; font-weight:500; margin-top:4px;">{sub}</div>'
        text_raw = it.get("text", "")
        text_html = ""
        if text_raw:
            for line in text_raw.split("\n"):
                line = line.strip()
                if line:
                    text_html += f'<div style="font-size:15px; color:{t.get("subheading_color","#888")}; margin-top:2px; line-height:1.4;">{line}</div>'
        cards += f'''<div class="icon-grid-card" style="text-align:center; display:flex; flex-direction:column; align-items:center; justify-content:center; gap:8px;">
          <div>{icon_html}</div>
          <div style="font-size:24px; font-weight:600; color:{t["text_color"]};">{label}</div>
          {sub_html}
          {text_html}
        </div>'''
    # Simple arrow dividers between items if requested
    arrow_css = ""
    if arrows:
        arrow_items = []
        for ar in arrows:
            color = ar.get("color", t["accent"])
            label = ar.get("label", "")
            arrow_items.append(
                f'<div style="display:flex;align-items:center;justify-content:center;flex-direction:column;gap:4px;">'
                f'<div style="font-size:36px;color:{color};">&#8594;</div>'
                f'<div style="font-size:16px;color:{color};">{label}</div></div>'
            )
    # Build interleaved layout if arrows provided (arrow between each pair)
    if arrows:
        item_list = cards.split("<div style=\"text-align:center")
        item_list = [x for x in item_list if x.strip()]
        rebuilt = ""
        arrow_iter = iter(arrow_items)
        for idx, item in enumerate(item_list):
            rebuilt += '<div style="text-align:center' + item
            if idx < len(item_list) - 1:
                rebuilt += next(arrow_iter, "")
        return f'''<div class="slide-content">
      <h2>{s["title"]}</h2>
      <div class="grow center-content" style="display:flex; flex-wrap:wrap; gap:16px; align-items:center; justify-content:center; padding:20px 0;">
        {rebuilt}
      </div>
      {"<p style='text-align:center;font-size:20px;color:#888;margin-top:8px;'>" + s.get('caption','') + "</p>" if s.get('caption') else ""}
    </div>'''
    return f'''<div class="slide-content">
      <h2>{s["title"]}</h2>
      <div class="grow center-content" style="display:grid; grid-template-columns:repeat({cols},1fr); gap:24px; padding:20px 0;">
        {cards}
      </div>
      {"<p style='text-align:center;font-size:20px;color:#888;margin-top:8px;'>" + s.get('caption','') + "</p>" if s.get('caption') else ""}
    </div>'''


def _render_stats(s, num, t):
    """3–4 giant stat numbers with labels. Counters animate up on slide enter."""
    items   = s.get("items") or s.get("stats", [])
    accent  = t["accent"]
    accent2 = t.get("accent2", accent)
    muted   = t.get("subheading_color", "#888")
    text_color = t["text_color"]
    cols = max(1, min(len(items), 4))
    cards = ""
    for i, it in enumerate(items):
        color   = accent if i % 2 == 0 else accent2
        value   = str(it.get("value", ""))
        label   = it.get("label", "")
        sublabel = it.get("sublabel", "")
        sub_html = f'<div style="font-size:16px;color:{muted};margin-top:4px;">{sublabel}</div>' if sublabel else ""
        value_attr = html_mod.escape(value, quote=True)
        value_html = html_mod.escape(value)
        cards += f'''<div style="text-align:center;padding:24px 16px;">
          <div class="stat-number" data-target="{value_attr}" style="font-size:72px;font-weight:900;color:{color};line-height:1;letter-spacing:-2px;">{value_html}</div>
          <div style="font-size:22px;font-weight:600;color:{text_color};margin-top:8px;">{label}</div>
          {sub_html}
        </div>'''
    caption = s.get("caption", "")
    caption_html = f'<p style="text-align:center;font-size:18px;color:{muted};margin-top:16px;">{caption}</p>' if caption else ""
    return f'''<div class="slide-content">
      <h2>{s["title"]}</h2>
      <div class="grow center-content" style="display:grid;grid-template-columns:repeat({cols},1fr);gap:16px;align-items:center;padding:16px 0;">
        {cards}
      </div>
      {caption_html}
    </div>'''


def _render_step_by_step(s, num, t):
    """Numbered steps with a vertical connector line. Supports reveal:true for progressive display."""
    steps   = s.get("steps", [])
    reveal  = s.get("reveal", False)
    accent  = t["accent"]
    accent2 = t.get("accent2", accent)
    text_color = t["text_color"]
    muted   = t.get("subheading_color", "#888")
    rows = ""
    for i, step in enumerate(steps):
        color    = accent if i % 2 == 0 else accent2
        title    = step.get("title", "")
        body     = step.get("body", "") or step.get("text", "")
        icon     = step.get("icon", "")
        reveal_attr = f' data-reveal-index="{i}"' if reveal else ""
        reveal_class = " reveal-item" if reveal else ""
        connector = f'<div style="width:2px;height:24px;background:{color};margin:0 auto;opacity:0.4;"></div>' if i < len(steps)-1 else ""
        body_html = f'<p style="font-size:17px;color:{muted};margin:4px 0 0;line-height:1.5;">{_escape_and_linkify(body)}</p>' if body else ""
        icon_html = f'<span style="margin-right:8px;">{icon}</span>' if icon else ""
        rows += f'''<div{reveal_attr} class="step-row{reveal_class}" style="display:flex;gap:16px;align-items:flex-start;">
          <div style="flex-shrink:0;display:flex;flex-direction:column;align-items:center;">
            <div style="width:36px;height:36px;border-radius:50%;background:{color};display:flex;align-items:center;justify-content:center;font-size:16px;font-weight:800;color:#fff;">{i+1}</div>
            {connector}
          </div>
          <div style="padding-top:6px;padding-bottom:16px;">
            <div style="font-size:20px;font-weight:700;color:{text_color};">{icon_html}{title}</div>
            {body_html}
          </div>
        </div>'''
    cols = "1fr 1fr" if s.get("two_col") else "1fr"
    return f'''<div class="slide-content">
      <h2>{s["title"]}</h2>
      <div class="grow" style="display:grid;grid-template-columns:{cols};gap:0 32px;padding:4px 20px;align-content:space-evenly;">
        {rows}
      </div>
    </div>'''


def _render_code_snippet(s, num, t):
    """Syntax-highlighted code block with optional line annotations."""
    code    = s.get("code", "")
    lang    = s.get("lang", "python")
    caption = s.get("caption", "")
    annotations = s.get("annotations", [])  # [{line, text}]
    accent  = t["accent"]
    muted   = t.get("subheading_color", "#888")
    bg      = "rgba(0,0,0,0.35)"
    # Escape HTML entities in code
    import html as _html
    code_escaped = _html.escape(code)
    anno_html = ""
    if annotations:
        anno_html = f'<div style="margin-top:12px;display:flex;flex-direction:column;gap:6px;">'
        for a in annotations:
            anno_html += f'<div style="font-size:15px;color:{muted};"><span style="color:{accent};font-weight:700;margin-right:8px;">Line {a["line"]}</span>{a["text"]}</div>'
        anno_html += '</div>'
    caption_html = f'<p style="font-size:16px;color:{muted};margin-top:8px;">{caption}</p>' if caption else ""
    return f'''<div class="slide-content">
      <h2>{s["title"]}</h2>
      <div class="grow" style="display:flex;flex-direction:column;justify-content:center;padding:8px 0;">
        <div style="background:{bg};border-radius:10px;border:1px solid rgba(255,255,255,0.1);overflow:auto;max-height:65vh;">
          <div style="padding:6px 16px;background:rgba(255,255,255,0.05);font-size:12px;color:{muted};border-bottom:1px solid rgba(255,255,255,0.07);font-family:monospace;">{lang}</div>
          <pre style="margin:0;padding:20px;font-size:17px;line-height:1.6;font-family:'Fira Code','Consolas','Monaco',monospace;color:{t['text_color']};overflow-x:auto;tab-size:4;"><code>{code_escaped}</code></pre>
        </div>
        {anno_html}
        {caption_html}
      </div>
    </div>'''


def _render_checklist(s, num, t):
    """Rows with status icons: done/fail/warn/todo. Supports reveal:true."""
    items   = s.get("items", [])
    reveal  = s.get("reveal", False)
    accent  = t["accent"]
    text_color = t["text_color"]
    muted   = t.get("subheading_color", "#888")
    STATUS  = {"done": ("✓", "#22c55e"), "fail": ("✗", "#ef4444"),
               "warn": ("⚠", "#f59e0b"), "todo": ("○", muted)}
    rows = ""
    for i, it in enumerate(items):
        status  = it.get("status", "todo")
        sym, color = STATUS.get(status, STATUS["todo"])
        label   = it.get("label", "")
        detail  = it.get("detail", "")
        reveal_attr  = f' data-reveal-index="{i}"' if reveal else ""
        reveal_class = " reveal-item" if reveal else ""
        detail_html  = f'<span style="font-size:16px;color:{muted};margin-left:12px;">{detail}</span>' if detail else ""
        rows += f'''<div{reveal_attr} class="checklist-row{reveal_class}" style="display:flex;align-items:center;gap:14px;padding:13px 18px;border-radius:8px;background:rgba(255,255,255,0.03);">
          <span style="font-size:24px;color:{color};font-weight:800;min-width:28px;text-align:center;">{sym}</span>
          <span style="font-size:20px;font-weight:600;color:{text_color};">{label}</span>
          {detail_html}
        </div>'''
    cols = "1fr 1fr" if s.get("two_col") else "1fr"
    return f'''<div class="slide-content">
      <h2>{s["title"]}</h2>
      <div class="grow" style="display:grid;grid-template-columns:{cols};gap:10px;align-content:space-evenly;padding:4px 16px;">
        {rows}
      </div>
    </div>'''


def _render_image_text(s, num, t):
    """Image on one side, text (title + bullets or body) on the other."""
    image_url = s.get("image", "")
    image_side = s.get("image_side", "left")  # "left" or "right"
    mermaid_code = s.get("mermaid", "")
    image_tint_mode = _normalize_tint_mode(s.get("image_theme_tint"), default="auto")
    body      = s.get("body", "")
    bullets   = s.get("bullets", [])
    accent    = t["accent"]
    muted     = t.get("subheading_color", "#888")
    text_color = t["text_color"]
    bullets_html = ""
    if bullets:
        bullets_html = "<ul style='padding-left:20px;margin:12px 0 0;'>"
        for b in bullets:
            bullets_html += f'<li style="font-size:18px;color:{text_color};margin-bottom:8px;line-height:1.5;">{b}</li>'
        bullets_html += "</ul>"
    body_html = f'<p style="font-size:18px;color:{muted};line-height:1.6;margin-top:12px;">{body}</p>' if body else ""
    if mermaid_code:
        img_html = f'<div class="image-text-visual image-text-visual--diagram"><div class="mermaid">{mermaid_code}</div></div>'
    elif image_url:
        tint_class = " pf-theme-filter" if _should_tint_image(image_url, image_tint_mode) else ""
        embedded_url = _embed_image(image_url)
        img_html = (
            f'<div class="image-text-visual">'
            f'<img src="{embedded_url}" class="image-text-img{tint_class}" alt="">'
            f'</div>'
        )
    else:
        img_html = (
            f'<div class="image-text-visual image-text-visual--empty">'
            f'<div style="color:{muted};font-size:20px;">image</div>'
            f'</div>'
        )
    text_block = f'''<div style="display:flex;flex-direction:column;justify-content:center;padding:8px;">
      <h3 style="font-size:26px;font-weight:700;color:{t["heading_color"]};margin:0 0 8px;">{s.get("subtitle","")}</h3>
      {body_html}{bullets_html}
    </div>'''
    left  = f'<div style="flex:1;">{img_html}</div>' if image_side=="left" else f'<div style="flex:1;">{text_block}</div>'
    right = f'<div style="flex:1;">{text_block}</div>' if image_side=="left" else f'<div style="flex:1;">{img_html}</div>'
    return f'''<div class="slide-content">
      <h2>{s["title"]}</h2>
      <div class="grow" style="display:flex;gap:32px;align-items:center;padding:8px 0;">
        {left}{right}
      </div>
    </div>'''


def _render_canvas(s, num, t):
    """Freeform canvas with absolutely positioned cards and optional connectors."""
    items = s.get("items", [])
    connectors = s.get("connectors", [])
    accent = t["accent"]
    accent2 = t.get("accent2", accent)
    muted = t.get("subheading_color", "#888")
    text_color = t["text_color"]

    if not items:
        return _render_bullets({"title": s.get("title", ""), "bullets": []}, num, t)

    def _escape(value):
        return html_mod.escape(str(value or ""))

    def _num(value, default):
        try:
            return float(value)
        except (TypeError, ValueError):
            return float(default)

    def _anchor(item, side):
        x = _num(item.get("x"), 0)
        y = _num(item.get("y"), 0)
        w = _num(item.get("w"), 18)
        h = _num(item.get("h"), 16)
        if side == "left":
            return x, y + h / 2
        if side == "right":
            return x + w, y + h / 2
        if side == "top":
            return x + w / 2, y
        if side == "bottom":
            return x + w / 2, y + h
        return x + w / 2, y + h / 2

    def _build_connector_points(x1, y1, x2, y2, start_side, end_side):
      if start_side in {"left", "right"} and end_side in {"left", "right"} and abs(y2 - y1) <= 1.5:
        return [(x1, y1), (x2, y2)]
      if start_side in {"top", "bottom"} and end_side in {"top", "bottom"} and abs(x2 - x1) <= 1.5:
        return [(x1, y1), (x2, y2)]
      if start_side in {"left", "right"} and end_side in {"left", "right"}:
        mid_x = (x1 + x2) / 2
        return [(x1, y1), (mid_x, y1), (mid_x, y2), (x2, y2)]
      if start_side in {"top", "bottom"} and end_side in {"top", "bottom"}:
        mid_y = (y1 + y2) / 2
        return [(x1, y1), (x1, mid_y), (x2, mid_y), (x2, y2)]
      if start_side in {"left", "right"}:
        return [(x1, y1), (x2, y1), (x2, y2)]
      return [(x1, y1), (x1, y2), (x2, y2)]

    def _polyline_to_path(points):
        if not points:
            return ""
        head = f"M {points[0][0]:.2f} {points[0][1]:.2f}"
        tail = " ".join(f"L {x:.2f} {y:.2f}" for x, y in points[1:])
        return f"{head} {tail}".strip()

    def _connector_label_position(points):
        horizontal = None
        horizontal_len = -1.0
        best = None
        best_len = -1.0
        for (ax, ay), (bx, by) in zip(points, points[1:]):
            dx = bx - ax
            dy = by - ay
            length = abs(dx) + abs(dy)
            is_horizontal = abs(dx) >= abs(dy)
            if is_horizontal and length > horizontal_len:
                horizontal = ((ax, ay), (bx, by), True)
                horizontal_len = length
            if length > best_len:
                best = ((ax, ay), (bx, by), False)
                best_len = length
        if horizontal:
            best = horizontal
        if not best:
            return None
        (ax, ay), (bx, by), is_horizontal = best
        mx = (ax + bx) / 2
        my = (ay + by) / 2
        if is_horizontal:
            return mx, my - 1.6
        return mx + 1.2, my

    item_map = {}
    item_html = []
    palette = [accent, accent2, "#7c4dff", "#2dd4bf", "#f59e0b", "#22c55e"]

    for idx, item in enumerate(items):
        item_id = item.get("id") or f"canvas-item-{idx + 1}"
        item_map[item_id] = item
        x = _num(item.get("x"), 4 + idx * 12)
        y = _num(item.get("y"), 18)
        w = _num(item.get("w"), 18)
        h = _num(item.get("h"), 16)
        title = item.get("title") or item.get("label") or item.get("name", "")
        body = item.get("text") or item.get("body", "")
        note = item.get("note") or item.get("sublabel") or item.get("subtitle", "")
        color = item.get("color") or palette[idx % len(palette)]
        tone = str(item.get("style", "soft")).strip().lower()
        icon_html = ""
        if item.get("image"):
            tint_class = " pf-theme-filter" if _should_tint_image(item.get("image", ""), item.get("image_theme_tint", "auto")) else ""
            _canvas_img_url = _embed_image(item.get("image", ""))
            icon_html = f'<img src="{_canvas_img_url}" class="canvas-item-image{tint_class}" alt="">'
        elif item.get("icon_file") or item.get("icon"):
            icon_html = _render_icon_asset(
                item.get("icon_file", ""),
                item.get("icon", ""),
                size=int(_num(item.get("icon_size"), 44)),
                fit=item.get("asset_fit", "auto"),
                wrapper_class="canvas-item-asset",
            )
        note_html = f'<div class="canvas-item-note">{_escape(note)}</div>' if note else ""
        body_html = f'<div class="canvas-item-body">{_escape(body)}</div>' if body else ""
        title_html = f'<div class="canvas-item-title">{_escape(title)}</div>' if title else ""
        item_html.append(
            f'''<div class="canvas-item canvas-item--{tone}" style="left:{x}%;top:{y}%;width:{w}%;height:{h}%;--canvas-accent:{color};">
              <div class="canvas-item-inner">
                {icon_html}
                <div class="canvas-item-copy">{title_html}{note_html}{body_html}</div>
              </div>
            </div>'''
        )

    path_parts = []
    for idx, connector in enumerate(connectors):
        start_item = item_map.get(connector.get("from"))
        end_item = item_map.get(connector.get("to"))
        if not start_item or not end_item:
            continue
        start_side = connector.get("from_side") or ("right" if _num(start_item.get("x"), 0) <= _num(end_item.get("x"), 0) else "left")
        end_side = connector.get("to_side") or ("left" if start_side == "right" else "right")
        x1, y1 = _anchor(start_item, start_side)
        x2, y2 = _anchor(end_item, end_side)
        color = connector.get("color") or accent
        dash = ' stroke-dasharray="2.5 2.5"' if connector.get("style") == "dashed" else ""
        label = _escape(connector.get("label", ""))
        points = _build_connector_points(x1, y1, x2, y2, start_side, end_side)
        path_d = _polyline_to_path(points)
        path_parts.append(
          f'<path d="{path_d}" stroke="{color}" stroke-width="0.42" fill="none" stroke-linecap="round" stroke-linejoin="round" marker-end="url(#canvas-arrow-{num})"{dash}></path>'
        )
        if label:
          label_pos = _connector_label_position(points)
          if not label_pos:
            continue
          lx, ly = label_pos
          path_parts.append(
            f'<text x="{lx:.2f}" y="{ly:.2f}" fill="{color}" text-anchor="middle" class="canvas-link-label">{label}</text>'
          )

    subtitle = s.get("subtitle", "")
    subtitle_html = f'<p style="font-size:20px;color:{muted};margin:4px 0 0;">{subtitle}</p>' if subtitle else ""
    caption = s.get("caption", "")
    caption_html = f'<p style="text-align:center;font-size:18px;color:{muted};margin-top:14px;">{caption}</p>' if caption else ""
    overlay = "".join(path_parts)
    return f'''<div class="slide-content">
      <h2>{s["title"]}</h2>
      {subtitle_html}
      <div class="grow canvas-board-wrap">
        <div class="canvas-board">
          <svg class="canvas-links" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
            <defs>
              <marker id="canvas-arrow-{num}" markerWidth="5.2" markerHeight="5.2" refX="4.2" refY="2.6" orient="auto" markerUnits="strokeWidth">
                <path d="M 0 0 L 5.2 2.6 L 0 5.2 z" fill="{accent}"></path>
              </marker>
            </defs>
            {overlay}
          </svg>
          {''.join(item_html)}
        </div>
      </div>
      {caption_html}
    </div>'''


def _render_journey(s, num, t):
    """Horizontal progression / staircase layout for leveled journeys and increasing difficulty."""
    items = s.get("items", [])
    if not items:
        return _render_bullets({"title": s.get("title", ""), "bullets": []}, num, t)
    if len(items) == 1:
        return _render_icon_grid({"title": s.get("title", ""), "items": items, "cols": 1}, num, t)

    accent = t["accent"]
    accent2 = t.get("accent2", accent)
    muted = t.get("subheading_color", "#888")
    text_color = t["text_color"]
    staircase = s.get("staircase", True)
    icon_size = s.get("icon_size", 72)
    subtitle = s.get("subtitle", "")
    caption = s.get("caption", "")

    def _hex_rgb(value):
        value = value.lstrip("#")
        return (int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16))

    def _lerp(c1, c2, factor):
        return "#{:02x}{:02x}{:02x}".format(
            int(c1[0] + (c2[0] - c1[0]) * factor),
            int(c1[1] + (c2[1] - c1[1]) * factor),
            int(c1[2] + (c2[2] - c1[2]) * factor),
        )

    try:
        rgb1, rgb2 = _hex_rgb(accent), _hex_rgb(accent2)
        colors = [_lerp(rgb1, rgb2, i / max(len(items) - 1, 1)) for i in range(len(items))]
    except Exception:
        colors = [accent] * len(items)

    cells = []
    for idx, item in enumerate(items):
        color = colors[idx]
        label = item.get("label") or item.get("title") or item.get("name", "")
        stage = item.get("stage") or item.get("level") or item.get("badge") or f"{idx + 1}"
        body = item.get("text") or item.get("body", "")
        sublabel = item.get("sublabel") or item.get("subtitle", "")
        icon_file = item.get("icon_file", "")
        icon_emoji = item.get("icon", "")
        if icon_file:
          icon_html = _render_icon_asset(
            icon_file,
            icon_emoji,
            size=icon_size,
            fit=item.get("asset_fit", "auto"),
            wrapper_class="journey-asset",
          )
        elif icon_emoji:
            icon_html = f'<span style="font-size:{icon_size}px;line-height:1;">{icon_emoji}</span>'
        else:
            icon_html = ""
        body_html = f'<div style="font-size:15px;color:{muted};line-height:1.45;">{body}</div>' if body else ""
        sublabel_html = f'<div style="font-size:14px;color:{color};font-weight:700;letter-spacing:0.04em;text-transform:uppercase;">{sublabel}</div>' if sublabel else ""
        tip = item.get("tooltip", "")
        tip_attr = f' data-tip="{html_mod.escape(tip)}"' if tip else ""
        cursor = "pointer" if tip else "default"
        offset = idx * 18 if staircase else 0
        cells.append(
            f'''<div class="journey-step" style="transform:translateY(-{offset}px);cursor:{cursor};"{tip_attr}>
              <div class="journey-step-badge" style="background:{color};">{stage}</div>
              <div class="journey-step-card card hover-lift" style="border-top:4px solid {color};">
                <div class="journey-step-icon">{icon_html}</div>
                <div style="font-size:22px;font-weight:700;color:{text_color};line-height:1.15;">{label}</div>
                {sublabel_html}
                {body_html}
              </div>
            </div>'''
        )
        if idx < len(items) - 1:
            link_color = colors[min(idx + 1, len(colors) - 1)]
            cells.append(
                f'''<div class="journey-link" aria-hidden="true">
                  <div class="journey-link-line" style="background:linear-gradient(90deg,{color},{link_color});"></div>
                  <div class="journey-link-arrow" style="color:{link_color};">&#8594;</div>
                </div>'''
            )

    subtitle_html = f'<p style="font-size:20px;color:{muted};margin:4px 0 0;">{subtitle}</p>' if subtitle else ""
    caption_html = f'<p style="text-align:center;font-size:18px;color:{muted};margin-top:16px;">{caption}</p>' if caption else ""
    return f'''<div class="slide-content">
      <h2>{s["title"]}</h2>
      {subtitle_html}
      <div class="grow journey-track">
        {''.join(cells)}
      </div>
      {caption_html}
    </div>'''


def _render_progression(s, num, t):
    """Full-width progression layout for leveled roadmaps that need more space than a split diagram."""
    items = s.get("items", [])
    if not items:
        return _render_bullets({"title": s.get("title", ""), "bullets": []}, num, t)

    accent = t["accent"]
    accent2 = t.get("accent2", accent)
    muted = t.get("subheading_color", "#888")
    text_color = t["text_color"]
    subtitle = s.get("subtitle", "")
    body = s.get("body", "")
    takeaway = s.get("takeaway") or s.get("side_text", "")
    caption = s.get("caption", "")
    icon_size = s.get("icon_size", 44)

    def _hex_rgb(value):
        value = value.lstrip("#")
        return (int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16))

    def _lerp(c1, c2, factor):
        return "#{:02x}{:02x}{:02x}".format(
            int(c1[0] + (c2[0] - c1[0]) * factor),
            int(c1[1] + (c2[1] - c1[1]) * factor),
            int(c1[2] + (c2[2] - c1[2]) * factor),
        )

    try:
        rgb1, rgb2 = _hex_rgb(accent), _hex_rgb(accent2)
        colors = [_lerp(rgb1, rgb2, i / max(len(items) - 1, 1)) for i in range(len(items))]
    except Exception:
        colors = [accent] * len(items)

    cells = []
    for idx, item in enumerate(items):
        color = colors[idx]
        label = item.get("label") or item.get("title") or item.get("name", "")
        stage = item.get("stage") or item.get("level") or item.get("badge") or f"{idx + 1}"
        sublabel = item.get("sublabel") or item.get("subtitle", "")
        detail = item.get("text") or item.get("body", "")
        icon_file = item.get("icon_file", "")
        icon_emoji = item.get("icon", "")
        tip = item.get("tooltip", "")
        tip_attr = f' data-tip="{html_mod.escape(tip)}"' if tip else ""
        icon_html = ""
        if icon_file:
            icon_html = _render_icon_asset(
                icon_file,
                icon_emoji,
                size=icon_size,
                fit=item.get("asset_fit", "auto"),
                wrapper_class="progression-asset",
            )
        elif icon_emoji:
            icon_html = f'<span class="progression-step-emoji" style="font-size:{icon_size}px;line-height:1;">{icon_emoji}</span>'

        sublabel_html = f'<div class="progression-step-sublabel" style="color:{color};">{sublabel}</div>' if sublabel else ""
        detail_html = f'<div class="progression-step-detail" style="color:{muted};">{detail}</div>' if detail else ""
        cells.append(
            f'''<div class="progression-step"{tip_attr}>
              <div class="progression-step-chip" style="background:{color};">{stage}</div>
              <div class="progression-step-card card hover-lift" style="border-top:4px solid {color};">
                <div class="progression-step-icon">{icon_html}</div>
                <div class="progression-step-title" style="color:{text_color};">{label}</div>
                {sublabel_html}
                {detail_html}
              </div>
            </div>'''
        )

    subtitle_html = f'<p class="progression-subtitle" style="color:{muted};">{subtitle}</p>' if subtitle else ""
    body_html = f'<p class="progression-body" style="color:{muted};">{body}</p>' if body else ""
    takeaway_html = ""
    if takeaway:
        takeaway_html = (
            f'<div class="progression-takeaway card">'
            f'<div class="progression-takeaway-label" style="color:{accent};">Takeaway</div>'
            f'<div class="progression-takeaway-text" style="color:{text_color};">{takeaway}</div>'
            f'</div>'
        )
    caption_html = f'<p style="text-align:center;font-size:18px;color:{muted};margin-top:14px;">{caption}</p>' if caption else ""
    return f'''<div class="slide-content progression-layout">
      <h2>{s["title"]}</h2>
      {subtitle_html}
      {body_html}
      <div class="grow progression-board-wrap">
        <div class="progression-board">
          <div class="progression-rail"></div>
          <div class="progression-grid" style="--progression-cols:{max(len(items), 1)};">
            {''.join(cells)}
          </div>
        </div>
      </div>
      {takeaway_html}
      {caption_html}
    </div>'''


def _render_person_grid(s, num, t):
    """Avatar + name + role cards. Good for team/contributor slides.
    Photo is optional — omit 'avatar' and a coloured initials badge is used instead.
    Per-person fields: name, role, detail (optional tagline), email, github, avatar (optional)."""
    people  = s.get("people", [])
    cols    = s.get("cols", min(len(people), 4))
    accent  = t["accent"]
    text_color = t["text_color"]
    muted   = t.get("subheading_color", "#888")
    bg_card = "rgba(255,255,255,0.04)"
    cards = ""
    for p in people:
        name    = p.get("name", "")
        role    = p.get("role", "")
        avatar  = p.get("avatar", "")
        initials = "".join(w[0].upper() for w in name.split()[:2]) if name else "?"
        if avatar:
            av_html = f'<img src="{avatar}" style="width:72px;height:72px;border-radius:50%;object-fit:cover;border:2px solid {accent};" alt="{name}">'
        else:
            av_html = f'<div style="width:72px;height:72px;border-radius:50%;background:{accent};display:flex;align-items:center;justify-content:center;font-size:26px;font-weight:800;color:#fff;">{initials}</div>'
        detail      = p.get("detail", "")
        detail_html = f'<div style="font-size:13px;color:{muted};margin-top:2px;font-style:italic;">{detail}</div>' if detail else ""
        # Contact links
        links = []
        if p.get("email"):
            links.append(f'<a href="mailto:{p["email"]}" style="color:{accent};font-size:12px;text-decoration:none;" title="{p["email"]}">&#9993; {p["email"]}</a>')
        if p.get("github"):
            gh_display = p["github"].lstrip("@")
            gh_url = f'https://github.com/{gh_display}'
            links.append(f'<a href="{gh_url}" target="_blank" rel="noopener" style="color:{muted};font-size:12px;text-decoration:none;">&#128279; @{gh_display}</a>')
        links_html = ('<div style="display:flex;flex-direction:column;align-items:center;gap:3px;margin-top:6px;">' + "".join(links) + '</div>') if links else ""
        cards += f'''<div style="display:flex;flex-direction:column;align-items:center;gap:8px;padding:20px 12px;background:{bg_card};border-radius:12px;text-align:center;">
          {av_html}
          <div style="font-size:18px;font-weight:700;color:{text_color};">{name}</div>
          <div style="font-size:15px;color:{accent};font-weight:600;">{role}</div>
          {detail_html}
          {links_html}
        </div>'''
    return f'''<div class="slide-content">
      <h2>{s["title"]}</h2>
      <div class="grow center-content" style="display:grid;grid-template-columns:repeat({cols},1fr);gap:20px;padding:16px 0;">
        {cards}
      </div>
    </div>'''


def _render_agenda(s, num, t):
    """Clean numbered agenda. items: [{label, sublabel?}]. Optional two_col:true for 6+ items."""
    items      = s.get("items", [])
    two_col    = s.get("two_col", len(items) > 5)
    accent     = t["accent"]
    accent2    = t.get("accent2", accent)
    text_color = t["text_color"]
    muted      = t.get("subheading_color", "#888")
    bg_card    = "rgba(255,255,255,0.04)"

    entries = ""
    for i, item in enumerate(items):
        label    = item.get("label", "")
        sublabel = item.get("sublabel", "")
        color    = accent if i % 2 == 0 else accent2
        sub_html = f'<span style="font-size:15px;color:{muted};margin-left:10px;">{sublabel}</span>' if sublabel else ""
        entries += f'''<div style="display:flex;align-items:center;gap:16px;padding:13px 20px;
                        background:{bg_card};border-radius:10px;border-left:3px solid {color};">
          <span style="font-size:22px;font-weight:800;color:{color};min-width:28px;text-align:right;">{i+1:02d}</span>
          <span style="font-size:20px;font-weight:600;color:{text_color};">{label}{sub_html}</span>
        </div>'''

    cols = "1fr 1fr" if two_col else "1fr"
    return f'''<div class="slide-content">
      <h2>{s["title"]}</h2>
      <div class="grow" style="display:grid;grid-template-columns:{cols};gap:12px;align-content:center;padding:16px 40px;">
        {entries}
      </div>
    </div>'''


def _render_explain_split(s, num, t):
    """Left 1/3: compact icon+title nav column. Right 2/3: corresponding explanation cards.
    Each row = one point. Good for benefit/feature slides where you want both the hook and the detail."""
    points = s.get("points", [])
    accent  = t["accent"]
    accent2 = t.get("accent2", accent)
    text_color = t["text_color"]
    muted = t.get("subheading_color", "#888")
    bg_card = "rgba(255,255,255,0.04)"

    rows = ""
    for i, pt in enumerate(points):
        icon       = pt.get("icon", "→")
        icon_file  = pt.get("icon_file", "")
        title      = pt.get("title", "")
        body       = pt.get("body", pt.get("text", ""))
        if icon_file:
          icon_html = _render_icon_asset(
            icon_file,
            icon,
            size=40,
            fit=pt.get("asset_fit", "auto"),
            wrapper_class="explain-split-asset",
          )
        else:
            icon_html = f'<span style="font-size:32px;line-height:1;">{icon}</span>'

        # Alternating accent colour per row for visual rhythm
        bar_color = accent if i % 2 == 0 else accent2

        rows += f'''
        <div style="display:grid;grid-template-columns:1fr 2fr;gap:16px;align-items:stretch;">
          <!-- left: compact label card -->
          <div style="display:flex;align-items:center;gap:12px;padding:14px 18px;
                      background:{bg_card};border-radius:12px;
                      border-left:3px solid {bar_color};">
            <div style="flex-shrink:0;">{icon_html}</div>
            <div style="font-size:19px;font-weight:700;color:{text_color};line-height:1.25;">{title}</div>
          </div>
          <!-- right: explanation card -->
          <div style="padding:14px 20px;background:{bg_card};border-radius:12px;
                      border-left:3px solid {bar_color};">
            <p style="font-size:18px;color:{muted};line-height:1.55;margin:0;">{_escape_and_linkify(body)}</p>
          </div>
        </div>'''

    caption = s.get("caption", "")
    caption_html = f'<p style="text-align:center;font-size:17px;color:{muted};margin-top:8px;">{caption}</p>' if caption else ""
    return f'''<div class="slide-content">
      <h2>{s["title"]}</h2>
      <div class="grow" style="display:flex;flex-direction:column;justify-content:space-evenly;gap:8px;padding:4px 0;">
        {rows}
      </div>
      {caption_html}
    </div>'''


def _render_icon_flow(s, num, t):
    """Two-row pipeline diagram using SVG icons with arrows. Perfect for AI workflow visualization."""
    rows_def = s.get("rows", [])
    snake_rows = s.get("snake_rows", True)
    icon_size = s.get("icon_size", 140)   # larger default for HTML to fill the slide
    accent = t["accent"]
    accent2 = t.get("accent2", accent)
    text_color = t["text_color"]
    muted = t.get("subheading_color", "#888")

    IS = f"{icon_size}px"
    label_fs  = max(18, icon_size // 7)    # scales with icon, min 18px
    sub_fs    = max(14, icon_size // 9)
    arr_fs    = max(30, icon_size // 4)
    arr_lbl_fs = max(14, icon_size // 9)

    cell_style = f"display:flex;flex-direction:column;align-items:center;justify-content:flex-start;gap:8px;text-align:center;min-width:{icon_size+30}px;max-width:{icon_size+60}px;"
    label_style = f"font-size:{label_fs}px;font-weight:700;color:{text_color};line-height:1.2;"
    sub_style   = f"font-size:{sub_fs}px;color:{accent};font-weight:500;line-height:1.2;"
    arrow_style = f"display:flex;flex-direction:column;align-items:center;justify-content:center;gap:2px;padding:0 6px;"
    arr_char_style = f"font-size:{arr_fs}px;color:{accent};line-height:1;"
    arr_lbl_style  = f"font-size:{arr_lbl_fs}px;color:{muted};white-space:nowrap;"

    rows_html = ""
    for ri, row in enumerate(rows_def):
        items    = row.get("items", [])
        ar_labels = row.get("arrows", [])
        cells = ""
        for idx, it in enumerate(items):
            icon_file  = it.get("icon_file", "")
            icon_emoji = it.get("icon", "")
            label      = it.get("label", "")
            sublabel   = it.get("sublabel", "")
            if icon_file:
              icon_html = _render_icon_asset(
                icon_file,
                icon_emoji,
                size=icon_size,
                fit=it.get("asset_fit", "auto"),
                wrapper_class="icon-flow-asset",
              )
            elif icon_emoji:
                icon_html = f'<span style="font-size:{IS};">{icon_emoji}</span>'
            else:
                icon_html = ""
            sub_html = f'<div style="{sub_style}">{sublabel}</div>' if sublabel else ""
            has_tip = bool(it.get("tooltip"))
            tip_attr = f' data-tip="{it["tooltip"]}"' if has_tip else ""
            cursor = "pointer" if has_tip else "default"
            cells += f'<div class="icon-flow-cell" style="{cell_style}cursor:{cursor};"{tip_attr}><div>{icon_html}</div><div style="{label_style}">{label}</div>{sub_html}</div>'
            # Arrow to next item
            if idx < len(items) - 1:
                ar_lbl = ar_labels[idx] if idx < len(ar_labels) else ""
                ar_lbl_html = f'<div style="{arr_lbl_style}">{ar_lbl}</div>' if ar_lbl else ""
                cells += f'<div style="{arrow_style}"><div style="{arr_char_style}">&#8594;</div>{ar_lbl_html}</div>'
        row_style = "display:flex;align-items:center;justify-content:center;gap:8px;flex-wrap:nowrap;"
        if snake_rows and ri % 2 == 1:
            row_style += "flex-direction:row-reverse;"
        rows_html += f'<div style="{row_style}">{cells}</div>'
        # Down connector between rows
        if ri < len(rows_def) - 1:
          if snake_rows:
            side = "right" if ri % 2 == 0 else "left"
            rows_html += (
              f'<div style="width:100%;display:flex;justify-content:flex-{side};padding:0 {icon_size//2+30}px;">'
              f'<div style="font-size:{arr_fs}px;color:{accent2};line-height:1;">&#8595;</div></div>'
            )
          else:
            rows_html += (
              f'<div style="width:100%;display:flex;justify-content:center;padding:0;">'
              f'<div style="font-size:{arr_fs}px;color:{accent2};line-height:1;">&#8595;</div></div>'
            )

    caption = s.get("caption", "")
    caption_html = f'<p style="text-align:center;font-size:18px;color:{muted};margin-top:12px;">{caption}</p>' if caption else ""
    return f'''<div class="slide-content">
      <h2>{s["title"]}</h2>
      <div class="grow" style="display:flex;flex-direction:column;align-items:center;justify-content:space-evenly;padding:8px 24px;">
        {rows_html}
      </div>
      {caption_html}
    </div>'''


def _render_cycle(s, num, t):
    """SmartArt-style cycle diagram: 3–8 circles arranged in a ring with arrows."""
    steps = s.get("steps", [])
    n = len(steps)
    if n < 2:
        return _render_bullets(
            {"title": s.get("title", ""), "bullets": [st.get("label", "") for st in steps]},
            num, t,
        )
    n = min(n, 8)
    steps = steps[:n]
    arrow_labels = s.get("arrow_labels", [])
    title = s.get("title", "")
    subtitle = s.get("subtitle", "")

    accent = t["accent"]
    accent2 = t.get("accent2", accent)
    subheading = t.get("subheading_color", "#888")

    # SVG canvas
    W, H = 840, 440
    cx, cy = W / 2, H / 2

    # Geometry: ring shrinks slightly for more nodes
    ring_r = min(cx * 0.72, cy * 0.78) * max(0.72, 1.0 - (n - 3) * 0.025)
    node_r = max(44, min(82, int(ring_r * 0.35 - n * 1.2)))

    # Color gradient from accent → accent2 across nodes
    def _hex_rgb(h):
        h = h.lstrip("#")
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))

    def _lerp(c1, c2, f):
        return "#{:02x}{:02x}{:02x}".format(
            int(c1[0] + (c2[0] - c1[0]) * f),
            int(c1[1] + (c2[1] - c1[1]) * f),
            int(c1[2] + (c2[2] - c1[2]) * f),
        )

    try:
        rgb1, rgb2 = _hex_rgb(accent), _hex_rgb(accent2)
        colors = [_lerp(rgb1, rgb2, i / max(n - 1, 1)) for i in range(n)]
    except Exception:
        colors = [accent] * n

    # Node positions (clockwise from top)
    positions = []
    for i in range(n):
        angle = 2 * math.pi * i / n - math.pi / 2
        positions.append((cx + ring_r * math.cos(angle), cy + ring_r * math.sin(angle)))

    parts = [
        f'<defs><marker id="cyc-arr-{num}" markerWidth="9" markerHeight="7" '
        f'refX="8.5" refY="3.5" orient="auto" markerUnits="strokeWidth">'
        f'<polygon points="0 0, 9 3.5, 0 7" fill="{accent}" opacity="0.8"/>'
        f'</marker></defs>',
    ]

    # Arrows first (circles render on top)
    for i in range(n):
        x1, y1 = positions[i]
        x2, y2 = positions[(i + 1) % n]
        dx, dy = x2 - x1, y2 - y1
        dist = math.hypot(dx, dy)
        sx = x1 + (dx / dist) * (node_r + 5)
        sy = y1 + (dy / dist) * (node_r + 5)
        # Pull end back to leave room for arrowhead
        ex = x2 - (dx / dist) * (node_r + 16)
        ey = y2 - (dy / dist) * (node_r + 16)
        parts.append(
            f'<line x1="{sx:.1f}" y1="{sy:.1f}" x2="{ex:.1f}" y2="{ey:.1f}" '
            f'stroke="{accent}" stroke-width="2.2" opacity="0.75" '
            f'marker-end="url(#cyc-arr-{num})"/>'
        )
        if i < len(arrow_labels) and arrow_labels[i]:
            lbl = str(arrow_labels[i])
            mid_x, mid_y = (sx + ex) / 2, (sy + ey) / 2
            # Offset label toward ring center
            tcx, tcy = cx - mid_x, cy - mid_y
            tc_len = math.hypot(tcx, tcy)
            ox, oy = (tcx / tc_len * 18, tcy / tc_len * 18) if tc_len > 0 else (0, -18)
            parts.append(
                f'<text x="{mid_x + ox:.1f}" y="{mid_y + oy:.1f}" '
                f'text-anchor="middle" dominant-baseline="middle" fill="{accent}" '
                f'font-size="12" opacity="0.9" font-family="sans-serif">{lbl}</text>'
            )

    # ── SVG text-wrap helper ─────────────────────────────────────────────────
    def _svg_wrap(text, max_chars):
        """Split text into lines of at most max_chars, on word boundaries."""
        words = str(text).split()
        lines, cur = [], []
        for w in words:
            cur.append(w)
            if sum(len(x) for x in cur) + len(cur) - 1 >= max_chars:
                if len(cur) > 1:
                    lines.append(" ".join(cur[:-1]))
                    cur = [cur[-1]]
                else:
                    lines.append(cur[0])
                    cur = []
        if cur:
            lines.append(" ".join(cur))
        return lines or [text]

    def _svg_tspans(x, y_start, lines, line_h, fsize, color, bold=False):
        """Emit <text> with <tspan> children for each line, vertically centred."""
        total_h = len(lines) * line_h
        y0 = y_start - total_h / 2 + line_h / 2
        fw = 'font-weight="700" ' if bold else ''
        spans = "".join(
            f'<tspan x="{x:.1f}" dy="{"0" if i == 0 else line_h}">{l}</tspan>'
            for i, l in enumerate(lines)
        )
        return (
            f'<text x="{x:.1f}" y="{y0:.1f}" text-anchor="middle" '
            f'dominant-baseline="auto" fill="{color}" font-size="{fsize}" '
            f'{fw}font-family="sans-serif">{spans}</text>'
        )

    # Circles and labels
    fsize = max(11, min(17, node_r // 4 + 3))
    bsize = max(9,  min(14, node_r // 4 + 1))   # slightly larger than before
    lh_f  = fsize + 3   # label line-height
    lh_b  = bsize + 3   # body line-height
    # max chars per line scales with circle size
    max_label_chars = max(6, node_r // 5 + 4)
    max_body_chars  = max(8, node_r // 4 + 3)

    for i, (step, (x, y)) in enumerate(zip(steps, positions)):
        color = colors[i]
        label = step.get("label", step.get("title", f"Step {i + 1}"))
        body  = step.get("text", step.get("body", ""))

        # Soft drop-shadow
        parts.append(f'<circle cx="{x:.1f}" cy="{y + 3:.1f}" r="{node_r}" fill="rgba(0,0,0,0.18)"/>')
        parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{node_r}" fill="{color}"/>')

        if body:
            # Label sits in upper half, body in lower half
            label_lines = _svg_wrap(label, max_label_chars)
            body_lines  = _svg_wrap(body,  max_body_chars)
            label_block_h = len(label_lines) * lh_f
            body_block_h  = len(body_lines)  * lh_b
            gap = max(3, node_r * 0.08)
            total = label_block_h + gap + body_block_h
            label_cy = y - total / 2 + label_block_h / 2
            body_cy  = label_cy + label_block_h / 2 + gap + body_block_h / 2
            parts.append(_svg_tspans(x, label_cy, label_lines, lh_f, fsize, "white", bold=True))
            parts.append(_svg_tspans(x, body_cy,  body_lines,  lh_b, bsize, "rgba(255,255,255,0.95)"))
        else:
            # Label only — use the same tspan helper for consistent wrapping
            label_lines = _svg_wrap(label, max_label_chars)
            parts.append(_svg_tspans(x, y, label_lines, lh_f, fsize, "white", bold=True))

    svg_inner = "\n          ".join(parts)
    subtitle_html = (
        f'<p style="font-size:16px;color:{subheading};margin:2px 0 6px;text-align:center;">'
        f'{subtitle}</p>'
        if subtitle else ""
    )

    body_text = s.get("body", s.get("message", "")).strip()

    if body_text:
        # Ring on left (~58%), text panel on right (~42%)
        lines = [l.strip() for l in body_text.splitlines() if l.strip()]
        lines_html = "".join(
            f'<p style="margin:0 0 10px;font-size:17px;line-height:1.55;color:{t["text_color"]};">{l}</p>'
            for l in lines
        )
        panel_html = (
            f'<div style="flex:0 0 38%;padding-left:24px;border-left:3px solid {accent};'
            f'display:flex;flex-direction:column;justify-content:center;overflow:hidden;">'
            f'{lines_html}</div>'
        )
        svg_html = (
            f'<div style="flex:1;display:flex;align-items:center;justify-content:center;min-height:0;">'
            f'<svg viewBox="0 0 {W} {H}" xmlns="http://www.w3.org/2000/svg"'
            f' style="max-width:100%;max-height:100%;overflow:visible;">'
            f'{svg_inner}</svg></div>'
        )
        inner_html = (
            f'<div style="flex:1;display:flex;flex-direction:row;align-items:stretch;'
            f'min-height:0;padding:4px 20px;gap:0;">'
            f'{svg_html}{panel_html}</div>'
        )
    else:
        inner_html = (
            f'<div style="flex:1;display:flex;align-items:center;justify-content:center;'
            f'min-height:0;padding:4px 20px;">'
            f'<svg viewBox="0 0 {W} {H}" xmlns="http://www.w3.org/2000/svg"'
            f' style="max-width:100%;max-height:100%;overflow:visible;">'
            f'{svg_inner}</svg></div>'
        )

    return f'''<div class="slide-content">
      <h2>{title}</h2>
      {subtitle_html}
      {inner_html}
    </div>'''


def _render_flow(s, num, t):
    """Horizontal step flow: 2–6 rounded boxes with arrows, optional body text below."""
    steps = s.get("steps", [])
    n = min(max(len(steps), 0), 6)
    if n < 2:
        return _render_bullets(
            {"title": s.get("title", ""), "bullets": [st.get("label", "") for st in steps]},
            num, t,
        )
    steps = steps[:n]

    title     = s.get("title", "")
    body_text = s.get("body", s.get("message", "")).strip()
    accent    = t["accent"]
    accent2   = t.get("accent2", accent)

    def _hex_rgb(h):
        h = h.lstrip("#")
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))

    def _lerp(c1, c2, f):
        return "#{:02x}{:02x}{:02x}".format(
            int(c1[0] + (c2[0] - c1[0]) * f),
            int(c1[1] + (c2[1] - c1[1]) * f),
            int(c1[2] + (c2[2] - c1[2]) * f),
        )

    def _readable_text_color(bg):
        try:
            r, g, b = _hex_rgb(bg)
            luminance = (0.299 * r) + (0.587 * g) + (0.114 * b)
            return "#0f172a" if luminance > 135 else "#ffffff"
        except Exception:
            return "#ffffff"

    try:
        rgb1, rgb2 = _hex_rgb(accent), _hex_rgb(accent2)
        colors = [_lerp(rgb1, rgb2, i / max(n - 1, 1)) for i in range(n)]
    except Exception:
        colors = [accent] * n

    has_step_details = any(
      step.get("bullets")
      or step.get("description")
      or step.get("body")
      or step.get("text")
      for step in steps
    )
    fsize_label  = max(13, min(17, 19 - n))
    fsize_detail = max(11, min(14, 16 - n))

    boxes_html = []
    for i, step in enumerate(steps):
        color   = colors[i]
        text_color = _readable_text_color(color)
        label   = step.get("label", step.get("title", f"Step {i + 1}"))
        detail_items = step.get("bullets", [])
        if not detail_items:
            detail_text = step.get("description") or step.get("body") or step.get("text") or ""
            detail_items = [line.strip() for line in str(detail_text).splitlines() if line.strip()]

        details_html = "".join(
            f'<div style="font-size:{fsize_detail}px;line-height:1.45;margin:4px 0 0;opacity:0.96;">&bull; {html_mod.escape(str(item))}</div>'
            for item in detail_items
        )
        card_min_height = "170px" if has_step_details else "112px"
        boxes_html.append(
            f'<div style="flex:1;background:{color};border-radius:10px;'
            f'padding:16px 18px;color:{text_color};min-width:0;overflow:hidden;'
            f'display:flex;flex-direction:column;justify-content:flex-start;min-height:{card_min_height};">'
            f'<div style="font-size:{fsize_label}px;font-weight:700;margin-bottom:6px;'
            f'word-break:break-word;">{label}</div>'
            f'{details_html}</div>'
        )
        if i < n - 1:
            boxes_html.append(
                f'<div style="flex:0 0 auto;display:flex;align-items:center;'
                f'padding:0 5px;color:{color};font-size:26px;opacity:0.85;">&#8594;</div>'
            )

    flow_html = (
        f'<div style="display:flex;flex-direction:row;align-items:stretch;'
        f'gap:0;width:100%;">{"".join(boxes_html)}</div>'
    )

    body_html = ""
    if body_text:
        lines = [l.strip() for l in body_text.splitlines() if l.strip()]
        lines_html = "".join(
            f'<p style="margin:0 0 6px;font-size:15px;line-height:1.55;'
            f'color:{t["text_color"]};">{l}</p>'
            for l in lines
        )
        body_html = (
            f'<div style="margin-top:16px;padding-top:10px;'
            f'border-top:3px solid {accent};width:100%;">'
            f'{lines_html}</div>'
        )

    return f'''<div class="slide-content">
      <h2>{title}</h2>
      <div style="flex:1;display:flex;flex-direction:column;justify-content:center;
                  padding:8px 20px;min-height:0;gap:0;">
        {flow_html}
        {body_html}
      </div>
    </div>'''


def _render_column_flow(s, num, t):
    """2–6 side-by-side columns: coloured header + stacked item boxes.

    Kanban mode: set ``status`` on a column (or name the label "To Do",
    "WIP", "Blocked", "Done", "Abandoned", "Review") to get semantic colours.

    Items can be plain strings OR dicts::

        {"text": "...", "percent": 75, "status": "blocked"}

    ``percent`` renders a small horizontal progress bar.
    ``status`` renders a coloured dot beside the text.
    """
    # ── Kanban semantic colours ──────────────────────────────────────────────
    _KAN = {
        "todo": "#64748b", "to do": "#64748b", "backlog": "#64748b",
        "wip":  "#3b82f6", "in progress": "#3b82f6", "in_progress": "#3b82f6",
        "doing": "#3b82f6",
        "blocked": "#ef4444", "stuck": "#ef4444",
        "done": "#22c55e", "complete": "#22c55e", "completed": "#22c55e",
        "closed": "#22c55e",
        "abandoned": "#94a3b8", "cancelled": "#94a3b8", "canceled": "#94a3b8",
        "dropped": "#94a3b8",
        "review": "#f59e0b", "testing": "#f59e0b", "qa": "#f59e0b",
        "validation": "#f59e0b",
    }
    _ITEM_DOT = {
        "blocked": "#ef4444", "stuck": "#ef4444",
        "done": "#22c55e", "completed": "#22c55e",
        "wip": "#3b82f6", "in progress": "#3b82f6",
        "todo": "#64748b",
        "abandoned": "#94a3b8", "cancelled": "#94a3b8",
        "review": "#f59e0b", "testing": "#f59e0b",
    }

    columns = s.get("columns", [])
    n = min(max(len(columns), 0), 6)
    if n < 2:
        return _render_bullets(
            {"title": s.get("title", ""), "bullets": [c.get("label", "") for c in columns]},
            num, t,
        )
    columns = columns[:n]

    title   = s.get("title", "")
    accent  = t["accent"]
    accent2 = t.get("accent2", accent)

    def _hex_rgb(h):
        h = h.lstrip("#")
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))

    def _lerp(c1, c2, f):
        return "#{:02x}{:02x}{:02x}".format(
            int(c1[0] + (c2[0] - c1[0]) * f),
            int(c1[1] + (c2[1] - c1[1]) * f),
            int(c1[2] + (c2[2] - c1[2]) * f),
        )

    def _lighten(hex_color, factor=0.78):
        r, g, b = _hex_rgb(hex_color)
        return "#{:02x}{:02x}{:02x}".format(
            int(r + (255 - r) * factor),
            int(g + (255 - g) * factor),
            int(b + (255 - b) * factor),
        )

    try:
        rgb1, rgb2 = _hex_rgb(accent), _hex_rgb(accent2)
        gradient_colors = [_lerp(rgb1, rgb2, i / max(n - 1, 1)) for i in range(n)]
    except Exception:
        gradient_colors = [accent] * n

    fsize_label = max(13, min(16, 19 - n))
    fsize_item  = max(11, min(14, 16 - n))

    cols_html = []
    for i, col in enumerate(columns):
        label  = col.get("label", col.get("title", f"Col {i + 1}"))
        items  = col.get("items", col.get("bullets", []))

        # Resolve column colour: explicit status > label match > gradient
        explicit_status = col.get("status", "").lower().strip()
        color = (
            _KAN.get(explicit_status)
            or _KAN.get(label.lower().strip())
            or gradient_colors[i]
        )
        light_color = _lighten(color, 0.78)

        # Count badge in header
        count_badge = (
            f'<span style="background:rgba(255,255,255,0.25);border-radius:10px;'
            f'padding:1px 8px;font-size:{fsize_label - 2}px;'
            f'font-weight:400;margin-left:7px;">{len(items)}</span>'
        )

        # Build item HTML (supports plain strings and dicts)
        items_html_parts = []
        for item in items:
            if isinstance(item, dict):
                text        = item.get("text", str(item))
                percent     = item.get("percent")
                item_status = item.get("status", "").lower().strip()
            else:
                text        = str(item)
                percent     = None
                item_status = ""

            # Status dot
            dot_html = ""
            if item_status and item_status in _ITEM_DOT:
                dot_color = _ITEM_DOT[item_status]
                dot_html = (
                    f'<span style="display:inline-block;width:8px;height:8px;'
                    f'border-radius:50%;background:{dot_color};'
                    f'margin-right:5px;vertical-align:middle;flex-shrink:0;"></span>'
                )

            # Progress bar
            bar_html = ""
            if percent is not None:
                pct = max(0, min(100, int(percent)))
                bar_html = (
                    f'<div style="margin-top:5px;background:#cbd5e1;border-radius:3px;'
                    f'height:5px;overflow:hidden;">'
                    f'<div style="width:{pct}%;background:{color};'
                    f'height:100%;border-radius:3px;"></div></div>'
                    f'<div style="font-size:{fsize_item - 2}px;color:#64748b;'
                    f'text-align:right;margin-top:1px;">{pct}%</div>'
                )

            items_html_parts.append(
                f'<div style="text-align:center;color:{color};font-size:18px;'
                f'line-height:1;margin:2px 0;">&#8595;</div>'
                f'<div style="background:{light_color};border-radius:7px;'
                f'padding:7px 10px;font-size:{fsize_item}px;color:#1e293b;'
                f'word-break:break-word;">'
                f'<div style="display:flex;align-items:center;justify-content:center;">'
                f'{dot_html}<span>{text}</span></div>'
                f'{bar_html}'
                f'</div>'
            )

        items_html = "".join(items_html_parts)

        cols_html.append(
            f'<div style="flex:1;display:flex;flex-direction:column;gap:0;min-width:0;">'
            f'<div style="background:{color};border-radius:8px;padding:10px 12px;'
            f'color:white;font-weight:700;text-align:center;font-size:{fsize_label}px;">'
            f'{label}{count_badge}</div>'
            f'{items_html}'
            f'</div>'
        )

    return f'''<div class="slide-content">
      <h2>{title}</h2>
      <div style="flex:1;display:flex;align-items:center;justify-content:center;
                  padding:8px 20px;min-height:0;">
        <div style="display:flex;flex-direction:row;gap:10px;align-items:flex-start;
                    width:100%;">
          {"".join(cols_html)}
        </div>
      </div>
    </div>'''


# ── ECharts chart layout ───────────────────────────────────────────────────────

_ECHART_COUNTER = 0

def _render_chart(s, num, t):
    """
    Renders an Apache ECharts visualisation embedded inside the slide.

    JSON fields:
      title          (str)   — slide heading
      chart_type     (str)   — hint: "bar" | "line" | "pie" | "gauge" | "radar"
                               | "network" | "treemap" | "sankey" | "scatter"
                               (informational only — the real config is in echarts_option)
      echarts_option (dict)  — raw ECharts option object; merged with theme defaults
      caption        (str)   — optional footnote / source
    """
    import json as _json
    global _ECHART_COUNTER
    _ECHART_COUNTER += 1
    chart_id = f"echart-{num}-{_ECHART_COUNTER}"

    option   = s.get("echarts_option", {})
    caption  = s.get("caption", "")
    accent   = t["accent"]
    accent2  = t.get("accent2", "#00b4d8")
    bg_color = t["bg_color"]
    text_col = t["text_color"]
    muted    = t.get("subheading_color", "#888")

    # Serialise the option to JS-safe JSON
    option_json = _json.dumps(option, ensure_ascii=False)

    caption_html = f'<p style="font-size:15px;color:{muted};margin-top:6px;font-style:italic;">{caption}</p>' if caption else ""

    # Register to the global deferred queue — actual init happens after ECharts
    # CDN loads and after the slide becomes active (goTo hook).
    return f'''<div class="slide-content">
      <h2>{s.get("title","")}</h2>
      <div class="grow" style="display:flex;flex-direction:column;min-height:0;padding:4px 0;">
        <div id="{chart_id}" class="echart-pending"
             style="width:100%;flex:1;min-height:200px;"></div>
        {caption_html}
      </div>
    </div>
<script>
window._echartQueue = window._echartQueue || {{}};
window._echartTheme = window._echartTheme || {{
  accent: '{accent}', accent2: '{accent2}',
  textCol: '{text_col}', muted: '{muted}'
}};
window._echartQueue['{chart_id}'] = {option_json};
</script>'''


from scene import render_html as _render_scene

LAYOUT_RENDERERS = {
    "scene": _render_scene,
    "title": _render_title,
    "section": _render_section,
    "bullets": _render_bullets,
    "two_column": _render_two_column,
    "comparison": _render_comparison,
    "diagram": _render_diagram,
    "table": _render_table,
    "timeline": _render_timeline,
    "quote": _render_quote,
    "key_points": _render_key_points,
    "icon_grid": _render_icon_grid,
    "icon_flow": _render_icon_flow,
    "explain_split": _render_explain_split,
    "agenda": _render_agenda,
    "stats": _render_stats,
    "step_by_step": _render_step_by_step,
    "code_snippet": _render_code_snippet,
    "checklist": _render_checklist,
    "image_text": _render_image_text,
    "progression": _render_progression,
    "canvas": _render_canvas,
    "journey": _render_journey,
    "person_grid": _render_person_grid,
    "cycle": _render_cycle,
    "flow": _render_flow,
    "column_flow": _render_column_flow,
    "chart": _render_chart,
}


# ── HTML Assembly ─────────────────────────────────────────────────────────────

def build_html(deck: dict, theme: dict, icons: dict = None, narrate: bool = True,
               narration_mode: str = "browser", audio_narration_sources: list = None,
               json_dir: Path = None, deck_storage_key: str = "",
               audio_narration_voices: dict = None, default_audio_voice: str = "",
               narration_pause: float = 0.6) -> str:
    global _ICONS, _LOGO_ICON_NAMES, _JSON_DIR
    _ICONS = icons or {}
    if json_dir is not None:
        _JSON_DIR = json_dir
    slides_data = deck.get("slides", [])
    meta = deck.get("meta", {})
    reference_mode = meta.get('visual_mode') == 'reference'
    reference_theme_hidden = 'hidden' if reference_mode else ''
    title = meta.get("title") or deck.get("title") or "Presentation"
    resolved_storage_key = deck_storage_key or f"pptx-forge-notes::{title}"
    t = theme  # shorthand

    # ── Deck-level metadata ────────────────────────────────────────────────────
    _company         = html_mod.escape(deck.get("company", ""))
    _author          = html_mod.escape(deck.get("author", ""))
    _confidentiality = html_mod.escape(deck.get("confidentiality", ""))
    _deck_date       = html_mod.escape(deck.get("date", ""))
    _email           = html_mod.escape(deck.get("email", ""))
    _site            = html_mod.escape(deck.get("site", ""))
    _maturity        = html_mod.escape(deck.get("maturity", ""))
    _valid_until     = html_mod.escape(deck.get("valid_until", ""))
    # Confidentiality colour map
    _conf_colors = {
        "secret":       ("#ef4444", "🔴"),
        "top secret":   ("#dc143c", "🔴"),
        "confidential": ("#f59e0b", "🔒"),
        "internal":     ("#3b82f6", "🔵"),
        "public":       ("#22c55e", "🟢"),
    }
    _conf_key = _confidentiality.lower()
    _conf_color, _conf_icon = _conf_colors.get(_conf_key, ("#888", "ℹ"))
    # Maturity colour map
    _mat_colors = {
        "ideation":         ("#a855f7", "💡"),
        "proof of concept": ("#3b82f6", "🔬"),
        "poc":              ("#3b82f6", "🔬"),
        "proof of value":   ("#f59e0b", "📊"),
        "pov":              ("#f59e0b", "📊"),
        "production":       ("#22c55e", "✅"),
        "production ready": ("#22c55e", "✅"),
    }
    _mat_key = _maturity.lower()
    _mat_color, _mat_icon = _mat_colors.get(_mat_key, ("#6b7280", "📌"))
    # Build the meta bar HTML (only if at least one field is present)
    _has_meta = any([_company, _author, _confidentiality, _deck_date, _email, _site, _maturity, _valid_until])
    if _has_meta:
        # Build visible pills for the control dock. The status colour is shown as a
        # small dot so the label text itself keeps the dock's readable text colour.
        _pill_parts = []
        if _confidentiality:
            _pill_parts.append(f'<span class="dm-pill dm-pill-key" style="--dm-c:{_conf_color};">{_confidentiality.upper()}</span>')
        if _maturity:
            _pill_parts.append(f'<span class="dm-pill dm-pill-key" style="--dm-c:{_mat_color};">{_maturity}</span>')
        if _author:
            _pill_parts.append(f'<span class="dm-pill dm-pill-extra">@{_author}</span>')
        if _deck_date:
            _pill_parts.append(f'<span class="dm-pill dm-pill-extra">{_deck_date}</span>')
        _pills_html = "".join(_pill_parts)
        # Full detail shown in popup on hover
        _popup_rows = []
        if _company:
            _popup_rows.append(f'<div><span class="dm-pop-label">Company</span><span class="dm-pop-val">{_company}</span></div>')
        if _confidentiality:
            _popup_rows.append(f'<div><span class="dm-pop-label">Classification</span><span class="dm-pop-val" style="color:{_conf_color};font-weight:700;">{_conf_icon} {_confidentiality.upper()}</span></div>')
        if _maturity:
            _mat_legend = (
                '<div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:4px;">'
                '<span style="font-size:10px;padding:1px 7px;border-radius:10px;background:rgba(168,85,247,0.15);color:#a855f7;border:1px solid rgba(168,85,247,0.25);">\U0001f4a1 Ideation</span>'
                '<span style="font-size:10px;padding:1px 7px;border-radius:10px;background:rgba(59,130,246,0.15);color:#3b82f6;border:1px solid rgba(59,130,246,0.25);">\U0001f52c PoC</span>'
                '<span style="font-size:10px;padding:1px 7px;border-radius:10px;background:rgba(245,158,11,0.15);color:#f59e0b;border:1px solid rgba(245,158,11,0.25);">\U0001f4ca PoV</span>'
                '<span style="font-size:10px;padding:1px 7px;border-radius:10px;background:rgba(34,197,94,0.15);color:#22c55e;border:1px solid rgba(34,197,94,0.25);">\u2705 Production</span>'
                '</div>'
            )
            _popup_rows.append(
                f'<div><span class="dm-pop-label">Maturity</span>'
                f'<span class="dm-pop-val" style="color:{_mat_color};font-weight:600;">{_mat_icon} {_maturity}</span></div>'
                f'<div style="padding-left:116px;margin-top:-4px;">{_mat_legend}</div>'
            )
        if _author:
            _popup_rows.append(f'<div><span class="dm-pop-label">Author</span><span class="dm-pop-val">@{_author}</span></div>')
        if _email:
            _popup_rows.append(f'<div><span class="dm-pop-label">Email</span><span class="dm-pop-val"><a href="mailto:{_email}" style="color:{t["accent"]};text-decoration:none;">{_email}</a></span></div>')
        if _site:
            _site_display = _site.replace("https://", "").replace("http://", "")
            _popup_rows.append(f'<div><span class="dm-pop-label">Site</span><span class="dm-pop-val"><a href="{_site}" target="_blank" rel="noopener" style="color:{t["accent"]};text-decoration:none;">{_site_display}</a></span></div>')
        if _deck_date:
            _popup_rows.append(f'<div><span class="dm-pop-label">Date</span><span class="dm-pop-val">{_deck_date}</span></div>')
        if _valid_until:
            _popup_rows.append(f'<div><span class="dm-pop-label">Valid until</span><span class="dm-pop-val" style="color:#94a3b8;">⏳ {_valid_until}</span></div>')
        _popup_html = "\n".join(_popup_rows)
        _meta_bar_html = f'''
<!-- Deck metadata: summary pills + "Deck details" disclosure -->
<div id="deck-meta-bar">
  <div id="deck-meta-pills">{_pills_html}</div>
  <button type="button" id="deck-meta-btn" class="pf-btn pf-icon-btn" aria-label="Deck details" data-tip="Deck details"
    aria-expanded="false" aria-controls="deck-meta-popup">{_PF_ICONS["info"]}</button>
  <div id="deck-meta-popup" role="region" aria-label="Deck details" hidden>
    {_popup_html}
  </div>
</div>'''
    else:
        _meta_bar_html = ""
    _meta_sep_html = '<span class="pf-sep" aria-hidden="true"></span>' if _meta_bar_html else ""

    # Build slide HTML
    slides_html = []
    notes_json = []
    narration_json = []
    for i, slide in enumerate(slides_data):
        layout = slide.get("layout", "bullets")
        renderer = LAYOUT_RENDERERS.get(layout, _render_bullets)
        inner = renderer(slide, i + 1, t)
        notes = html_mod.escape(slide.get("notes", ""))
        notes_json.append(notes)
        # narration: rich voice text — must NOT be HTML-escaped (spoken via Web Speech API)
        narration_text = (slide.get("narration") or slide.get("notes", "")) if narrate else ""
        narration_json.append(narration_text)

        # Section slides don't need the accent bar
        accent_bar = '' if layout == 'section' else '<div class="accent-bar"></div>'

        # Icon watermark — explicit JSON field only (LLM assigns, not auto-detected)
        _NO_WATERMARK_HTML = {"icon_grid", "icon_flow", "diagram", "person_grid"}
        icon_name = slide.get("icon")
        icon_opacity = slide.get("icon_opacity", 0.07)
        if icon_name and layout not in _NO_WATERMARK_HTML:
            _svg = _get_icon_svg(icon_name, size=0, tint_mode="none")  # size=0 → no width/height override
            # Strip forced width/height so CSS controls the watermark size
            _svg = _re.sub(r'\s*width="0"', '', _svg)
            _svg = _re.sub(r'\s*height="0"', '', _svg)
            # HTML corner icon needs higher opacity than PPTX large background watermark
            _html_opacity = icon_opacity if icon_opacity != 0.07 else 0.45
            icon_watermark = f'<div class="icon-watermark" style="opacity:{_html_opacity}">{_svg}</div>' if _svg else ''
        else:
            icon_watermark = ''

        slides_html.append(f'''
    <section class="slide" id="slide-{i+1}" data-index="{i}">
      {accent_bar}
      {icon_watermark}
      {inner}
      <div class="slide-number">{i+1}</div>
    </section>''')

    all_slides = "\n".join(slides_html)
    notes_js = json.dumps(notes_json, ensure_ascii=False)
    narration_js = json.dumps(narration_json, ensure_ascii=False)
    audio_sources_js = json.dumps(audio_narration_sources or [], ensure_ascii=False)
    # One voice already lives in the legacy primary array used by PPTX/video.
    # Avoid embedding a second copy of a long single-narrator presentation.
    selectable_voices = audio_narration_voices if len(audio_narration_voices or {}) > 1 else {}
    audio_voices_js = json.dumps(selectable_voices, ensure_ascii=False)
    default_audio_voice_js = json.dumps(default_audio_voice)
    narration_mode_js = json.dumps(narration_mode)
    storage_key_js = json.dumps(resolved_storage_key, ensure_ascii=False)

    # Narration UI controls — omitted when narrate=False. They sit in one flex group
    # inside the control dock, so they can never overlap whatever their label width.
    _narration_ui = "" if not narrate else f"""\
  <div class="pf-group pf-left" role="group" aria-label="Narration">
    <button type="button" id="narrate-btn" class="pf-btn pf-primary" data-state="stopped"
      aria-label="Play narration" data-tip="Play narration" onclick="toggleNarration()">
      <span class="pf-ico pf-ico-play">{_PF_ICONS['play']}</span><span class="pf-ico pf-ico-pause">{_PF_ICONS['pause']}</span>
      <span class="pf-label" id="narrate-label">Listen</span>
    </button>
    <button type="button" id="narrate-stop-btn" class="pf-btn pf-icon-btn pf-danger" hidden
      aria-label="Stop narration" data-tip="Stop narration" onclick="stopNarration()">{_PF_ICONS['stop']}</button>
    <button type="button" id="cc-btn" class="pf-btn pf-icon-btn" aria-pressed="false"
      aria-label="Subtitles" data-tip="Subtitles: off" onclick="toggleCC()">{_PF_ICONS['captions']}</button>
    <label class="sr-only" for="voice-picker">Narration voice</label>
    <select id="voice-picker" class="pf-select" data-tip="Narration voice"></select>
  </div>"""
    _subtitle_ui = "" if not narrate else """\
<div id="subtitle-bar" role="status" aria-live="polite" aria-atomic="true"></div>"""

    # Theme index for the JS cycler (custom=0, dark=1, light=2, high-contrast=3, others=0)
    _switcher_order = ["custom", "dark", "light", "high-contrast"]
    _theme_name = t.get("_theme_name") or next((k for k, v in THEMES.items() if v is t), None) or next((k for k, v in THEMES.items() if v.get("bg_color") == t.get("bg_color")), "custom")
    _theme_idx = _switcher_order.index(_theme_name) if _theme_name in _switcher_order else 0
    # Body class for CSS theme selector (e.g. "theme-dark")
    _body_class_map = {"custom": "theme-custom", "dark": "theme-dark", "light": "theme-light", "high-contrast": "theme-hc"}
    _body_class = _body_class_map.get(_theme_name, "")
    if reference_mode:
        _body_class += ' pf-reference'

    return f'''<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=1920, height=1080">
<title>{html_mod.escape(title)}</title>
<style>
/* ── Reset ─────────────────────────────────────────────────── */
*, *::before, *::after {{ margin:0; padding:0; box-sizing:border-box; }}

html, body {{
  width: 100vw; height: 100vh; overflow: hidden;
  font-family: 'Segoe UI', 'Helvetica Neue', Arial, sans-serif;
  background: #111;
  color: {t["text_color"]};
}}

/* ── Slide Container ───────────────────────────────────────── */
.deck {{ width:100vw; height:100vh; position:relative; }}
body.pf-reference #progress {{ display:none; }}
body.pf-reference #notes-panel:not(.visible),
body.pf-reference #node-tip:not(.visible),
body.pf-reference #anno-panel:not(.visible) {{ visibility:hidden; }}

.slide {{
  position: absolute; top:0; left:0;
  width: 100vw; height: 100vh;
  background: {t["bg_color"]};
  display: flex; flex-direction: column;
  padding: 36px 60px 46px;
  opacity: 0;
  transform: translateX(60px);
  transition: opacity 0.5s ease, transform 0.5s ease;
  pointer-events: none;
  overflow: hidden;
}}
.slide.active {{
  opacity: 1; transform: translateX(0);
  pointer-events: auto; z-index: 2;
}}
.slide.prev {{
  opacity: 0; transform: translateX(-60px);
}}

/* Readable in script-free file viewers. Presentation mode opts in after init. */
html:has(body:not(.pf-ready)), body:not(.pf-ready) {{ height:auto; overflow:auto; }}
body:not(.pf-ready) .deck {{ height:auto; }}
body:not(.pf-ready) .slide {{ position:relative; width:100vw; height:56.25vw;
  min-height:360px; opacity:1; transform:none; pointer-events:auto; margin-bottom:12px; }}
body:not(.pf-ready) .pf-dock, body:not(.pf-ready) .nav-arrow,
body:not(.pf-ready) .scene-controls, body:not(.pf-ready) #progress,
body:not(.pf-ready) #notes-panel, body:not(.pf-ready) #anno-panel {{ display:none!important; }}
body:not(.pf-ready) .reveal-item {{ opacity:1; transform:none; }}
body:not(.pf-ready) .pf-scene .scene-stage {{ height:100%; }}

/* ── Typography ────────────────────────────────────────────── */
h1 {{ font-size:52px; font-weight:700; line-height:1.15; margin-bottom:20px;
     color:{t["heading_color"]}; }}
h2 {{ font-size:38px; font-weight:600; line-height:1.2; margin-bottom:10px;
     color:{t["heading_color"]}; }}
h3 {{ font-size:26px; font-weight:600; margin-bottom:12px;
     color:{t["subheading_color"]}; }}
p, li {{ font-size:22px; line-height:1.5; }}
ul, ol {{ padding-left:36px; }}
li {{ margin-bottom:10px; }}
li::marker {{ color:{t["accent"]}; }}

/* ── Utility ───────────────────────────────────────────────── */
.slide-content {{
  flex:1; display:flex; flex-direction:column;
  min-height:0; /* allow shrinking */
}}
.center-content {{ display:flex; align-items:center; justify-content:center; }}
.two-col {{ display:flex; gap:40px; flex:1; min-height:0; }}
.two-col > * {{ flex:1; min-width:0; }}
.grow {{ flex:1; min-height:0; }}

.badge {{
  display:inline-block; padding:6px 18px; border-radius:20px;
  font-size:18px; font-weight:600; letter-spacing:0.5px; margin-bottom:12px;
}}

/* ── Accent Bar ────────────────────────────────────────────── */
.accent-bar {{
  position:absolute; top:0; left:0; width:100%; height:6px;
  background: linear-gradient(90deg, {t["accent"]}, {t["accent2"]});
}}

/* ── Icon Watermark ────────────────────────────────────────── */
.icon-watermark {{
  position:absolute; top:18px; right:24px;
  width:104px; height:104px;
  display:flex; align-items:center; justify-content:center;
  pointer-events:none; z-index:0;
}}
.icon-watermark svg {{
  width:100%; height:100%;
}}

/* ── Theme-aware SVG / Image Treatment ────────────────────── */
.pf-inline-svg {{
  display:block; max-width:100%; max-height:100%;
}}
.pf-inline-image {{
  display:block; max-width:100%; max-height:100%; object-fit:contain;
}}
.pf-icon-asset {{
  display:flex; align-items:center; justify-content:center;
  width:100%; min-height:var(--asset-size, 80px);
}}
.pf-icon-asset--icon {{
  width:var(--asset-size, 80px); height:var(--asset-size, 80px);
}}
.pf-icon-asset--logo {{
  min-width:min(100%, calc(var(--asset-size, 80px) * 2.8));
  min-height:calc(var(--asset-size, 80px) * 1.12);
  padding:10px 14px;
  border-radius:18px;
  border:1px solid rgba(148,163,184,0.16);
  box-shadow:0 12px 26px rgba(15,23,42,0.16);
}}
.pf-icon-asset--logo-light {{
  background:linear-gradient(180deg, rgba(255,255,255,0.98), rgba(241,245,249,0.96));
  border-color:rgba(15,23,42,0.08);
}}
.pf-icon-asset--logo-dark {{
  background:linear-gradient(180deg, rgba(9,18,46,0.98), rgba(15,23,42,0.94));
  border-color:rgba(197,213,249,0.18);
  box-shadow:0 16px 30px rgba(2,6,23,0.28), inset 0 1px 0 rgba(255,255,255,0.05);
}}
.pf-logo-mark {{
  width:min(100%, calc(var(--asset-size, 80px) * 2.5));
  height:calc(var(--asset-size, 80px) * 1.05);
}}
.kp-icon-asset, .icon-grid-asset, .icon-flow-asset, .journey-asset, .explain-split-asset, .canvas-item-asset {{
  width:100%;
}}
.image-text-visual {{
  min-height:320px; height:100%;
  display:flex; align-items:center; justify-content:center;
  padding:28px; border-radius:20px;
  background:linear-gradient(180deg, rgba(15,23,42,0.04), rgba(15,23,42,0.08));
  border:1px solid rgba(15,23,42,0.08);
  box-shadow: inset 0 1px 0 rgba(255,255,255,0.35);
  overflow:hidden;
}}
.image-text-visual--diagram {{ padding:18px 22px; }}
.image-text-visual--empty {{ background:rgba(255,255,255,0.05); border-style:dashed; }}
.image-text-img {{
  width:100%; height:100%; object-fit:contain; border-radius:12px;
}}
.image-text-visual .mermaid {{ max-height:58vh; width:100%; }}

/* ── Journey Layout ───────────────────────────────────────── */
.journey-track {{
  display:flex; align-items:flex-end; justify-content:center;
  gap:14px; padding:24px 0 8px;
}}
.journey-step {{
  flex:1 1 0; min-width:0;
  display:flex; flex-direction:column; gap:10px;
}}
.journey-step-badge {{
  align-self:flex-start;
  padding:6px 12px; border-radius:999px;
  color:#fff; font-size:13px; font-weight:800; letter-spacing:0.04em;
  box-shadow:0 10px 22px rgba(0,0,0,0.16);
}}
.journey-step-card {{
  height:100%; display:flex; flex-direction:column; gap:10px;
  padding:22px 20px;
}}
.journey-step-icon {{ min-height:72px; display:flex; align-items:center; }}
.journey-link {{
  flex:0 0 44px; display:flex; flex-direction:column;
  align-items:center; justify-content:center; gap:8px; padding-bottom:28px;
}}
.journey-link-line {{ width:100%; height:4px; border-radius:999px; opacity:0.95; }}
.journey-link-arrow {{ font-size:22px; line-height:1; font-weight:900; }}

/* ── Progression Layout ───────────────────────────────────── */
.progression-layout {{ display:flex; flex-direction:column; }}
.progression-subtitle {{ font-size:20px; margin:4px 0 0; }}
.progression-body {{ font-size:19px; line-height:1.55; max-width:86%; margin:10px 0 0; }}
.progression-board-wrap {{ display:flex; align-items:stretch; justify-content:center; padding:18px 0 12px; }}
.progression-board {{
  position:relative; width:100%; min-height:380px;
  padding:28px 8px 10px;
}}
.progression-rail {{
  position:absolute; left:5%; right:5%; top:78px; height:6px; border-radius:999px;
  background:linear-gradient(90deg, rgba(58,139,255,0.38), rgba(124,77,255,0.28));
  opacity:0.95;
}}
.progression-grid {{
  position:relative; z-index:1; height:100%;
  display:grid; grid-template-columns:repeat(var(--progression-cols, 6), minmax(0, 1fr));
  gap:18px; align-items:stretch;
}}
.progression-step {{ min-width:0; display:flex; flex-direction:column; gap:12px; }}
.progression-step-chip {{
  align-self:flex-start; padding:7px 12px; border-radius:999px;
  color:#fff; font-size:13px; font-weight:800; letter-spacing:0.04em;
  box-shadow:0 12px 28px rgba(0,0,0,0.18);
}}
.progression-step-card {{
  flex:1 1 auto; min-height:250px;
  display:flex; flex-direction:column; gap:10px;
  padding:22px 18px 20px;
}}
.progression-step-icon {{ min-height:52px; display:flex; align-items:center; }}
.progression-step-title {{ font-size:24px; font-weight:800; line-height:1.1; }}
.progression-step-sublabel {{ font-size:13px; font-weight:800; letter-spacing:0.05em; text-transform:uppercase; }}
.progression-step-detail {{ font-size:16px; line-height:1.45; }}
.progression-takeaway {{
  margin-top:8px; padding:18px 22px;
  border-left:4px solid var(--accent, #3a8bff);
}}
.progression-takeaway-label {{ font-size:13px; font-weight:800; letter-spacing:0.05em; text-transform:uppercase; }}
.progression-takeaway-text {{ font-size:24px; line-height:1.35; margin-top:6px; }}


body.theme-light .progression-rail {{ background:linear-gradient(90deg, rgba(0,82,204,0.25), rgba(0,135,90,0.22)); }}
body.theme-light .progression-step-card {{ background:#ffffff; border-color:rgba(15,23,42,0.1); box-shadow:0 10px 24px rgba(15,23,42,0.08); }}
body.theme-light .progression-takeaway {{ background:#ffffff; border-color:rgba(15,23,42,0.12); }}

/* ── Canvas Layout ────────────────────────────────────────── */
.canvas-board-wrap {{
  display:flex; align-items:center; justify-content:center; padding:14px 0 6px;
}}
.canvas-board {{
  position:relative; width:100%; height:62vh; min-height:420px;
  border-radius:28px; overflow:hidden;
  background:
    radial-gradient(circle at top left, rgba(58,139,255,0.12), transparent 32%),
    radial-gradient(circle at bottom right, rgba(124,77,255,0.14), transparent 28%),
    linear-gradient(180deg, rgba(255,255,255,0.04), rgba(255,255,255,0.02));
  border:1px solid rgba(148,163,184,0.16);
  box-shadow: inset 0 1px 0 rgba(255,255,255,0.08);
}}
.canvas-links {{
  position:absolute; inset:0; width:100%; height:100%; pointer-events:none;
}}
.canvas-link-label {{
  font-size:3.1px; font-weight:700; letter-spacing:0.02em;
  paint-order:stroke; stroke:rgba(6,18,72,0.72); stroke-width:0.9px;
}}
.canvas-item {{
  position:absolute; padding:0; border-radius:22px;
}}
.canvas-item-inner {{
  height:100%; display:flex; gap:14px; align-items:center;
  padding:16px 18px; border-radius:22px;
  background:rgba(6,18,72,0.88);
  border:1px solid rgba(58,139,255,0.18);
  box-shadow:0 20px 44px rgba(0,0,0,0.2), inset 0 1px 0 rgba(255,255,255,0.06);
  color:#f8fbff;
}}
.canvas-item--accent .canvas-item-inner {{
  background:linear-gradient(180deg, rgba(58,139,255,0.22), rgba(6,18,72,0.92));
  border-color:rgba(58,139,255,0.35);
}}
.canvas-item--outline .canvas-item-inner {{
  background:rgba(6,18,72,0.55); border:2px solid var(--canvas-accent, #3a8bff);
}}
.canvas-item-copy {{ display:flex; flex-direction:column; gap:6px; min-width:0; flex:1 1 auto; }}
.canvas-item-title {{ font-size:22px; font-weight:800; line-height:1.15; color:#f8fbff; }}
.canvas-item-note {{ font-size:13px; font-weight:700; color:var(--canvas-accent, #3a8bff); text-transform:uppercase; letter-spacing:0.05em; }}
.canvas-item-body {{ font-size:16px; color:rgba(255,255,255,0.82); line-height:1.45; }}
.canvas-item-image {{ width:100%; height:100%; max-width:220px; object-fit:contain; }}
.canvas-item-asset {{ flex:0 0 auto; width:auto; max-width:42%; min-width:0; }}
.canvas-item-asset.pf-icon-asset--logo {{ min-width:min(100%, calc(var(--asset-size, 80px) * 2.1)); padding:8px 12px; border-radius:16px; }}
.canvas-item-asset .pf-logo-mark {{ width:min(100%, calc(var(--asset-size, 80px) * 1.95)); height:calc(var(--asset-size, 80px) * 0.92); }}

/* ── Slide Number ──────────────────────────────────────────── */
.slide-number {{
  position:absolute; bottom:60px; right:40px;
  font-size:15px; color:rgba(255,255,255,0.55); font-weight:500;
  background:rgba(0,0,0,0.35); padding:2px 8px; border-radius:10px;
  letter-spacing:0.5px;
}}

/* ── Cards ─────────────────────────────────────────────────── */
.card {{
  background:#f8f9fa; border-radius:16px; padding:28px;
  border:1px solid #e9ecef;
  transition: transform 0.2s, box-shadow 0.2s;
}}
.card-accent {{ border-left:5px solid {t["accent"]}; }}
.hover-lift:hover {{
  transform: translateY(-4px);
  box-shadow: 0 8px 24px rgba(0,0,0,0.12);
}}

/* ── Table ─────────────────────────────────────────────────── */
table {{ width:100%; border-collapse:collapse; font-size:20px; height:100%; }}
th {{ background:{t["accent"]}; color:white; padding:14px 18px; text-align:left; font-weight:600; }}
td {{ padding:0 18px; border-bottom:1px solid #dee2e6; vertical-align:middle; }}
tbody {{ height:100%; }}
tbody tr {{ height:1px; }} /* stretch rows equally */
tr:nth-child(even) td {{ background:#f8f9fa; }}
tr {{ transition: background 0.15s; }}
tr:hover td {{ background:#e3f2fd !important; }}

/* ── Callout ───────────────────────────────────────────────── */
.callout {{
  background:#f0f6ff; border-left:5px solid {t["accent"]};
  padding:20px 28px; border-radius:0 12px 12px 0;
  font-size:22px; line-height:1.5; margin-top:20px;
}}

/* ── Pros/Cons Columns ─────────────────────────────────────── */
.pros {{ background:#e8f5e9; border-radius:16px; padding:28px; }}
.pros h3 {{ color:#2e7d32; }}
.cons {{ background:#ffebee; border-radius:16px; padding:28px; }}
.cons h3 {{ color:#c62828; }}

/* ── Icon List ─────────────────────────────────────────────── */
.icon-list {{ list-style:none; padding-left:0; }}
.icon-list li {{ padding-left:36px; position:relative; margin-bottom:12px; }}
.icon-list li::before {{
  content: attr(data-icon); position:absolute; left:0; top:0; font-size:20px;
}}

/* ── Timeline ──────────────────────────────────────────────── */
.timeline {{ display:flex; gap:20px; flex:1; align-items:stretch; margin-top:24px; }}
.timeline-phase {{
  flex:1; border-radius:16px; padding:24px; display:flex; flex-direction:column;
  border-top:5px solid {t["accent"]}; background:#f8f9fa;
  transition: transform 0.2s, box-shadow 0.2s;
}}
.timeline-phase:hover {{
  transform: translateY(-4px);
  box-shadow: 0 6px 20px rgba(0,0,0,0.1);
}}
.timeline-phase h3 {{ font-size:20px; margin-bottom:6px; }}
.timeline-phase .phase-time {{
  font-size:16px; color:{t["accent"]}; font-weight:600; margin-bottom:12px;
}}
.timeline-phase ul {{ font-size:18px; }}
.timeline-phase li {{ margin-bottom:6px; }}

/* ── Key Points Grid ───────────────────────────────────────── */
.points-grid {{
  display:grid; gap:24px; margin-top:24px; flex:1; align-content:start;
}}

/* ── Mermaid ───────────────────────────────────────────────── */
.mermaid {{ display:flex; align-items:center; justify-content:center; width:100%;
  max-height:70vh; overflow:hidden; }}
.mermaid svg {{ max-width:100%; max-height:100%; height:auto !important; }}
/* Interactive: nodes receive pointer events and get cursor */
.mermaid svg g[data-id], .mermaid .node {{ pointer-events:all !important; cursor:pointer; transition: filter 0.2s; }}
.mermaid svg g[data-id]:hover, .mermaid .node:hover {{ filter: brightness(1.2) drop-shadow(0 2px 10px rgba(0,0,0,0.35)); }}
/* Readable message text */
.mermaid .messageText, .mermaid text.messageText {{ fill:#333 !important; }}

/* ── Footer Brand ──────────────────────────────────────────── */
.footer-brand {{
  position:absolute; bottom:20px; left:70px;
  font-size:14px; color:#aaa; font-weight:300; letter-spacing:1px;
}}

/* ── Control dock (bottom bar) ─────────────────────────────── */
/* Three floating groups on one grid: narration (left), slide navigation (centre),
   tools + deck details (right). Side tracks never shrink below their content, so
   the groups cannot overlap; narrow screens drop secondary items instead. */
.pf-dock {{
  --pf-bg: rgba(4,14,60,0.86); --pf-solid: #0a1a5c; --pf-border: rgba(150,180,255,0.30);
  --pf-fg: #eef3ff; --pf-muted: #b9c8f0; --pf-hover: rgba(150,180,255,0.18);
  --pf-accent: #1f6fe5; --pf-on-accent: #ffffff; --pf-danger: #ff9b9b; --pf-danger-bg: rgba(239,68,68,0.20);
  --pf-focus: #9cc2ff; --pf-dot: rgba(214,226,255,0.55); --pf-dot-active: #5aa0ff;
  --pf-shadow: 0 8px 28px rgba(0,0,0,0.35);
  position: fixed; left: 16px; right: 16px; bottom: 16px; z-index: 160;
  display: grid; align-items: center; gap: 12px;
  grid-template-columns: minmax(max-content,1fr) auto minmax(max-content,1fr);
  pointer-events: none;
  font-family: system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
  transition: opacity 0.25s ease, transform 0.25s ease, right 0.35s ease;
}}
body.theme-dark .pf-dock {{
  --pf-bg: rgba(15,23,42,0.88); --pf-solid: #1e293b; --pf-border: rgba(148,163,184,0.30);
  --pf-fg: #f1f5f9; --pf-muted: #cbd5e1; --pf-hover: rgba(148,163,184,0.18);
  --pf-accent: #2563eb; --pf-focus: #93c5fd; --pf-dot: rgba(203,213,225,0.55); --pf-dot-active: #60a5fa;
}}
body.theme-light .pf-dock {{
  --pf-bg: rgba(255,255,255,0.90); --pf-solid: #ffffff; --pf-border: rgba(15,23,42,0.16);
  --pf-fg: #0f172a; --pf-muted: #475569; --pf-hover: rgba(15,23,42,0.07);
  --pf-accent: #1d4ed8; --pf-danger: #b91c1c; --pf-danger-bg: rgba(220,38,38,0.10);
  --pf-focus: #1d4ed8; --pf-dot: #7b879c; --pf-dot-active: #1d4ed8;
  --pf-shadow: 0 6px 22px rgba(15,23,42,0.14);
}}
body.theme-hc .pf-dock {{
  --pf-bg: #000000; --pf-solid: #000000; --pf-border: #ffff00;
  --pf-fg: #ffff00; --pf-muted: #ffffff; --pf-hover: #222222;
  --pf-accent: #ffff00; --pf-on-accent: #000000; --pf-danger: #ff6b6b; --pf-danger-bg: #000000;
  --pf-focus: #00ffff; --pf-dot: #bbbbbb; --pf-dot-active: #ffff00; --pf-shadow: none;
}}
/* Auto-hide after a few seconds without pointer activity (never while hovered,
   keyboard-focused or with the details popup open; see JS). */
body.pf-dock-idle .pf-dock {{ opacity: 0; transform: translateY(10px); }}
body.pf-dock-idle .pf-dock * {{ pointer-events: none !important; }}
body.pf-anno-open .pf-dock {{ right: 396px; }}
.deck.overview ~ .pf-dock .pf-center {{ visibility: hidden; }}

.pf-group {{
  pointer-events: auto; position: relative;
  display: flex; align-items: center; gap: 4px; padding: 4px;
  background: var(--pf-bg); color: var(--pf-fg);
  border: 1px solid var(--pf-border); border-radius: 999px;
  box-shadow: var(--pf-shadow);
  backdrop-filter: blur(14px) saturate(140%); -webkit-backdrop-filter: blur(14px) saturate(140%);
}}
.pf-left {{ grid-column: 1; justify-self: start; }}
.pf-center {{ grid-column: 2; justify-self: center; padding: 4px 6px; }}
.pf-right {{ grid-column: 3; justify-self: end; }}
.pf-group:empty {{ display: none; }}
.pf-sep {{ width: 1px; height: 24px; background: var(--pf-border); margin: 0 4px; flex: none; }}

.pf-btn {{
  position: relative; flex: none;
  height: 40px; min-width: 40px; padding: 0 12px;
  display: inline-flex; align-items: center; justify-content: center; gap: 8px;
  border: 0; border-radius: 999px; background: transparent; color: var(--pf-fg);
  font: 600 14px/1 inherit; letter-spacing: 0.01em; cursor: pointer;
  transition: background 0.15s ease, color 0.15s ease, box-shadow 0.15s ease;
}}
.pf-btn:hover {{ background: var(--pf-hover); }}
.pf-btn:active {{ transform: translateY(1px); }}
.pf-btn svg {{ width: 20px; height: 20px; flex: none; }}
.pf-icon-btn {{ width: 40px; padding: 0; }}
.pf-btn[hidden], .pf-select[hidden] {{ display: none !important; }}
.pf-btn:focus-visible, .pf-select:focus-visible, .pf-dot:focus-visible {{
  outline: 2px solid var(--pf-focus) !important; outline-offset: 2px;
}}
/* Primary play / pause */
.pf-primary {{ padding: 0 18px 0 14px; background: var(--pf-accent); color: var(--pf-on-accent); }}
.pf-primary:hover {{ background: var(--pf-accent); filter: brightness(1.12); }}
.pf-primary .pf-ico {{ display: inline-flex; }}
.pf-primary .pf-ico-pause {{ display: none; }}
.pf-primary[data-state="playing"] .pf-ico-play {{ display: none; }}
.pf-primary[data-state="playing"] .pf-ico-pause {{ display: inline-flex; }}
.pf-danger {{ color: var(--pf-danger); }}
.pf-danger:hover {{ background: var(--pf-danger-bg); }}
/* Toggle buttons (subtitles) */
.pf-btn[aria-pressed="true"] {{ background: var(--pf-accent); color: var(--pf-on-accent); }}
.pf-btn[aria-expanded="true"] {{ background: var(--pf-hover); }}
.pf-select {{
  height: 32px; max-width: 220px; padding: 0 12px; margin: 0 4px 0 2px;
  border-radius: 999px; border: 1px solid var(--pf-border);
  background: var(--pf-solid); color: var(--pf-fg); font: 500 13px/1 inherit; cursor: pointer;
}}

/* Tooltips: shown on hover AND keyboard focus (title= tooltips are mouse-only) */
.pf-btn[data-tip]::after, .pf-dot[data-tip]::after {{
  content: attr(data-tip);
  position: absolute; bottom: calc(100% + 12px); left: 50%; transform: translate(-50%, 4px);
  padding: 6px 10px; border-radius: 8px; white-space: nowrap; max-width: 360px;
  overflow: hidden; text-overflow: ellipsis;
  background: var(--pf-solid); color: var(--pf-fg); border: 1px solid var(--pf-border);
  box-shadow: var(--pf-shadow); font: 500 13px/1.3 inherit; letter-spacing: 0;
  opacity: 0; pointer-events: none; transition: opacity 0.15s ease, transform 0.15s ease;
}}
.pf-left .pf-btn[data-tip]::after {{ left: 0; transform: translate(0, 4px); }}
.pf-right .pf-btn[data-tip]::after {{ left: auto; right: 0; transform: translate(0, 4px); }}
.pf-btn[data-tip]:hover::after, .pf-btn[data-tip]:focus-visible::after,
.pf-dot[data-tip]:hover::after, .pf-dot[data-tip]:focus-visible::after {{
  opacity: 1; transform: translate(-50%, 0); transition-delay: 0.3s;
}}
.pf-left .pf-btn[data-tip]:hover::after, .pf-left .pf-btn[data-tip]:focus-visible::after,
.pf-right .pf-btn[data-tip]:hover::after, .pf-right .pf-btn[data-tip]:focus-visible::after {{
  transform: translate(0, 0);
}}
.pf-btn[aria-expanded="true"]::after {{ display: none; }}

/* Slide dots + counter */
.pf-dots {{ display: flex; align-items: center; gap: 0; }}
.pf-dot {{
  position: relative; width: 24px; height: 32px; padding: 0; border: 0; background: transparent;
  display: inline-flex; align-items: center; justify-content: center; cursor: pointer; border-radius: 8px;
  transition: width 0.2s ease;
}}
.pf-dot::before {{
  content: ""; width: 8px; height: 8px; border-radius: 999px; background: var(--pf-dot);
  transition: width 0.2s ease, background 0.2s ease;
}}
.pf-dot:hover::before {{ background: var(--pf-fg); }}
.pf-dot[aria-current="step"] {{ width: 36px; }}
.pf-dot[aria-current="step"]::before {{ width: 22px; background: var(--pf-dot-active); }}
.pf-dot.has-note::before {{ box-shadow: 0 0 0 2px #ff9800; }}
.pf-dots.pf-many {{ display: none; }}
.pf-counter {{
  padding: 0 10px 0 8px; color: var(--pf-muted);
  font: 600 13px/1 inherit; font-variant-numeric: tabular-nums; white-space: nowrap;
}}
#anno-toggle.has-notes {{ color: #ff9800; }}

/* Deck details (metadata pills + popup) */
#deck-meta-bar {{ position: relative; display: flex; align-items: center; gap: 6px; }}
#deck-meta-pills {{ display: flex; align-items: center; gap: 6px; padding-left: 4px; }}
.dm-pill {{
  height: 28px; padding: 0 10px; display: inline-flex; align-items: center; gap: 6px;
  border-radius: 999px; border: 1px solid var(--pf-border);
  color: var(--pf-muted); font-size: 12px; font-weight: 600; letter-spacing: 0.02em; white-space: nowrap;
}}
.dm-pill-key {{ color: var(--pf-fg); }}
.dm-pill-key::before {{ content: ""; width: 8px; height: 8px; border-radius: 50%; background: var(--dm-c, var(--pf-muted)); }}
#deck-meta-popup {{
  position: absolute; bottom: calc(100% + 12px); right: 0; min-width: 340px;
  display: flex; flex-direction: column; gap: 7px; padding: 14px 16px;
  background: var(--pf-solid); color: var(--pf-fg);
  border: 1px solid var(--pf-border); border-radius: 12px; box-shadow: var(--pf-shadow);
  font-size: 13px; line-height: 1.4;
}}
#deck-meta-popup[hidden] {{ display: none; }}
#deck-meta-popup > div {{ display: flex; align-items: baseline; }}
.dm-pop-label {{
  flex-shrink: 0; width: 116px;
  color: var(--pf-muted); font-size: 11px; text-transform: uppercase; letter-spacing: 0.5px;
}}
.dm-pop-val {{ color: var(--pf-fg); flex: 1; word-break: break-all; }}

/* Captions sit above the dock and drop lower when the dock hides */
#subtitle-bar {{
  position: fixed; left: 50%; bottom: 92px; transform: translateX(-50%); z-index: 159;
  width: max-content; max-width: min(92vw, 1100px); padding: 10px 22px; border-radius: 12px;
  background: rgba(0,0,0,0.78); color: #ffffff;
  font: 500 clamp(16px, 1.5vw, 24px)/1.45 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
  text-align: center; display: none; pointer-events: none;
  transition: bottom 0.25s ease;
}}
body.pf-dock-idle #subtitle-bar {{ bottom: 28px; }}
/* The dock shows "n / total"; the in-slide number is only shown while the dock is hidden */
.slide-number {{ transition: opacity 0.25s ease; }}
body:not(.pf-dock-idle) .deck:not(.overview) .slide-number {{ opacity: 0; }}
/* Bottom panels keep their text clear of the dock */
body #notes-panel {{ padding-bottom: 96px; }}
body #node-tip {{ padding-bottom: 84px; }}

@media (max-width: 1500px) {{ .dm-pill-extra {{ display: none; }} }}
@media (max-width: 1150px) {{ #deck-meta-pills, .pf-dots {{ display: none; }} }}
@media (max-width: 760px) {{
  .pf-dock {{ left: 8px; right: 8px; bottom: 8px; gap: 6px; }}
  .pf-primary .pf-label, .pf-select {{ display: none; }}
  .pf-primary {{ width: 40px; padding: 0; }}
  #voice-picker[data-local-voices] {{ display:block; width:92px; padding:0 6px; }}
}}
@media (prefers-reduced-motion: reduce) {{
  .pf-dock, .pf-btn, .pf-dot, .pf-dot::before, .pf-btn::after, .pf-dot::after,
  #subtitle-bar, .slide-number {{ transition: none !important; }}
}}

/* ── Animated List Items ───────────────────────────────────── */
.slide.active .animated-list li {{
  animation: fadeInUp 0.4s ease both;
}}
.slide.active .animated-list li:nth-child(1) {{ animation-delay: 0.1s; }}
.slide.active .animated-list li:nth-child(2) {{ animation-delay: 0.2s; }}
.slide.active .animated-list li:nth-child(3) {{ animation-delay: 0.3s; }}
.slide.active .animated-list li:nth-child(4) {{ animation-delay: 0.4s; }}
.slide.active .animated-list li:nth-child(5) {{ animation-delay: 0.5s; }}
.slide.active .animated-list li:nth-child(6) {{ animation-delay: 0.6s; }}
.slide.active .animated-list li:nth-child(7) {{ animation-delay: 0.7s; }}
.slide.active .animated-list li:nth-child(8) {{ animation-delay: 0.8s; }}

@keyframes fadeInUp {{
  from {{ opacity:0; transform:translateY(20px); }}
  to {{ opacity:1; transform:translateY(0); }}
}}

/* ── Progress Bar ──────────────────────────────────────────── */
#progress {{
  position:fixed; top:0; left:0; height:4px; z-index:100;
  background: linear-gradient(90deg, {t["accent"]}, {t["accent2"]});
  transition: width 0.3s ease;
}}

/* ── Notes Panel ───────────────────────────────────────────── */
#notes-panel {{
  position:fixed; bottom:0; left:0; width:100%; max-height:30vh;
  background:rgba(0,0,0,0.92); color:#ddd; padding:20px 40px;
  font-size:18px; line-height:1.6; z-index:90;
  transform: translateY(100%); transition: transform 0.3s ease;
  overflow-y:auto; border-top:3px solid {t["accent"]};
}}
#notes-panel.visible {{ transform: translateY(0); }}
#notes-panel .label {{
  font-size:13px; text-transform:uppercase; letter-spacing:2px;
  color:{t["accent"]}; margin-bottom:8px;
}}

/* ── Node Tooltip Strip ───────────────────────────────────── */
#node-tip {{
  position:fixed; bottom:0; left:0; right:0;
  background:rgba(0,16,36,0.97); color:#cce4ff;
  padding:14px 48px 14px 40px;
  font-size:19px; line-height:1.5;
  z-index:95;
  transform: translateY(100%);
  transition: transform 0.22s ease;
  border-top:2px solid {t["accent"]};
  pointer-events:none;
}}
#node-tip.visible {{ transform: translateY(0); }}
#node-tip.pinned {{ border-top-color:#fbbf24; }}
#node-tip .nt-label {{
  display:inline-block; font-size:12px; text-transform:uppercase;
  letter-spacing:1.5px; color:{t["accent"]}; margin-right:12px; vertical-align:middle;
}}
#node-tip .nt-pin {{
  position:absolute; right:20px; top:50%; transform:translateY(-50%);
  font-size:16px; color:#fbbf24; opacity:0; transition:opacity 0.2s;
}}
#node-tip.pinned .nt-pin {{ opacity:1; }}

/* ── Help Overlay ──────────────────────────────────────────── */
#help-overlay {{
  position:fixed; top:0; left:0; width:100%; height:100%;
  background:rgba(0,0,0,0.85); z-index:200;
  display:none; align-items:center; justify-content:center;
}}
#help-overlay.visible {{ display:flex; }}
#help-overlay .help-content {{
  background:#222; border-radius:16px; padding:40px; color:#eee;
  max-width:600px; font-size:20px; line-height:2;
}}

/* ── Progressive Reveal ───────────────────────────────────── */
.reveal-item {{
  opacity:0; transform:translateY(16px);
  transition: opacity 0.35s ease, transform 0.35s ease;
}}
.reveal-item.revealed {{ opacity:1; transform:translateY(0); }}

/* ── Stat counter ─────────────────────────────────────────── */
.stat-number {{ display:inline-block; }}

/* ── Mermaid fullscreen click hint ───────────────────────── */
.mermaid {{ cursor:zoom-in; }}

/* ── Tooltip hint on bullet items ────────────────────────── */
li[data-tip] {{
  cursor: help;
  border-bottom: 1px dashed rgba(255,255,255,0.3);
  display: inline-block;
}}

/* ── Search overlay ───────────────────────────────────────── */
#search-overlay.visible {{ display:flex !important; }}
.search-result-item {{
  padding:12px 20px; cursor:pointer; border-bottom:1px solid rgba(255,255,255,0.07);
  display:flex; gap:14px; align-items:baseline;
}}
.search-result-item:hover {{ background:rgba(255,255,255,0.07); }}
.search-result-num {{ font-size:13px; color:{t["accent"]}; min-width:24px; font-weight:700; }}
.search-result-title {{ font-size:17px; color:#f1f5f9; font-weight:600; }}
.search-result-sub {{ font-size:13px; color:#888; margin-left:8px; }}

/* ── Print / PDF mode ─────────────────────────────────────── */
@page {{ size: landscape; margin: 0; }}
@media print {{
  /* Tell Chrome to render all colors and backgrounds exactly as on screen */
  * {{ print-color-adjust: exact !important; -webkit-print-color-adjust: exact !important; }}
  /* Hide navigation UI */
  #progress, #notes-panel, #node-tip, #help-overlay, #search-overlay,
  #diag-overlay, .nav-arrow, .dot-nav, .footer-brand, .help-hint, .anno-hint,
  #anno-panel, #anno-file-input, #deck-meta-bar, .accent-bar, .slide-number,
  .pf-dock, #subtitle-bar {{ display:none !important; }}
  /* Deck: normal block flow so slides stack vertically */
  html, body {{ overflow:visible !important; background:{t["bg_color"]} !important; margin:0; padding:0; }}
  .deck {{ position:static !important; width:100vw !important; height:auto !important;
    overflow:visible !important; display:block !important; }}
  /* Each slide fills exactly one landscape page */
  .slide {{
    position:static !important;
    display:flex !important; flex-direction:column !important;
    width:100vw !important; height:100vh !important;
    opacity:1 !important; transform:none !important;
    page-break-after:always; break-after:page;
    page-break-inside:avoid; break-inside:avoid;
    overflow:hidden !important; box-shadow:none !important; margin:0;
  }}
  /* flex-grow children still work */
  .slide .grow {{ flex:1 !important; min-height:0 !important; }}
  .slide .slide-content {{ flex:1 !important; min-height:0 !important;
    display:flex !important; flex-direction:column !important; }}
  .hover-lift {{ transform:none !important; }}
  .reveal-item {{ opacity:1 !important; transform:none !important; }}
}}
/* ── ?print URL preview mode ────────────────────────────────── */
body.print-mode {{ overflow-y:auto !important; }}
body.print-mode .deck {{ position:static !important; display:block !important;
  width:100% !important; height:auto !important; overflow:visible !important; }}
body.print-mode .slide {{
  position:static !important; display:flex !important; flex-direction:column !important;
  width:100% !important; height:100vh !important;
  opacity:1 !important; transform:none !important;
  overflow:hidden !important; box-shadow:none !important; margin:0;
  border-bottom:3px solid {t["accent"]};
}}
body.print-mode .slide .grow {{ flex:1 !important; min-height:0 !important; }}
body.print-mode .slide .slide-content {{ flex:1 !important; min-height:0 !important;
  display:flex !important; flex-direction:column !important; }}
body.print-mode .reveal-item {{ opacity:1 !important; transform:none !important; }}
body.print-mode #progress, body.print-mode .nav-arrow, body.print-mode .dot-nav,
body.print-mode #notes-panel, body.print-mode #node-tip, body.print-mode #help-overlay,
body.print-mode #search-overlay, body.print-mode #diag-overlay, body.print-mode #deck-meta-bar,
body.print-mode .help-hint, body.print-mode .anno-hint, body.print-mode .accent-bar,
body.print-mode .slide-number, body.print-mode .pf-dock, body.print-mode #subtitle-bar {{ display:none !important; }}
#help-overlay kbd {{
  background:#444; padding:3px 10px; border-radius:4px;
  font-family:monospace; font-size:16px;
}}

/* ── Overview Grid ─────────────────────────────────────────── */
.deck.overview {{
  display:grid; grid-template-columns:repeat(4, 1fr); gap:16px;
  padding:20px; width:100vw; height:100vh; overflow:auto;
  box-sizing:border-box; align-content:start;
}}
.deck.overview .slide {{
  position:relative; opacity:1; transform:none !important;
  pointer-events:auto; cursor:pointer;
  border:3px solid transparent; border-radius:8px;
  transition: border-color 0.2s;
  overflow:hidden;
  /* width / height / zoom set by JS in toggleOverview */
}}
.deck.overview .slide:hover {{ border-color:{t["accent"]}; }}
.deck.overview .slide.active {{ border-color:{t["accent"]}; box-shadow:0 0 0 3px {t["accent"]}40; }}

/* ── Nav Arrows ────────────────────────────────────────────── */
.nav-arrow {{
  position: fixed; top: 50%; z-index: 50;
  transform: translateY(-50%);
  width: 52px; height: 52px;
  border-radius: 50%; border: 2px solid rgba(0,0,0,0.08);
  background: rgba(255,255,255,0.92); backdrop-filter: blur(10px);
  -webkit-backdrop-filter: blur(10px);
  cursor: pointer; display: flex; align-items: center; justify-content: center;
  opacity: 0; transition: opacity 0.3s, transform 0.25s, background 0.2s;
  font-size: 20px; color: #555;
  box-shadow: 0 2px 12px rgba(0,0,0,0.08);
}}
.nav-arrow:hover {{
  background: {t["accent"]}; opacity: 1 !important; color: white;
  transform: translateY(-50%) scale(1.12);
  box-shadow: 0 4px 20px {t["accent"]}40;
}}
.nav-arrow.left {{ left: 20px; }}
.nav-arrow.right {{ right: 20px; }}
body:hover .nav-arrow {{ opacity: 0.45; }}
.nav-arrow.hidden {{ opacity: 0 !important; pointer-events: none; }}

/* ── WCAG Accessibility — Focus indicators ─────────────────── */
/* Visible focus ring for keyboard navigation; does not alter visual layout */
button:focus-visible, [role="button"]:focus-visible, select:focus-visible {{
  outline: 2px solid {t["accent"]};
  outline-offset: 2px;
}}
.nav-arrow:focus-visible {{
  opacity: 1 !important;
  outline: 2px solid {t["accent"]};
  outline-offset: 2px;
}}
/* Screen-reader only helper class */
.sr-only {{
  position: absolute; width: 1px; height: 1px;
  padding: 0; margin: -1px; overflow: hidden;
  clip: rect(0,0,0,0); white-space: nowrap; border: 0;
}}

/* Hide nav in overview */
.deck.overview ~ .nav-arrow {{ display: none; }}

/* ── Tippy overrides ───────────────────────────────────────── */
.tippy-box {{ font-size: 16px !important; line-height: 1.5; }}

/* ── Annotation Panel ──────────────────────────────────────── */
#anno-panel {{
  position: fixed; top: 0; right: 0; width: 380px; height: 100vh;
  background: rgba(20,20,30,0.96); backdrop-filter: blur(12px);
  -webkit-backdrop-filter: blur(12px);
  z-index: 80; transform: translateX(100%); transition: transform 0.35s ease;
  display: flex; flex-direction: column;
  border-left: 3px solid {t["accent"]};
}}
#anno-panel.visible {{ transform: translateX(0); }}
#anno-panel .anno-header {{
  padding: 18px 22px 14px; display: flex; align-items: center;
  justify-content: space-between; border-bottom: 1px solid rgba(255,255,255,0.08);
}}
#anno-panel .anno-header h3 {{
  color: {t["accent"]}; font-size: 15px; font-weight: 600;
  text-transform: uppercase; letter-spacing: 1.5px; margin: 0;
}}
#anno-panel .anno-actions {{ display: flex; gap: 8px; }}
#anno-panel .anno-actions button {{
  background: rgba(255,255,255,0.08); border: none; color: #aaa;
  padding: 5px 12px; border-radius: 6px; font-size: 13px; cursor: pointer;
  transition: all 0.2s;
}}
#anno-panel .anno-actions button:hover {{ background: {t["accent"]}; color: #fff; }}
#anno-panel .anno-slide-label {{
  padding: 10px 22px; font-size: 13px; color: #666;
  border-bottom: 1px solid rgba(255,255,255,0.05);
}}
#anno-textarea {{
  flex: 1; margin: 0; padding: 18px 22px; border: none; resize: none;
  background: transparent; color: #ddd; font-size: 16px; line-height: 1.6;
  font-family: 'Segoe UI', sans-serif; outline: none;
}}
#anno-textarea::placeholder {{ color: #555; }}
#anno-panel .anno-status {{
  padding: 10px 22px; font-size: 12px; color: #555;
  border-top: 1px solid rgba(255,255,255,0.05);
  display: flex; justify-content: space-between;
}}
#anno-panel .anno-status .saved {{ color: #4caf50; }}



/* ── Print ─────────────────────────────────────────────────── */
@media print {{
  .slide {{ position:relative !important; opacity:1 !important; transform:none !important;
            page-break-after:always; pointer-events:auto !important; }}
  #progress, #notes-panel, .slide-number, .nav-arrow, .dot-nav, .help-hint, .anno-hint, #anno-panel {{ display:none; }}
}}

{t.get("css_overrides", "")}
{SWITCHABLE_THEME_CSS}
</style>
<!-- Tippy.js (tooltips) -->
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/tippy.js@6/dist/tippy.css">
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/tippy.js@6/animations/scale.css">
<script src="https://cdn.jsdelivr.net/npm/tippy.js@6/dist/tippy-bundle.umd.min.js"></script>
</head>
<body class="{_body_class}">
<!-- Screen-reader live region for slide announcements -->
<div id="sr-announce" class="sr-only" aria-live="polite" aria-atomic="true"></div>

<div id="progress" role="progressbar" aria-label="Slide progress" aria-valuemin="0" aria-valuemax="100" aria-valuenow="0"></div>

<main class="deck" id="deck" role="region" aria-label="Slide presentation" aria-roledescription="presentation">
  {all_slides}
</main>

<!-- Nav Arrows -->
<button class="nav-arrow left" id="nav-left" aria-label="Previous slide" role="button" tabindex="0">&#9664;</button>
<button class="nav-arrow right" id="nav-right" aria-label="Next slide" role="button" tabindex="0">&#9654;</button>
<!-- Control dock: narration | slide navigation | tools + deck details -->
<div class="pf-dock" id="pf-dock" role="region" aria-label="Presentation controls">
{_narration_ui}
  <nav class="pf-group pf-center" id="dot-nav-wrap" aria-label="Slides">
    <div class="pf-dots" id="dot-nav"></div>
    <span class="pf-counter" id="pf-counter" aria-hidden="true">1<span class="pf-counter-total"> / 1</span></span>
  </nav>
  <div class="pf-group pf-right" role="group" aria-label="Tools">
    <button type="button" id="theme-btn" class="pf-btn pf-icon-btn" aria-label="Switch theme" {reference_theme_hidden}
      data-tip="Switch theme" onclick="cycleTheme()">{_PF_ICONS["palette"]}</button>
    <button type="button" id="anno-toggle" class="pf-btn pf-icon-btn" aria-label="My notes"
      aria-controls="anno-panel" aria-expanded="false" data-tip="My notes (A)">{_PF_ICONS["pencil"]}</button>
    <button type="button" id="help-hint" class="pf-btn pf-icon-btn" aria-label="Keyboard shortcuts"
      data-tip="Keyboard shortcuts (?)">{_PF_ICONS["keyboard"]}</button>
    {_meta_sep_html}
    {_meta_bar_html}
  </div>
</div>
<div id="theme-label" class="sr-only" aria-live="polite"></div>
{_subtitle_ui}
<!-- Annotation Panel -->
<div id="anno-panel">
  <div class="anno-header">
    <h3>&#9998; My Notes</h3>
    <div class="anno-actions">
      <button id="anno-export" data-tippy-content="Download all notes as JSON">Export</button>
      <button id="anno-import" data-tippy-content="Import notes from JSON file">Import</button>
      <button id="anno-clear" data-tippy-content="Clear note for this slide">Clear</button>
      <button id="anno-clear-all" data-tippy-content="Clear all notes on every slide" style="background:rgba(239,68,68,0.15);border-color:rgba(239,68,68,0.4);color:#f87171;">Clear All</button>
      <button id="anno-close" title="Close (Esc)" style="background:none;border:none;color:#888;font-size:18px;line-height:1;cursor:pointer;padding:2px 6px;margin-left:4px;border-radius:4px;" onmouseover="this.style.color='#fff'" onmouseout="this.style.color='#888'">&#10005;</button>
    </div>
  </div>
  <div class="anno-slide-label" id="anno-label">Slide 1</div>
  <textarea id="anno-textarea" placeholder="Type your notes for this slide..."></textarea>
  <div class="anno-status">
    <span id="anno-saved"></span>
    <span id="anno-count">0 slides annotated</span>
  </div>
</div>
<input type="file" id="anno-file-input" accept=".json" style="display:none;">

<div id="notes-panel">
  <div style="display:flex;justify-content:space-between;align-items:center;">
    <div class="label">Speaker Notes</div>
    <div style="display:flex;align-items:center;gap:12px;">
      <div id="timer-display" style="font-size:22px;font-weight:700;color:{t['accent']};font-variant-numeric:tabular-nums;display:none;">00:00</div>
      <button id="timer-btn" title="Start/pause timer (T)" style="background:none;border:1px solid {t['accent']};border-radius:6px;color:{t['accent']};padding:3px 10px;cursor:pointer;font-size:13px;display:none;">&#9654; Start</button>
      <button id="timer-close" title="Close timer" style="background:none;border:none;color:rgba(255,255,255,0.4);font-size:16px;cursor:pointer;line-height:1;padding:2px 4px;display:none;" onmouseover="this.style.color='#fff'" onmouseout="this.style.color='rgba(255,255,255,0.4)'">&#10005;</button>
      <button id="notes-close" title="Close speaker notes (N)" style="background:none;border:none;color:rgba(255,255,255,0.4);font-size:20px;cursor:pointer;line-height:1;padding:2px 6px;margin-left:4px;" onmouseover="this.style.color='#fff'" onmouseout="this.style.color='rgba(255,255,255,0.4)'">&#10005;</button>
    </div>
  </div>
  <div id="notes-text"></div>
</div>

<div id="node-tip">
  <span class="nt-label">Node</span>
  <span id="node-tip-text"></span>
  <span class="nt-pin">&#128204; pinned</span>
</div>

<!-- Diagram fullscreen overlay -->
<div id="diag-overlay" style="display:none;position:fixed;inset:0;z-index:200;background:rgba(0,0,0,0.92);
  align-items:center;justify-content:center;cursor:zoom-out;">
  <div id="diag-overlay-inner" style="max-width:95vw;max-height:90vh;overflow:auto;"></div>
  <button id="diag-close" style="position:fixed;top:16px;right:24px;background:none;border:none;
    color:#fff;font-size:32px;cursor:pointer;opacity:0.7;">&#10005;</button>
</div>

<!-- Slide search overlay -->
<div id="search-overlay" style="display:none;position:fixed;inset:0;z-index:190;background:rgba(0,0,0,0.85);
  align-items:flex-start;justify-content:center;padding-top:15vh;">
  <div style="width:min(600px,90vw);">
    <input id="search-input" type="text" placeholder="Search slides…"
      style="width:100%;box-sizing:border-box;padding:14px 18px;font-size:22px;border-radius:10px;
        border:2px solid {t['accent']};background:#0f172a;color:#f1f5f9;outline:none;">
    <div id="search-results" style="margin-top:10px;background:#1e293b;border-radius:10px;overflow:hidden;max-height:50vh;overflow-y:auto;"></div>
  </div>
</div>

<div id="help-overlay">
  <div class="help-content">
    <h2 style="color:{t["accent"]}; margin-bottom:16px;">Keyboard Shortcuts</h2>
    <div><kbd>→</kbd> <kbd>Space</kbd> <kbd>↓</kbd> &nbsp; Next slide</div>
    <div><kbd>←</kbd> <kbd>↑</kbd> &nbsp; Previous slide</div>
    <div><kbd>Home</kbd> &nbsp; First slide</div>
    <div><kbd>End</kbd> &nbsp; Last slide</div>
    <div><kbd>F</kbd> &nbsp; Toggle fullscreen</div>
    <div><kbd>O</kbd> &nbsp; Overview / grid mode</div>
    <div><kbd>N</kbd> &nbsp; Toggle speaker notes</div>
    <div><kbd>A</kbd> &nbsp; Toggle annotations panel</div>
    <div><kbd>/</kbd> &nbsp; Search slides</div>
    <div><kbd>T</kbd> &nbsp; Toggle presenter timer</div>
    <div><kbd>?</kbd> &nbsp; This help</div>
    <div><kbd>Esc</kbd> &nbsp; Close overlay</div>
    <div style="margin-top:14px;border-top:1px solid rgba(255,255,255,0.1);padding-top:14px;">🎨 <strong>Theme button</strong> &nbsp; (bottom-left) — cycle Dark → Light → High Contrast</div>
    <div>🖱 <strong>Scroll</strong> &nbsp; Next / previous slide</div>
    <div>👆 <strong>Swipe</strong> &nbsp; Next / previous slide (touch)</div>
    <div>🖱 <strong>Click right half</strong> &nbsp; Next — <strong>left half</strong> &nbsp; Previous</div>
    <p style="margin-top:20px; font-size:14px; color:#888;">Click anywhere to close</p>
  </div>
</div>

<!-- Apache ECharts CDN -->
<script src="https://cdn.jsdelivr.net/npm/echarts@5/dist/echarts.min.js"></script>
<script>
// ── ECharts deferred initialiser ─────────────────────────────────────────────
// Charts register options to window._echartQueue during HTML parse.
// _initEchartsInSlide() is called from goTo() after each slide change,
// and once on DOMContentLoaded so the first slide renders immediately.
window._echartInstances = window._echartInstances || {{}};
window._initEchartsInSlide = function(slideEl) {{
  if (typeof echarts === 'undefined') return;
  var queue = window._echartQueue || {{}};
  var th    = window._echartTheme || {{}};
  var accent  = th.accent  || '#3a8bff';
  var accent2 = th.accent2 || '#00b4d8';
  // Detect active theme from body class so text colours update on theme switch
  var _isLight = document.body.classList.contains('theme-light');
  var _isHC    = document.body.classList.contains('theme-hc');
  var textCol = _isLight ? '#0f172a' : (_isHC ? '#ffffff' : (th.textCol || '#ffffff'));
  var muted   = _isLight ? '#64748b' : (_isHC ? '#cccccc' : (th.muted   || '#888888'));
  var palette = [accent, accent2, '#f59e0b','#22c55e','#ef4444','#a78bfa','#fb923c','#38bdf8'];
  slideEl.querySelectorAll('.echart-pending').forEach(function(el) {{
    var id = el.id;
    if (!id || !queue[id]) return;
    if (window._echartInstances[id]) {{
      // On theme switch the instance exists but colors need refresh — dispose and redraw
      window._echartInstances[id].dispose();
      delete window._echartInstances[id];
    }}
    var opt = JSON.parse(JSON.stringify(queue[id])); // deep clone
    // Apply theme defaults
    if (!opt.backgroundColor) opt.backgroundColor = 'transparent';
    if (!opt.textStyle) opt.textStyle = {{}};
    if (!opt.textStyle.color) opt.textStyle.color = textCol;
    if (!opt.color) opt.color = palette;
    if (opt.legend && !opt.legend.textStyle) opt.legend.textStyle = {{color: textCol}};
    if (opt.tooltip) {{
      if (!opt.tooltip.backgroundColor) opt.tooltip.backgroundColor = 'rgba(0,0,0,0.82)';
      if (!opt.tooltip.borderColor) opt.tooltip.borderColor = accent;
      if (!opt.tooltip.textStyle) opt.tooltip.textStyle = {{color:'#fff'}};
    }}
    ['xAxis','yAxis'].forEach(function(ax) {{
      if (!opt[ax]) return;
      var axes = Array.isArray(opt[ax]) ? opt[ax] : [opt[ax]];
      axes.forEach(function(a) {{
        if (!a.axisLabel) a.axisLabel = {{}};
        if (!a.axisLabel.color) a.axisLabel.color = muted;
        if (!a.nameTextStyle) a.nameTextStyle = {{}};
        if (!a.nameTextStyle.color) a.nameTextStyle.color = muted;
        if (!a.axisLine) a.axisLine = {{}};
        if (!a.axisLine.lineStyle) a.axisLine.lineStyle = {{}};
        if (!a.axisLine.lineStyle.color) a.axisLine.lineStyle.color = muted;
        if (!a.splitLine) a.splitLine = {{}};
        if (!a.splitLine.lineStyle) a.splitLine.lineStyle = {{}};
        if (!a.splitLine.lineStyle.color) a.splitLine.lineStyle.color = 'rgba(128,128,128,0.18)';
      }});
    }});
    // Graph node label colour
    if (opt.series) {{
      opt.series.forEach(function(ser) {{
        if (ser.type === 'graph') {{
          if (!ser.label) ser.label = {{}};
          if (!ser.label.color) ser.label.color = textCol;
        }}
        if (ser.type === 'radar' || ser.type === 'gauge') {{
          if (!ser.itemStyle) ser.itemStyle = {{}};
        }}
      }});
    }}
    // Radar axis name colour
    if (opt.radar) {{
      if (!opt.radar.axisName) opt.radar.axisName = {{}};
      if (!opt.radar.axisName.color) opt.radar.axisName.color = textCol;
      if (!opt.radar.axisLine) opt.radar.axisLine = {{}};
      if (!opt.radar.axisLine.lineStyle) opt.radar.axisLine.lineStyle = {{}};
      if (!opt.radar.axisLine.lineStyle.color) opt.radar.axisLine.lineStyle.color = muted;
      if (!opt.radar.splitLine) opt.radar.splitLine = {{}};
      if (!opt.radar.splitLine.lineStyle) opt.radar.splitLine.lineStyle = {{}};
      if (!opt.radar.splitLine.lineStyle.color) opt.radar.splitLine.lineStyle.color = 'rgba(128,128,128,0.25)';
    }}
    var chart = echarts.init(el, null, {{renderer: 'canvas'}});
    chart.setOption(opt);
    window._echartInstances[id] = chart;
    new ResizeObserver(function() {{ chart.resize(); }}).observe(el);
  }});
}};
</script>

<!-- Mermaid CDN (may be blocked in Cursor about:srcdoc preview) -->
<script src="https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.min.js"></script>
<script>
if (typeof mermaid !== 'undefined') {{
mermaid.initialize({{
  startOnLoad: true,
  theme: 'base',
  themeVariables: {{
    primaryColor: '{t["accent"]}',
    primaryTextColor: '#fff',
    primaryBorderColor: '{t["accent"]}',
    lineColor: '{t.get("mermaid_line_color", "#666")}',
    secondaryColor: '{t["accent2"]}',
    tertiaryColor: '{t.get("mermaid_node_bg", "#f0f6ff")}',
    signalColor: '{t.get("mermaid_line_color", "#666")}',
    signalTextColor: '{t.get("mermaid_text", "#222")}',
    actorTextColor: '#fff',
    actorBkg: '{t["accent"]}',
    actorBorder: '{t["accent"]}',
    actorLineColor: '#666',
    noteBkgColor: '#fff8dc',
    noteTextColor: '#333',
    noteBorderColor: '#e0d68a',
    activationBkgColor: '#e8effb',
    activationBorderColor: '{t["accent"]}'
  }},
  flowchart: {{ curve: 'basis', padding: 20, useMaxWidth: true }},
  sequence: {{ actorMargin: 80, messageMargin: 50, useMaxWidth: true, mirrorActors: true, showSequenceNumbers: false }},
  fontSize: 16
}});
}}
</script>

<script>
(function() {{
  const notes = {notes_js};
  const narrations = {narration_js};
  const narrationAudioSrcs = {audio_sources_js};
  const narrationMode = {narration_mode_js};
  const narrationVoices = {audio_voices_js};
  let activeNarrationVoice = {default_audio_voice_js};
  const narrationPauseMs = {narration_pause} * 1000;
  const _useEmbeddedAudio = (narrationMode === 'audio' && narrationAudioSrcs.some(s => s.length > 0));
  const deck = document.getElementById('deck');
  const slides = Array.from(deck.querySelectorAll('.slide'));
  const total = slides.length;
  let current = 0;
  let overviewMode = false;
  let notesVisible = false;

  // ── Annotations state (declared early, used in goTo) ──
  const TITLE = document.title;
  const STORAGE_KEY = {storage_key_js};
  let annoVisible = false;
  let annoData = {{}};
  try {{
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw) annoData = JSON.parse(raw);
  }} catch(e) {{}}\n
  function loadAnnoForSlide() {{
    const txt = annoData[String(current)] || '';
    document.getElementById('anno-textarea').value = txt;
    document.getElementById('anno-label').textContent = 'Slide ' + (current + 1);
  }}

  function goTo(n, _fromNarration) {{
    if (overviewMode) return;
    // If user manually navigates, stop narration
    if (!_fromNarration && typeof stopNarration === 'function' && typeof _narrating !== 'undefined' && _narrating) stopNarration();
    const prev = current;
    current = Math.max(0, Math.min(n, total - 1));
    slides.forEach((sl, i) => {{
      sl.classList.remove('active', 'prev');
      if (i === current) sl.classList.add('active');
      else if (i === prev) sl.classList.add('prev');
    }});
    // Re-init Mermaid for newly visible slide (skip if CDN blocked, e.g. about:srcdoc)
    const curSlide = slides[current];
    const unrendered = curSlide.querySelectorAll('.mermaid:not([data-processed])');
    if (unrendered.length && typeof mermaid !== 'undefined') {{
      try {{ mermaid.run({{ nodes: unrendered }}); }} catch(e) {{}}
    }}
    // Wire tooltips — retry a few times to cover async Mermaid rendering
    setTimeout(() => wireNodeTooltips(curSlide), 300);
    setTimeout(() => wireNodeTooltips(curSlide), 800);
    setTimeout(() => wireNodeTooltips(curSlide), 1800);
    wireFlowTooltips(curSlide);
    // Progressive reveal — reset items, then reveal first
    curSlide.querySelectorAll('.reveal-item').forEach(el => el.classList.remove('revealed'));
    revealNext(curSlide);
    // Animated stat counters
    animateStats(curSlide);
    // Update progress
    const _pctDone = Math.round((current + 1) / total * 100);
    const _progEl = document.getElementById('progress');
    _progEl.style.width = _pctDone + '%';
    _progEl.setAttribute('aria-valuenow', _pctDone);
    // Update notes
    document.getElementById('notes-text').textContent = notes[current] || '';
    // Announce slide change for screen readers
    const _announcer = document.getElementById('sr-announce');
    if (_announcer) _announcer.textContent = 'Slide ' + (current + 1) + ' of ' + total + ': ' + (curSlide.querySelector('h1,h2')?.textContent || '');
    // Update URL hash
    try {{ history.replaceState(null, '', '#' + (current + 1)); }} catch(e) {{}}
    // Update dot navigation + counter
    const _dotHadFocus = document.activeElement && document.activeElement.classList.contains('pf-dot');
    document.querySelectorAll('#dot-nav .pf-dot').forEach((d, i) => {{
      const on = i === current;
      if (on) d.setAttribute('aria-current', 'step'); else d.removeAttribute('aria-current');
      d.tabIndex = on ? 0 : -1;
      if (on && _dotHadFocus) d.focus();
    }});
    const _counterEl = document.getElementById('pf-counter');
    if (_counterEl) _counterEl.firstChild.nodeValue = String(current + 1);
    // Update nav arrow visibility
    document.getElementById('nav-left').classList.toggle('hidden', current === 0);
    document.getElementById('nav-right').classList.toggle('hidden', current === total - 1);
    // Update annotation panel if visible
    if (annoVisible) loadAnnoForSlide();
    // Init any ECharts on the newly active slide
    if (typeof window._initEchartsInSlide === 'function') {{
      window._initEchartsInSlide(curSlide);
    }}
  }}

  // Expose goTo globally so Playwright / external tools can navigate slides
  window.goTo = goTo;

  // ── Node Tooltip System ───────────────────────────────────────────────────
  let _nodeTipPinned = false;

  function showNodeTip(text, pinned) {{
    const el = document.getElementById('node-tip');
    const txt = document.getElementById('node-tip-text');
    txt.textContent = text;
    el.classList.add('visible');
    if (pinned !== undefined) {{
      _nodeTipPinned = pinned;
      el.classList.toggle('pinned', pinned);
    }}
  }}

  function hideNodeTip() {{
    if (_nodeTipPinned) return;
    const el = document.getElementById('node-tip');
    el.classList.remove('visible', 'pinned');
  }}

  // Single-shot: tries to wire once. If SVG/nodes not ready yet, caller must retry.
  function wireNodeTooltips(slideEl) {{
    slideEl.querySelectorAll('.mermaid[data-tooltips]').forEach(mDiv => {{
      if (mDiv._tooltipsWired) return;
      let tooltips;
      try {{ tooltips = JSON.parse(mDiv.dataset.tooltips); }} catch(e) {{ return; }}
      if (!tooltips || !Object.keys(tooltips).length) return;

      const svg = mDiv.querySelector('svg');
      if (!svg) {{ console.log('[tip] no SVG yet'); return; }}
      console.log('[tip] SVG found, inspecting nodes...');

      // Mermaid v11: g[data-id] picks up EDGES (L_* format); nodes use g[id^="flowchart-"]
      // Mermaid v9/v10: nodes use g.node
      // Priority: non-L_ data-id nodes → flowchart- id nodes → g.node class
      let nodeEls = Array.from(svg.querySelectorAll('g[data-id]'))
        .filter(g => !g.getAttribute('data-id').startsWith('L_'));
      if (!nodeEls.length) nodeEls = Array.from(svg.querySelectorAll('g[id^="flowchart-"]'));
      if (!nodeEls.length) nodeEls = Array.from(svg.querySelectorAll('g.node'));
      if (!nodeEls.length) {{
        console.log('[tip] no node elements; g[data-id] count=',
          svg.querySelectorAll('g[data-id]').length,
          'g[id^=flowchart] count=', svg.querySelectorAll('g[id^="flowchart-"]').length);
        return;
      }}
      console.log('[tip] found', nodeEls.length, 'nodes, wiring...');
      let wiredCount = 0;
      nodeEls.forEach(nodeEl => {{
        // Use full textContent — works for plain text, foreignObject, and tspan
        const nodeText = nodeEl.textContent.replace(/\\s+/g, ' ').trim();
        const dataId   = (nodeEl.getAttribute('data-id') || nodeEl.id || '').trim();

        // Mermaid concatenates tspan text without spaces → normalize both sides
        const nodeNorm = nodeText.replace(/\\s+/g, '').toLowerCase();
        let tip = null;
        for (const [k, v] of Object.entries(tooltips)) {{
          const kn     = k.replace(/\\s+/g, ' ').trim();
          const knNorm = kn.replace(/\\s+/g, '').toLowerCase();
          if (!kn || !nodeText) continue;
          if (nodeNorm === knNorm || nodeNorm.includes(knNorm) || knNorm.includes(nodeNorm) || dataId === kn) {{
            tip = v; break;
          }}
        }}
        if (!tip) {{ console.log('[tip] no match for', JSON.stringify(nodeText), 'id=', dataId); return; }}
        console.log('[tip] matched', JSON.stringify(nodeText), '->', JSON.stringify(tip.slice(0,40)));

        wiredCount++;
        nodeEl.style.pointerEvents = 'all';
        nodeEl.style.cursor = 'pointer';
        let localPinned = false;
        nodeEl.addEventListener('mouseenter', () => {{ if (!localPinned) showNodeTip(tip, false); }});
        nodeEl.addEventListener('mouseleave', () => {{ if (!localPinned) hideNodeTip(); }});
        nodeEl.addEventListener('click', e => {{
          e.stopPropagation();
          localPinned = !localPinned;
          _nodeTipPinned = localPinned;
          if (localPinned) showNodeTip(tip, true);
          else {{ _nodeTipPinned = false; hideNodeTip(); }}
        }});
      }});
      if (wiredCount > 0) mDiv._tooltipsWired = true;
    }});
  }}

  // Retry for slide 0 (if it has a diagram rendered at load time)
  setTimeout(() => wireNodeTooltips(slides[0]), 600);
  setTimeout(() => wireNodeTooltips(slides[0]), 1500);

  // ── Icon Flow Tooltip System ─────────────────────────────────────────────
  // Wires ALL [data-tip] elements — icon-flow-cell, key_points cards, bullet li, etc.
  function wireFlowTooltips(slideEl) {{
    slideEl.querySelectorAll('[data-tip]').forEach(cell => {{
      if (cell._tipWired) return;
      cell._tipWired = true;
      const tip = cell.dataset.tip;
      let localPinned = false;
      cell.addEventListener('mouseenter', () => {{ if (!localPinned) showNodeTip(tip, false); }});
      cell.addEventListener('mouseleave', () => {{ if (!localPinned) hideNodeTip(); }});
      cell.addEventListener('click', e => {{
        e.stopPropagation();
        localPinned = !localPinned;
        _nodeTipPinned = localPinned;
        if (localPinned) showNodeTip(tip, true);
        else {{ _nodeTipPinned = false; hideNodeTip(); }}
      }});
    }});
  }}
  // Wire slide 0 immediately (icon_flow is static)
  wireFlowTooltips(slides[0]);

  // ── Progressive Reveal ────────────────────────────────────────────────────
  // Tracks which reveal index has been shown per slide
  const _revealIdx = {{}};
  function revealNext(slideEl) {{
    const idx = slides.indexOf(slideEl);
    const items = Array.from(slideEl.querySelectorAll('.reveal-item'));
    if (!items.length) return false;
    const next = (_revealIdx[idx] ?? -1) + 1;
    if (next < items.length) {{
      items[next].classList.add('revealed');
      _revealIdx[idx] = next;
      return true;  // consumed the keypress
    }}
    return false;
  }}
  function hasUnrevealedItems() {{
    const items = Array.from(slides[current].querySelectorAll('.reveal-item'));
    if (!items.length) return false;
    const revealed = slides[current].querySelectorAll('.reveal-item.revealed').length;
    return revealed < items.length;
  }}

  // ── Animated Stat Counters ────────────────────────────────────────────────
  function animateStats(slideEl) {{
    slideEl.querySelectorAll('.stat-number[data-target]').forEach(el => {{
      if (el._animated) return;
      const raw    = el.dataset.target;
      // Extract optional prefix, numeric part, and suffix (e.g. "<5%", "3×", "90%", "1.2M")
      const match  = raw.match(/^([<>~≈]\\s*)?([0-9]*\\.?[0-9]+)(.*)$/);
      if (!match) return;
      const prefix = match[1] || '';
      const target = parseFloat(match[2]);
      const suffix = match[3] || '';
      const isFloat = match[2].includes('.');
      const decimals = isFloat ? (match[2].split('.')[1] || '').length : 0;
      el._animated = true;
      const duration = 1200;
      const start = performance.now();
      function tick(now) {{
        const t = Math.min((now - start) / duration, 1);
        const eased = 1 - Math.pow(1 - t, 3);
        const val = target * eased;
        el.textContent = prefix + (isFloat ? val.toFixed(decimals) : Math.round(val)) + suffix;
        if (t < 1) requestAnimationFrame(tick);
      }}
      requestAnimationFrame(tick);
    }});
  }}

  // ── Diagram Fullscreen ────────────────────────────────────────────────────
  const diagOverlay = document.getElementById('diag-overlay');
  const diagInner   = document.getElementById('diag-overlay-inner');
  document.getElementById('diag-close').addEventListener('click', () => {{
    diagOverlay.style.display = 'none'; diagInner.innerHTML = '';
  }});
  diagOverlay.addEventListener('click', e => {{
    if (e.target === diagOverlay) {{ diagOverlay.style.display = 'none'; diagInner.innerHTML = ''; }}
  }});
  deck.addEventListener('click', e => {{
    if (overviewMode) return;
    const mDiv = e.target.closest('.mermaid');
    if (!mDiv) return;
    e.stopPropagation();
    const clone = mDiv.cloneNode(true);
    clone.style.cssText = 'max-width:90vw;max-height:85vh;cursor:default;';
    diagInner.innerHTML = '';
    diagInner.appendChild(clone);
    diagOverlay.style.display = 'flex';
  }});

  // ── Slide Search ──────────────────────────────────────────────────────────
  const searchOverlay = document.getElementById('search-overlay');
  const searchInput   = document.getElementById('search-input');
  const searchResults = document.getElementById('search-results');
  const slideTitles   = slides.map(sl => {{
    const h2 = sl.querySelector('h2,h1');
    return h2 ? h2.textContent.trim() : '';
  }});
  function openSearch() {{
    searchOverlay.classList.add('visible');
    searchInput.value = '';
    renderSearchResults('');
    searchInput.focus();
  }}
  function closeSearch() {{ searchOverlay.classList.remove('visible'); }}
  function renderSearchResults(q) {{
    const lower = q.toLowerCase();
    searchResults.innerHTML = '';
    slides.forEach((sl, i) => {{
      const title = slideTitles[i];
      if (!q || title.toLowerCase().includes(lower)) {{
        const row = document.createElement('div');
        row.className = 'search-result-item';
        row.innerHTML = '<span class="search-result-num">' + (i+1) + '</span>'
          + '<span class="search-result-title">' + title + '</span>';
        row.addEventListener('click', () => {{ goTo(i); closeSearch(); }});
        searchResults.appendChild(row);
      }}
    }});
  }}
  searchInput.addEventListener('input', () => renderSearchResults(searchInput.value));
  searchInput.addEventListener('keydown', e => {{
    if (e.key === 'Escape') {{ closeSearch(); e.stopPropagation(); }}
    if (e.key === 'Enter') {{
      const first = searchResults.querySelector('.search-result-item');
      if (first) first.click();
    }}
  }});
  searchOverlay.addEventListener('click', e => {{
    if (e.target === searchOverlay) closeSearch();
  }});

  // ── Presenter Timer ───────────────────────────────────────────────────────
  let _timerRunning = false, _timerStart = null, _timerElapsed = 0, _timerRAF = null;
  const timerDisplay = document.getElementById('timer-display');
  const timerBtn     = document.getElementById('timer-btn');
  const timerClose   = document.getElementById('timer-close');
  function formatTime(ms) {{
    const s = Math.floor(ms / 1000);
    const m = Math.floor(s / 60);
    return String(m).padStart(2,'0') + ':' + String(s % 60).padStart(2,'0');
  }}
  function timerTick() {{
    if (!_timerRunning) return;
    timerDisplay.textContent = formatTime(_timerElapsed + (Date.now() - _timerStart));
    _timerRAF = requestAnimationFrame(timerTick);
  }}
  function toggleTimer() {{
    // Show timer controls whenever notes panel is open
    const notesVisible = document.getElementById('notes-panel').classList.contains('visible');
    if (!notesVisible) toggleNotes();
    timerDisplay.style.display = 'inline';
    timerBtn.style.display = 'inline';
    timerClose.style.display = 'inline';
    if (_timerRunning) {{
      _timerElapsed += Date.now() - _timerStart;
      _timerRunning = false;
      cancelAnimationFrame(_timerRAF);
      timerBtn.textContent = '\u25b6 Resume';
    }} else {{
      _timerStart = Date.now();
      _timerRunning = true;
      timerBtn.textContent = '\u23f8 Pause';
      timerTick();
    }}
  }}
  function closeTimer() {{
    if (_timerRunning) {{
      _timerElapsed += Date.now() - _timerStart;
      _timerRunning = false;
      cancelAnimationFrame(_timerRAF);
    }}
    _timerElapsed = 0;
    timerDisplay.textContent = '00:00';
    timerDisplay.style.display = 'none';
    timerBtn.style.display = 'none';
    timerClose.style.display = 'none';
  }}
  timerBtn.addEventListener('click', toggleTimer);
  timerClose.addEventListener('click', closeTimer);

  // ── Notes panel close button ──────────────────────────────────────────────
  document.getElementById('notes-close').addEventListener('click', () => {{
    document.getElementById('notes-panel').classList.remove('visible');
  }});

  // ── Print/PDF mode ────────────────────────────────────────────────────────
  if (window.location.search.includes('print')) {{
    document.body.classList.add('print-mode');
    slides.forEach(sl => {{ sl.classList.add('active'); }});
  }}

  // ── Theme switcher (body-class CSS — no DOM patching needed) ─────────────
  const _themeClasses = ['theme-custom', 'theme-dark', 'theme-light', 'theme-hc'];
  const _themeNames   = ['Custom', 'Dark', 'Light', 'High Contrast'];
  let _themeIdx = {_theme_idx};
  const _themeLabel = document.getElementById('theme-label');
  const _themeBtn = document.getElementById('theme-btn');
  function _syncThemeBtn() {{
    const name = _themeNames[_themeIdx];
    _themeBtn.setAttribute('aria-label', 'Switch theme, current theme ' + name);
    _themeBtn.setAttribute('data-tip', 'Theme: ' + name);
  }}
  _syncThemeBtn();

  function cycleTheme() {{
    if ({str(reference_mode).lower()}) return; // An approved source keeps its appearance.
    _themeIdx = (_themeIdx + 1) % _themeClasses.length;
    document.body.className = document.body.className.replace(/\\btheme-\\S+/g, '').trim() + ' ' + _themeClasses[_themeIdx];
    _themeLabel.textContent = 'Theme: ' + _themeNames[_themeIdx];
    _syncThemeBtn();
    // Re-init ECharts on the current slide so text/axis colours update for the new theme
    var curSlide = document.querySelector('.slide.active');
    if (curSlide && typeof window._initEchartsInSlide === 'function') {{
      // Dispose all cached instances in this slide so _initEchartsInSlide redraws them
      curSlide.querySelectorAll('.echart-pending').forEach(function(el) {{
        if (el.id && window._echartInstances && window._echartInstances[el.id]) {{
          window._echartInstances[el.id].dispose();
          delete window._echartInstances[el.id];
        }}
      }});
      window._initEchartsInSlide(curSlide);
    }}
  }}
  window.cycleTheme = cycleTheme;

  // ── Narration (Web Speech API) ───────────────────────────────────────────
  // Guard: only init when narration UI is present (omitted with --no-narrate)
  if (document.getElementById('narrate-btn')) {{
  const _synth = window.speechSynthesis;
  // States: 'stopped' | 'playing' | 'paused'
  let _narrState = 'stopped';
  let _ccVisible = false;
  let _narrateUtterance = null;
  let _selectedVoice = null;
  let _narrSlideIdx = 0;   // slide index we were on when paused
  let _currentAudio = null;  // Audio element for embedded narration
  const _narrateBtn     = document.getElementById('narrate-btn');
  const _narrateStopBtn = document.getElementById('narrate-stop-btn');
  const _ccBtn          = document.getElementById('cc-btn');
  const _subtitleBar    = document.getElementById('subtitle-bar');
  const _voicePicker    = document.getElementById('voice-picker');

  // Convenience: keep _narrating alias used by goTo() guard
  Object.defineProperty(window, '_narrating', {{ get: () => _narrState !== 'stopped' }});

  // Auto-pick best voice.
  // Preferred default: Microsoft Andrew (en-US) — clear, natural US English.
  // Falls back through Microsoft neural voices, then any non-Google voice.
  // Google TTS voices are last resort: they mispronounce short tech words (crbug.com/492714).
  const PREFERRED_VOICE = 'Microsoft Andrew';
  function _pickBestVoice(voices) {{
    const en = voices.filter(v => v.lang.startsWith('en'));
    const ms = en.filter(v => v.name.startsWith('Microsoft'));
    // 1. Exact preferred voice
    const preferred = en.find(v => v.name.startsWith(PREFERRED_VOICE));
    if (preferred) return preferred;
    // 2. Any Microsoft natural/online/neural voice
    const priorities = ['natural', 'online', 'neural', 'premium', 'enhanced'];
    for (const kw of priorities) {{
      const match = ms.find(v => v.name.toLowerCase().includes(kw));
      if (match) return match;
    }}
    // 3. Any Microsoft voice
    if (ms.length) return ms[0];
    // 4. Non-Google English voices
    const nonGoogle = en.filter(v => !v.name.includes('Google'));
    if (nonGoogle.length) return nonGoogle[0];
    // 5. Last resort
    return en[0] || voices[0];
  }}

  function _loadVoices() {{
    if (_useEmbeddedAudio || !_synth) return;
    const voices = _synth.getVoices();
    if (!voices.length) return; // not ready yet
    const en = voices.filter(v => v.lang.startsWith('en'));
    // Populate dropdown
    _voicePicker.innerHTML = '';
    en.forEach(v => {{
      const opt = document.createElement('option');
      opt.value = v.name;
      opt.textContent = v.name.replace('Microsoft ', '').replace(' Online (Natural)', ' ✦').replace(' Online', ' ⭐') + (v.localService ? '' : ' 🌐');
      _voicePicker.appendChild(opt);
    }});
    // Select best
    if (!_selectedVoice) {{
      _selectedVoice = _pickBestVoice(voices);
      _voicePicker.value = _selectedVoice.name;
    }}
  }}

  if (_synth && _synth.onvoiceschanged !== undefined) {{
    _synth.onvoiceschanged = _loadVoices;
  }}
  // Also try immediately (Chrome loads sync sometimes)
  setTimeout(_loadVoices, 100);

  // Hide voice picker when using embedded neural audio (voice baked at render time)
  if (_useEmbeddedAudio) {{
    const tracks = Object.entries(narrationVoices);
    _voicePicker.hidden = tracks.length < 2;
    _voicePicker.innerHTML = '';
    tracks.forEach(([id, track]) => {{
      const option = document.createElement('option');
      option.value = id; option.textContent = track.label;
      _voicePicker.appendChild(option);
    }});
    _voicePicker.value = activeNarrationVoice;
    if (tracks.length > 1) _voicePicker.dataset.localVoices = 'true';
  }}

  _voicePicker.addEventListener('change', () => {{
    if (_useEmbeddedAudio) {{
      stopNarration();
      activeNarrationVoice = _voicePicker.value;
      return;
    }}
    const voices = _synth.getVoices();
    _selectedVoice = voices.find(v => v.name === _voicePicker.value) || _selectedVoice;
  }});

  function _showSubtitle(text) {{
    if (!_ccVisible || !text) {{ _subtitleBar.style.display = 'none'; return; }}
    _subtitleBar.textContent = text;
    _subtitleBar.style.display = 'block';
  }}

  function _hideSubtitle() {{
    _subtitleBar.style.display = 'none';
  }}

  // Normalise tech terms so the TTS engine pronounces them correctly.
  // Add entries here whenever a term is mispronounced.
  function _ttsPreprocess(raw) {{
    return raw
      // "git" → "gitt": double-t is not an acronym pattern, forces monosyllabic reading [gɪt].
      // Background: Google TTS reads 3-letter lowercase words as acronyms (crbug.com/492714).
      // Microsoft voices don't need this fix but gitt is harmless — both say [gɪt].
      .replace(/\bgit\b/gi, 'gitt')
      // "CLI" → spelled out
      .replace(/\bCLI\b/g, 'C.L.I.')
      // "API" → spelled out (most engines handle this but some say "apee")
      .replace(/\bAPI\b/g, 'A.P.I.')
      // "LLM" → spelled out
      .replace(/\bLLM\b/g, 'L.L.M.')
      // "YAML" → "yamel"
      .replace(/\bYAML\b/g, 'yamel')
      // "OpenAPI" → "Open A.P.I."
      .replace(/\bOpenAPI\b/g, 'Open A.P.I.')
      // "haal-" prefixes → read naturally without the hyphen noise
      .replace(/\bhaal-/g, 'Haal ');
  }}

  // Embedded clips are stored as data: URIs (render_video.py reads them from the
  // HTML in that form). Hosts with a strict Content-Security-Policy such as the
  // KiroCrew dashboard (media-src 'self' blob:) refuse data: media, which made
  // playback fall back to the robotic Web Speech voice. Decode each clip once
  // into a blob: URL, which those policies allow and file:// pages accept too.
  const _audioBlobUrls = {{}};
  function _audioUrlFor(idx) {{
    const sources = narrationVoices[activeNarrationVoice]?.sources || narrationAudioSrcs;
    const src = sources[idx] || '';
    const key = activeNarrationVoice + ':' + idx;
    if (!src.startsWith('data:') || typeof URL.createObjectURL !== 'function') return src;
    if (_audioBlobUrls[key]) return _audioBlobUrls[key];
    try {{
      const comma = src.indexOf(',');
      let mime = src.slice(5, comma).split(';')[0] || 'audio/mpeg';
      if (mime === 'audio/mp3') mime = 'audio/mpeg';
      const bin = atob(src.slice(comma + 1));
      const bytes = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
      _audioBlobUrls[key] = URL.createObjectURL(new Blob([bytes], {{ type: mime }}));
      return _audioBlobUrls[key];
    }} catch (e) {{
      return src;
    }}
  }}

  function _stopAudio() {{
    if (_currentAudio) {{
      _currentAudio.pause();
      _currentAudio.onended = null;
      _currentAudio.onerror = null;
      // Keep the element alive — destroying it breaks autoplay gesture chain
    }}
  }}

  function _advanceAfterNarration(idx) {{
    if (_narrState !== 'playing') return;
    if (idx + 1 < total) {{
      setTimeout(() => {{
        if (_narrState !== 'playing') return;
        goTo(idx + 1, true);
        _narrateSlide(idx + 1);
      }}, narrationPauseMs);
    }} else {{
      stopNarration();
    }}
  }}

  function _playSpeechNarration(idx, rawText) {{
    const text = _ttsPreprocess(rawText);
    _narrateUtterance = new SpeechSynthesisUtterance(text);
    if (_selectedVoice) _narrateUtterance.voice = _selectedVoice;
    _narrateUtterance.rate  = 0.95;
    _narrateUtterance.pitch = 1;
    _narrateUtterance.lang  = _selectedVoice ? _selectedVoice.lang : 'en-US';
    _narrateUtterance.onend = () => {{ _advanceAfterNarration(idx); }};
    _narrateUtterance.onerror = () => {{ stopNarration(); }};
    _synth.speak(_narrateUtterance);
  }}

  function _narrateSlide(idx) {{
    if (_narrState === 'stopped') return;
    _narrSlideIdx = idx;
    _stopAudio();
    const rawText = narrations[idx] || notes[idx] || '';
    _showSubtitle(rawText);
    if (!rawText) {{
      setTimeout(() => {{
        if (_narrState !== 'playing') return;
        if (idx + 1 < total) {{ goTo(idx + 1, true); _narrateSlide(idx + 1); }}
        else {{ stopNarration(); }}
      }}, 1200);
      return;
    }}
    // Prefer embedded neural audio when available
    const audioSrc = _useEmbeddedAudio ? _audioUrlFor(idx) : '';
    if (audioSrc) {{
      if (!_currentAudio) _currentAudio = new Audio();
      _currentAudio.onended = () => {{ _advanceAfterNarration(idx); }};
      _currentAudio.onerror = () => {{
        if (activeNarrationVoice) {{ stopNarration(); _narrateLabel.textContent = 'Audio unavailable'; }}
        else _playSpeechNarration(idx, rawText);
      }};
      _currentAudio.src = audioSrc;
      _currentAudio.play().catch(() => {{
        if (activeNarrationVoice) {{ stopNarration(); _narrateLabel.textContent = 'Try Listen again'; }}
        else _playSpeechNarration(idx, rawText);
      }});
    }} else {{
      _playSpeechNarration(idx, rawText);
    }}
  }}

  const _narrateLabel = document.getElementById('narrate-label');
  function _setNarrBtnState(state) {{
    const ui = {{
      stopped: ['Listen', 'Play narration'],
      playing: ['Pause',  'Pause narration'],
      paused:  ['Resume', 'Resume narration'],
    }}[state];
    _narrateBtn.dataset.state = state;
    _narrateLabel.textContent = ui[0];
    _narrateBtn.setAttribute('aria-label', ui[1]);
    _narrateBtn.setAttribute('data-tip', ui[1]);
    _narrateStopBtn.hidden = (state === 'stopped');
    _voicePicker.hidden = _useEmbeddedAudio ? Object.keys(narrationVoices).length < 2 : state !== 'stopped';
  }}

  function stopNarration() {{
    _narrState = 'stopped';
    if (_synth) _synth.cancel();
    if (_currentAudio) {{
      _currentAudio.pause();
      _currentAudio.onended = null;
      _currentAudio.onerror = null;
      _currentAudio.removeAttribute('src');
      _currentAudio = null;
    }}
    _hideSubtitle();
    _setNarrBtnState('stopped');
  }}

  function startNarration() {{
    if (!_synth) {{ alert('Speech synthesis not supported in this browser.'); return; }}
    _narrState = 'playing';
    _setNarrBtnState('playing');
    // Create Audio element during user gesture so browsers allow later .play() calls
    if (_useEmbeddedAudio && !_currentAudio) {{
      _currentAudio = new Audio();
    }}
    _narrateSlide(current);
  }}

  function toggleNarration() {{
    if (_narrState === 'stopped')  {{ startNarration(); }}
    else if (_narrState === 'playing') {{
      // Pause
      _narrState = 'paused';
      if (_currentAudio) _currentAudio.pause();
      else _synth.pause();
      _setNarrBtnState('paused');
    }} else {{
      // Resume
      _narrState = 'playing';
      if (_currentAudio) {{
        _currentAudio.play();
      }} else {{
        _synth.resume();
        if (!_synth.speaking && !_synth.pending) {{
          _narrateSlide(_narrSlideIdx);
        }}
      }}
      _setNarrBtnState('playing');
    }}
  }}

  function toggleCC() {{
    _ccVisible = !_ccVisible;
    _ccBtn.setAttribute('aria-pressed', String(_ccVisible));
    _ccBtn.setAttribute('data-tip', _ccVisible ? 'Subtitles: on' : 'Subtitles: off');
    if (!_ccVisible) _hideSubtitle();
    else if (_narrating) _showSubtitle(narrations[current] || notes[current] || '');
  }}

  window.toggleNarration = toggleNarration;
  window.toggleCC = toggleCC;
  window.stopNarration = stopNarration;
  }} // end narration guard

  function toggleOverview() {{
    overviewMode = !overviewMode;
    if (overviewMode) {{
      deck.classList.add('overview');
      slides.forEach(sl => {{ sl.classList.remove('prev'); sl.classList.add('active'); }});
      // Compute zoom scale: cell width / full viewport width
      // Grid: 4 cols, gap 16px×3, padding 20px×2
      requestAnimationFrame(() => {{
        const cellW = (window.innerWidth - 40 - 48) / 4;
        const scale = cellW / window.innerWidth;
        slides.forEach(sl => {{
          sl.style.width = window.innerWidth + 'px';
          sl.style.height = window.innerHeight + 'px';
          sl.style.zoom = scale;
          sl.style.padding = '50px 70px';
          sl.style.opacity = '1';
          sl.style.pointerEvents = 'auto';
        }});
      }});
    }} else {{
      deck.classList.remove('overview');
      slides.forEach(sl => {{
        sl.style.cssText = ''; // clear all JS-applied inline overrides
        sl.classList.remove('active', 'prev');
      }});
      goTo(current);
    }}
  }}

  function toggleNotes() {{
    notesVisible = !notesVisible;
    document.getElementById('notes-panel').classList.toggle('visible', notesVisible);
  }}

  function toggleHelp() {{
    document.getElementById('help-overlay').classList.toggle('visible');
  }}

  // Keyboard nav
  document.addEventListener('keydown', e => {{
    // Typing in a field (search, notes, voice picker) must never trigger deck shortcuts,
    // and Space/Enter on a focused control must activate that control, not change slide.
    const _tgt = e.target instanceof Element ? e.target : null;
    if (_tgt && e.key !== 'Escape' && _tgt.closest('input, textarea, select, [contenteditable="true"]')) return;
    if (_tgt && (e.key === ' ' || e.key === 'Enter') && _tgt.closest('button, a[href], summary')) return;
    if (e.key === 'Escape') {{
      if (typeof _closeDeckMeta === 'function' && _closeDeckMeta()) return;
      document.getElementById('help-overlay').classList.remove('visible');
      diagOverlay.style.display = 'none';
      if (searchOverlay.classList.contains('visible')) {{ closeSearch(); return; }}
      if (overviewMode) toggleOverview();
      return;
    }}
    if (e.key === '?' || (e.key === '/' && e.shiftKey)) {{ toggleHelp(); return; }}
    if (e.key === '/' && !e.shiftKey && document.activeElement !== document.getElementById('anno-textarea')) {{
      e.preventDefault(); openSearch(); return;
    }}
    if (e.key === 't' || e.key === 'T') {{
      if (document.activeElement !== document.getElementById('anno-textarea')) {{
        toggleTimer(); return;
      }}
    }}
    if (e.key === 'f' || e.key === 'F') {{
      if (!document.fullscreenElement) document.documentElement.requestFullscreen();
      else document.exitFullscreen();
      return;
    }}
    if (e.key === 'o' || e.key === 'O') {{ toggleOverview(); return; }}
    if (e.key === 'n' || e.key === 'N') {{ toggleNotes(); return; }}
    if (e.key === 'a' || e.key === 'A') {{
      if (document.activeElement === document.getElementById('anno-textarea')) return;
      toggleAnnotations(); return;
    }}

    switch(e.key) {{
      case 'ArrowRight': case 'ArrowDown': case ' ':
        e.preventDefault();
        // If current slide has unrevealed items, reveal next instead of advancing
        if ((e.key === 'ArrowRight' || e.key === ' ') && hasUnrevealedItems()) {{
          revealNext(slides[current]);
        }} else {{
          goTo(current + 1);
        }}
        break;
      case 'ArrowLeft': case 'ArrowUp':
        e.preventDefault(); goTo(current - 1); break;
      case 'Home': goTo(0); break;
      case 'End': goTo(total - 1); break;
    }}
  }});

  // Click nav (left/right halves)
  deck.addEventListener('click', e => {{
    if (overviewMode) {{
      const sl = e.target.closest('.slide');
      if (sl) {{
        current = parseInt(sl.dataset.index);
        toggleOverview();
      }}
      return;
    }}
    // Don't navigate if clicking interactive elements
    if (e.target.closest('a, button, .mermaid')) return;
    const x = e.clientX / window.innerWidth;
    if (x > 0.5) goTo(current + 1);
    else goTo(current - 1);
  }});

  // Help overlay click-to-close
  document.getElementById('help-overlay').addEventListener('click', e => {{
    if (e.target === document.getElementById('help-overlay') ||
        e.target.closest('.help-content'))
      document.getElementById('help-overlay').classList.remove('visible');
  }});

  // Touch swipe support
  let touchStartX = 0;
  deck.addEventListener('touchstart', e => {{ touchStartX = e.touches[0].clientX; }});
  deck.addEventListener('touchend', e => {{
    const dx = e.changedTouches[0].clientX - touchStartX;
    if (Math.abs(dx) > 50) {{
      if (dx < 0) goTo(current + 1);
      else goTo(current - 1);
    }}
  }});

  // Mouse-wheel / trackpad scroll navigation (debounced)
  let _wheelLock = false;
  document.addEventListener('wheel', e => {{
    if (overviewMode || searchOverlay.classList.contains('visible')) return;
    if (_wheelLock) return;
    _wheelLock = true;
    setTimeout(() => {{ _wheelLock = false; }}, 600);
    if (e.deltaY > 0) {{
      if (hasUnrevealedItems()) revealNext(slides[current]);
      else goTo(current + 1);
    }} else {{
      goTo(current - 1);
    }}
  }}, {{ passive: true }});

  // Nav arrow click handlers
  document.getElementById('nav-left').addEventListener('click', e => {{ e.stopPropagation(); goTo(current - 1); }});
  document.getElementById('nav-right').addEventListener('click', e => {{ e.stopPropagation(); goTo(current + 1); }});

  // Build dot navigation: real buttons, one tab stop (roving tabindex), titled for screen readers
  const dotNav = document.getElementById('dot-nav');
  slides.forEach((sl, i) => {{
    const dot = document.createElement('button');
    dot.type = 'button';
    dot.className = 'pf-dot';
    const _ttl = ((sl.querySelector('h1,h2') || {{}}).textContent || '').trim().replace(/\\s+/g, ' ');
    const _short = _ttl.length > 48 ? _ttl.slice(0, 47) + '…' : _ttl;
    dot.setAttribute('aria-label', 'Slide ' + (i + 1) + (_ttl ? ': ' + _ttl : ''));
    dot.setAttribute('data-tip', (i + 1) + (_short ? '. ' + _short : ''));
    dot.tabIndex = i === current ? 0 : -1;
    if (i === current) dot.setAttribute('aria-current', 'step');
    dot.addEventListener('click', e => {{ e.stopPropagation(); goTo(i); }});
    dotNav.appendChild(dot);
  }});
  if (total > 24) dotNav.classList.add('pf-many');
  const _counterTotal = document.querySelector('#pf-counter .pf-counter-total');
  if (_counterTotal) _counterTotal.textContent = ' / ' + total;
  const _counterNow = document.getElementById('pf-counter');
  if (_counterNow) _counterNow.firstChild.nodeValue = String(current + 1);

  // Help hint button
  document.getElementById('help-hint').addEventListener('click', e => {{ e.stopPropagation(); toggleHelp(); }});

  // ── Control dock: auto-hide when the pointer is idle ──────────
  // Stays visible while hovered, while a control has keyboard focus, or while the
  // details popup is open. Automated captures (render_video.py) start hidden so
  // exported frames show only the slide.
  const _dock = document.getElementById('pf-dock');
  const _metaBtn = document.getElementById('deck-meta-btn');
  const _metaPop = document.getElementById('deck-meta-popup');
  let _dockTimer = null;
  function _dockBusy() {{
    return _dock.matches(':hover') || !!_dock.querySelector(':focus-visible') ||
           (_metaPop && !_metaPop.hidden);
  }}
  function _scheduleDockHide() {{
    clearTimeout(_dockTimer);
    _dockTimer = setTimeout(() => {{
      if (_dockBusy()) {{ _scheduleDockHide(); return; }}
      document.body.classList.add('pf-dock-idle');
    }}, 3000);
  }}
  function _showDock() {{
    document.body.classList.remove('pf-dock-idle');
    _scheduleDockHide();
  }}
  ['mousemove', 'pointerdown', 'touchstart'].forEach(ev =>
    document.addEventListener(ev, _showDock, {{ passive: true }}));
  _dock.addEventListener('focusin', _showDock);
  if (navigator.webdriver) document.body.classList.add('pf-dock-idle');
  else _scheduleDockHide();

  // ── Deck details disclosure (click / Enter / Space; Escape or outside click closes)
  function _closeDeckMeta() {{
    if (!_metaPop || _metaPop.hidden) return false;
    _metaPop.hidden = true;
    _metaBtn.setAttribute('aria-expanded', 'false');
    return true;
  }}
  window._closeDeckMeta = _closeDeckMeta;
  if (_metaBtn && _metaPop) {{
    _metaBtn.addEventListener('click', e => {{
      e.stopPropagation();
      const open = _metaPop.hidden;
      _metaPop.hidden = !open;
      _metaBtn.setAttribute('aria-expanded', String(open));
    }});
    document.addEventListener('click', e => {{
      if (!e.target.closest('#deck-meta-bar')) _closeDeckMeta();
    }});
  }}

  // ── Annotations (localStorage) ────────────────────────────

  function saveAnno() {{
    const txt = document.getElementById('anno-textarea').value.trim();
    const key = String(current);
    if (txt) annoData[key] = txt;
    else delete annoData[key];
    try {{ localStorage.setItem(STORAGE_KEY, JSON.stringify(annoData)); }} catch(e) {{}}
    updateAnnoUI();
  }}

  function updateAnnoUI() {{
    const count = Object.keys(annoData).length;
    document.getElementById('anno-count').textContent = count + ' slide' + (count !== 1 ? 's' : '') + ' annotated';
    document.getElementById('anno-saved').textContent = '';
    // Update dot indicators
    document.querySelectorAll('#dot-nav .pf-dot').forEach((d, i) => {{
      d.classList.toggle('has-note', !!annoData[String(i)]);
    }});
    // Update toggle button
    document.getElementById('anno-toggle').classList.toggle('has-notes', count > 0);
  }}

  function toggleAnnotations() {{
    annoVisible = !annoVisible;
    document.getElementById('anno-panel').classList.toggle('visible', annoVisible);
    document.body.classList.toggle('pf-anno-open', annoVisible);
    document.getElementById('anno-toggle').setAttribute('aria-expanded', String(annoVisible));
    if (annoVisible) {{
      loadAnnoForSlide();
      // Defer focus so the triggering keystroke ('A') is not inserted into the textarea
      setTimeout(() => document.getElementById('anno-textarea').focus(), 0);
    }}
  }}

  // Auto-save on typing (debounced)
  let annoTimer = null;
  document.getElementById('anno-textarea').addEventListener('input', () => {{
    clearTimeout(annoTimer);
    document.getElementById('anno-saved').textContent = '';
    annoTimer = setTimeout(() => {{
      saveAnno();
      document.getElementById('anno-saved').textContent = '\u2713 Saved';
      document.getElementById('anno-saved').className = 'saved';
    }}, 400);
  }});

  // Prevent keyboard nav when typing in annotation
  document.getElementById('anno-textarea').addEventListener('keydown', e => {{
    e.stopPropagation();
    if (e.key === 'Escape') {{ saveAnno(); toggleAnnotations(); }}
  }});

  // Close button
  document.getElementById('anno-close').addEventListener('click', e => {{
    e.stopPropagation(); saveAnno(); if (annoVisible) toggleAnnotations();
  }});

  // Auto-hide 4 s after the textarea loses focus (user clicked away)
  let _annoHideTimer = null;
  document.getElementById('anno-textarea').addEventListener('blur', () => {{
    _annoHideTimer = setTimeout(() => {{
      if (annoVisible) toggleAnnotations();
    }}, 4000);
  }});
  document.getElementById('anno-textarea').addEventListener('focus', () => {{
    clearTimeout(_annoHideTimer);
  }});

  // Toggle button
  document.getElementById('anno-toggle').addEventListener('click', e => {{
    e.stopPropagation(); toggleAnnotations();
  }});

  // Export: download as JSON
  document.getElementById('anno-export').addEventListener('click', e => {{
    e.stopPropagation();
    const payload = {{ title: TITLE, deckStorageKey: STORAGE_KEY, exportedAt: new Date().toISOString(), notes: annoData }};
    const blob = new Blob([JSON.stringify(payload, null, 2)], {{ type: 'application/json' }});
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = TITLE.replace(/[^a-zA-Z0-9]/g, '_') + '_notes.json';
    a.click();
    URL.revokeObjectURL(url);
  }});

  // Import: load from JSON file
  document.getElementById('anno-import').addEventListener('click', e => {{
    e.stopPropagation();
    document.getElementById('anno-file-input').click();
  }});
  document.getElementById('anno-file-input').addEventListener('change', e => {{
    const file = e.target.files[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {{
      try {{
        const data = JSON.parse(reader.result);
        const importedDeckKey = data.deckStorageKey || '';
        const importedTitle = data.title || 'another presentation';
        if (importedDeckKey && importedDeckKey !== STORAGE_KEY) {{
          alert('This note file belongs to a different deck: ' + importedTitle);
          return;
        }}
        if (!importedDeckKey && importedTitle && importedTitle !== TITLE) {{
          if (importedTitle === 'Presentation') {{
            const shouldImportLegacy = confirm('This note file comes from an older generic presentation export and is not deck-bound. Import it into the current deck?');
            if (!shouldImportLegacy) return;
          }} else {{
          alert('This note file belongs to a different deck: ' + importedTitle);
          return;
          }}
        }}
        if (data.notes && typeof data.notes === 'object') {{
          annoData = data.notes;
          try {{ localStorage.setItem(STORAGE_KEY, JSON.stringify(annoData)); }} catch(e) {{}}
          loadAnnoForSlide();
          updateAnnoUI();
          document.getElementById('anno-saved').textContent = '\u2713 Imported ' + Object.keys(annoData).length + ' notes';
          document.getElementById('anno-saved').className = 'saved';
        }}
      }} catch(err) {{ alert('Invalid JSON file'); }}
    }};
    reader.readAsText(file);
    e.target.value = ''; // reset so same file can be re-imported
  }});

  // Clear current slide note
  document.getElementById('anno-clear').addEventListener('click', e => {{
    e.stopPropagation();
    document.getElementById('anno-textarea').value = '';
    saveAnno();
    document.getElementById('anno-saved').textContent = '\u2713 Cleared';
  }});

  // Clear ALL notes across every slide
  document.getElementById('anno-clear-all').addEventListener('click', e => {{
    e.stopPropagation();
    if (!confirm('Clear all notes on every slide? This cannot be undone.')) return;
    annoData = {{}};
    try {{ localStorage.removeItem(STORAGE_KEY); }} catch(err) {{}}
    document.getElementById('anno-textarea').value = '';
    updateAnnoUI();
    document.getElementById('anno-saved').textContent = '\u2713 All notes cleared';
    document.getElementById('anno-saved').className = 'saved';
  }});

  // Init Tippy.js tooltips
  if (typeof tippy !== 'undefined') {{
    tippy('[data-tippy-content]', {{
      animation: 'scale', placement: 'top', arrow: true,
      delay: [200, 0], duration: [200, 150]
    }});
  }}

  // Initial annotation UI state
  updateAnnoUI();

  // Hash-based starting slide
  const hash = parseInt(location.hash.slice(1));
  goTo(hash > 0 && hash <= total ? hash - 1 : 0);
  document.body.classList.add('pf-ready');

  // ECharts deferred init: run once on first load (handles slide 1 charts)
  // goTo() already calls _initEchartsInSlide on every subsequent navigation.
  document.addEventListener('DOMContentLoaded', function() {{
    var active = document.querySelector('.slide.active');
    if (active && typeof window._initEchartsInSlide === 'function') {{
      window._initEchartsInSlide(active);
    }}
  }});
  // Also try after a short delay (ECharts CDN may finish slightly after DOMContentLoaded)
  setTimeout(function() {{
    var active = document.querySelector('.slide.active');
    if (active && typeof window._initEchartsInSlide === 'function') {{
      window._initEchartsInSlide(active);
    }}
  }}, 800);
}})();
</script>
</body>
</html>'''


# ── LibreOffice Integration ───────────────────────────────────────────────────

def find_libreoffice() -> str | None:
    """Find the LibreOffice soffice executable."""
    # Check PATH first
    soffice = shutil.which("soffice")
    if soffice:
        return soffice
    # Common Windows paths
    for prog_dir in [os.environ.get("ProgramFiles", ""), os.environ.get("ProgramFiles(x86)", "")]:
        if prog_dir:
            candidate = Path(prog_dir) / "LibreOffice" / "program" / "soffice.exe"
            if candidate.exists():
                return str(candidate)
    # macOS
    mac_path = Path("/Applications/LibreOffice.app/Contents/MacOS/soffice")
    if mac_path.exists():
        return str(mac_path)
    return None


def export_pdf_with_playwright(html_path: Path, output_path: Path):
    """Generate PDF using Playwright (Chromium).
    Perfect CSS support: @page, page-break-after, gradients, Mermaid JS.
    """
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("  ERROR: Playwright not available. Install with: pip install playwright && playwright install chromium")
        sys.exit(1)

    print(f"  Rendering PDF with Playwright (Chromium)...")
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page()
            file_url = html_path.resolve().as_uri()
            page.goto(file_url, wait_until="networkidle")
            # Wait for Mermaid JS to render all diagrams
            page.wait_for_function(
                """() => {
                    const m = document.querySelectorAll('.mermaid');
                    if (m.length === 0) return true;
                    return document.querySelectorAll('.mermaid[data-processed]').length >= m.length;
                }""",
                timeout=15000,
            )
            # Wait for post-render SVG height fix script
            page.wait_for_timeout(1500)
            page.pdf(
                path=str(output_path),
                width="254mm",
                height="143mm",
                margin={"top": "0", "right": "0", "bottom": "0", "left": "0"},
                print_background=True,
                prefer_css_page_size=True,
            )
            browser.close()

        if output_path.exists():
            size = output_path.stat().st_size
            print(f"  Done: {output_path}")
            print(f"  Size: {size:,} bytes")
        else:
            print(f"  ERROR: PDF not created at {output_path}")
    except Exception as e:
        print(f"  ERROR: Playwright PDF export failed: {e}")
        sys.exit(1)


def prerender_mermaid_pngs(codes: list[str], theme: dict) -> dict[str, str]:
    """Pre-render Mermaid code blocks to PNG base64 data-URIs using Playwright.
    One browser launch, one page — screenshots each rendered diagram.
    Returns dict mapping mermaid_code -> base64 data URI string.
    """
    if not codes:
        return {}

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("  WARNING: Playwright not available — Mermaid diagrams will show as text in PDF.")
        return {}

    import base64
    t = theme
    # Build a single HTML page with all Mermaid blocks, each in its own container
    divs = "\n".join(
        f'<div id="wrap{i}" style="display:inline-block; padding:20px; background:white;">'
        f'<div class="mermaid" id="m{i}">{code}</div></div><br>'
        for i, code in enumerate(codes)
    )
    html_page = f'''<!DOCTYPE html><html><head>
<script src="https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.min.js"></script>
<script>
if (typeof mermaid !== 'undefined') {{
mermaid.initialize({{
  startOnLoad: true, theme: 'base',
  themeVariables: {{
    primaryColor: '{t["accent"]}', primaryTextColor: '#fff',
    primaryBorderColor: '{t["accent"]}', lineColor: '#333',
    secondaryColor: '{t["accent2"]}', tertiaryColor: '#f0f6ff',
    signalColor: '#333', signalTextColor: '#222',
    actorTextColor: '#fff', actorBkg: '{t["accent"]}',
    actorBorder: '{t["accent"]}', actorLineColor: '#666',
    noteBkgColor: '#fff8dc', noteTextColor: '#333', noteBorderColor: '#e0d68a',
    activationBkgColor: '#e8effb', activationBorderColor: '{t["accent"]}'
  }},
  flowchart: {{ curve: 'basis', padding: 20, useMaxWidth: true }},
  sequence: {{ actorMargin: 80, messageMargin: 50, useMaxWidth: true, mirrorActors: true }},
  fontSize: 16
}});
}}
</script>
</head><body style="background:white; margin:0;">
{divs}
</body></html>'''

    print(f"  Pre-rendering {len(codes)} Mermaid diagram(s) to PNG...")
    pngs = {}
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 1400, "height": 900})
            page.set_content(html_page, wait_until="networkidle")
            page.wait_for_function(
                f"document.querySelectorAll('.mermaid[data-processed]').length >= {len(codes)}",
                timeout=15000
            )
            for i, code in enumerate(codes):
                el = page.query_selector(f"#wrap{i}")
                if el:
                    png_bytes = el.screenshot(type="png")
                    b64 = base64.b64encode(png_bytes).decode()
                    pngs[code] = f"data:image/png;base64,{b64}"
                    print(f"    ✓ Diagram {i+1}/{len(codes)} captured ({len(png_bytes):,} bytes)")
                else:
                    print(f"    ✗ Diagram {i+1}/{len(codes)} — wrapper not found")
            browser.close()
    except Exception as e:
        print(f"  WARNING: Mermaid pre-rendering failed: {e}")

    return pngs


def build_print_html(deck: dict, theme: dict) -> str:
    """Build a print-optimized HTML with one visible slide per page.
    No JS navigation, no interactive elements — just static slides
    ready for LibreOffice headless conversion.
    Pre-renders Mermaid diagrams to inline SVGs via Playwright.
    """
    slides_data = deck.get("slides", [])
    meta = deck.get("meta", {})
    title = meta.get("title", "Presentation")
    t = theme

    slides_html = []
    for i, slide in enumerate(slides_data):
        layout = slide.get("layout", "bullets")
        renderer = LAYOUT_RENDERERS.get(layout, _render_bullets)
        inner = renderer(slide, i + 1, t)

        accent_bar = '' if layout == 'section' else f'<div style="position:absolute;top:0;left:0;width:100%;height:6px;background:linear-gradient(90deg,{t["accent"]},{t["accent2"]});"></div>'

        slides_html.append(f'''
    <div class="slide-page">
      {accent_bar}
      {inner}
      <div style="position:absolute;bottom:24px;right:40px;font-size:14px;color:#999;">{i+1}</div>
    </div>''')

    all_slides = "\n".join(slides_html)

    return f'''<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>{html_mod.escape(title)}</title>
<style>
@page {{ size: 254mm 143mm; margin: 0; }}
*, *::before, *::after {{ margin:0; padding:0; box-sizing:border-box; }}
html, body {{
  font-family: 'Segoe UI', 'Helvetica Neue', Arial, sans-serif;
  color: {t["text_color"]};
  background: white;
}}
.slide-page {{
  width: 254mm; height: 143mm;
  background: {t["bg_color"]};
  position: relative;
  display: flex; flex-direction: column;
  padding: 32px 48px;
  page-break-after: always;
  overflow: hidden;
  overflow: hidden;
}}
.slide-page:last-child {{ page-break-after: auto; }}

/* Typography */
h1 {{ font-size:44px; font-weight:700; line-height:1.15; margin-bottom:16px; color:{t["heading_color"]}; }}
h2 {{ font-size:32px; font-weight:600; line-height:1.2; margin-bottom:14px; color:{t["heading_color"]}; }}
h3 {{ font-size:22px; font-weight:600; margin-bottom:10px; color:{t["subheading_color"]}; }}
p, li {{ font-size:18px; line-height:1.5; }}
ul, ol {{ padding-left:30px; }}
li {{ margin-bottom:8px; }}
li::marker {{ color:{t["accent"]}; }}

/* Layout */
.slide-content {{ flex:1; display:flex; flex-direction:column; min-height:0; }}
.center-content {{ display:flex; align-items:center; justify-content:center; }}
.two-col {{ display:flex; gap:32px; flex:1; min-height:0; }}
.two-col > * {{ flex:1; min-width:0; }}
.grow {{ flex:1; min-height:0; overflow:hidden; }}
.badge {{ display:inline-block; padding:5px 14px; border-radius:16px; font-size:15px; font-weight:600; margin-bottom:10px; }}

/* Cards & Tables */
.card {{ background:#f8f9fa; border-radius:12px; padding:22px; border:1px solid #e9ecef; }}
.card-accent {{ border-left:4px solid {t["accent"]}; }}
table {{ width:100%; border-collapse:collapse; font-size:17px; }}
th {{ background:{t["accent"]}; color:white; padding:10px 14px; text-align:left; font-weight:600; }}
td {{ padding:8px 14px; border-bottom:1px solid #dee2e6; }}
tr:nth-child(even) td {{ background:#f8f9fa; }}
.callout {{ background:#f0f6ff; border-left:4px solid {t["accent"]}; padding:16px 22px; border-radius:0 10px 10px 0; font-size:18px; margin-top:16px; }}
.pros {{ background:#e8f5e9; border-radius:12px; padding:22px; }}
.pros h3 {{ color:#2e7d32; }}
.cons {{ background:#ffebee; border-radius:12px; padding:22px; }}
.cons h3 {{ color:#c62828; }}
.icon-list {{ list-style:none; padding-left:0; }}
.icon-list li {{ padding-left:30px; position:relative; margin-bottom:10px; }}
.icon-list li::before {{ content: attr(data-icon); position:absolute; left:0; top:0; font-size:17px; }}
.timeline {{ display:flex; gap:16px; flex:1; margin-top:18px; }}
.timeline-phase {{ flex:1; border-radius:12px; padding:18px; border-top:4px solid {t["accent"]}; background:#f8f9fa; }}
.timeline-phase h3 {{ font-size:17px; margin-bottom:4px; }}
.timeline-phase .phase-time {{ font-size:14px; color:{t["accent"]}; font-weight:600; margin-bottom:10px; }}
.timeline-phase ul {{ font-size:15px; }}
.timeline-phase li {{ margin-bottom:4px; }}
.points-grid {{ display:grid; gap:8px; margin-top:8px; flex:1; align-content:start; }}
.points-grid .card {{ padding:8px 12px !important; }}
.points-grid .card .kp-icon {{ font-size:20px !important; margin-bottom:2px !important; }}
.points-grid .card h3 {{ font-size:14px !important; margin-bottom:2px !important; }}
.points-grid .card p {{ font-size:11px !important; line-height:1.3 !important; color:#555; }}
.footer-brand {{ position:absolute; bottom:16px; left:56px; font-size:12px; color:#aaa; letter-spacing:1px; }}
.animated-list {{ /* no animation in print */ }}
.hover-lift {{ /* no hover in print */ }}

/* Mermaid — will be rendered by Chromium JS */
.mermaid {{ display:flex; align-items:center; justify-content:center; width:100%;
  flex:1; min-height:0; padding:4px; overflow:hidden;
  max-height: calc(143mm - 110px);
}}
.mermaid svg {{ max-width:100%; height:auto !important; max-height:100%; }}
{t.get("css_overrides", "")}
</style>
<script src="https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.min.js"></script>
<script>
if (typeof mermaid !== 'undefined') {{
mermaid.initialize({{
  startOnLoad: true, theme: 'base',
  themeVariables: {{
    primaryColor: '{t["accent"]}', primaryTextColor: '#fff',
    primaryBorderColor: '{t["accent"]}', lineColor: '#333',
    secondaryColor: '{t["accent2"]}', tertiaryColor: '#f0f6ff',
    signalColor: '#333', signalTextColor: '#222',
    actorTextColor: '#fff', actorBkg: '{t["accent"]}',
    actorBorder: '{t["accent"]}', actorLineColor: '#666',
    noteBkgColor: '#fff8dc', noteTextColor: '#333', noteBorderColor: '#e0d68a',
    activationBkgColor: '#e8effb', activationBorderColor: '{t["accent"]}'
  }},
  flowchart: {{ curve: 'basis', padding: 20, useMaxWidth: true }},
  sequence: {{ actorMargin: 80, messageMargin: 50, useMaxWidth: true, mirrorActors: true }},
  fontSize: 12
}});
}}
// After Mermaid renders, scale oversized SVGs to fit their container
document.addEventListener('DOMContentLoaded', () => {{
  setTimeout(() => {{
    document.querySelectorAll('.mermaid svg').forEach(svg => {{
      const container = svg.closest('.mermaid');
      if (!container) return;
      const cH = container.clientHeight || container.parentElement.clientHeight;
      const sH = svg.getBoundingClientRect().height;
      if (sH > cH && cH > 0) {{
        const scale = cH / sH;
        svg.style.transform = 'scale(' + scale + ')';
        svg.style.transformOrigin = 'top center';
      }}
    }});
  }}, 1200);
}});
</script>
</head>
<body>
{all_slides}
</body>
</html>'''


def export_with_libreoffice(html_path: Path, output_format: str, output_path: Path):
    """Use LibreOffice headless to convert print-HTML to PDF or PPTX.
    For PPTX: goes HTML → PDF first, then PDF → PPTX (Impress import).
    """
    soffice = find_libreoffice()
    if not soffice:
        print("  ERROR: LibreOffice not found. Install from https://www.libreoffice.org/")
        print("         Or use --open and print to PDF from the browser (Ctrl+P).")
        sys.exit(1)

    out_dir = output_path.parent
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"  LibreOffice: {soffice}")

    def _lo_convert(src: Path, to_fmt: str, dest_dir: Path) -> Path:
        """Run one LibreOffice headless conversion."""
        with tempfile.TemporaryDirectory() as tmpdir:
            cmd = [
                soffice, "--headless", "--invisible",
                f"-env:UserInstallation=file:///{Path(tmpdir).as_posix()}",
                "--convert-to", to_fmt,
                "--outdir", str(dest_dir),
                str(src),
            ]
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if result.returncode != 0:
            print(f"  ERROR: LibreOffice failed (exit {result.returncode})")
            if result.stderr:
                print(f"  stderr: {result.stderr[:500]}")
            sys.exit(1)
        return dest_dir / (src.stem + "." + to_fmt)

    if output_format == "pdf":
        print(f"  Converting:  {html_path.name} → .pdf")
        lo_output = _lo_convert(html_path, "pdf", out_dir)
    elif output_format == "pptx":
        # Two-step: HTML → PDF → PPTX (LibreOffice imports PDF into Impress)
        print(f"  Converting:  {html_path.name} → .pdf → .pptx")
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_dir = Path(tmpdir)
            pdf_path = _lo_convert(html_path, "pdf", tmp_dir)
            if not pdf_path.exists():
                print(f"  ERROR: Intermediate PDF not created")
                sys.exit(1)
            lo_output = _lo_convert(pdf_path, "pptx", out_dir)
    else:
        print(f"  ERROR: Unsupported format '{output_format}'. Use 'pdf' or 'pptx'.")
        sys.exit(1)

    # Move LO output to desired path (handle Windows file locking)
    if lo_output.exists() and lo_output.resolve() != output_path.resolve():
        try:
            if output_path.exists():
                output_path.unlink()
            shutil.move(str(lo_output), str(output_path))
        except (PermissionError, OSError) as e:
            # File likely locked by a viewer — copy to alt name
            alt_path = output_path.with_stem(output_path.stem + "_new")
            shutil.move(str(lo_output), str(alt_path))
            print(f"  NOTE: {output_path.name} is locked by another process.")
            print(f"        Saved as: {alt_path.name}")
            output_path = alt_path

    if output_path.exists():
        size = output_path.stat().st_size
        print(f"  Done: {output_path}")
        print(f"  Size: {size:,} bytes")
    else:
        print(f"  WARNING: Expected output not found at {output_path}")


def load_user_prefs() -> dict:
    """Load user presentation preferences from .olaf/preferences/presentations.json.
    Walks up from the script's location to find the repo root (.olaf folder).
    Returns an empty dict if not found."""
    search = Path(__file__).resolve()
    for _ in range(8):  # walk up at most 8 levels
        candidate = search / ".olaf" / "preferences" / "presentations.json"
        if candidate.exists():
            try:
                return json.loads(candidate.read_text(encoding="utf-8"))
            except Exception:
                return {}
        search = search.parent
    return {}


# ── Main ──────────────────────────────────────────────────────────────────────

def _discover_github_remote(start_path: Path) -> str:
    """Walk up from start_path looking for a git remote that points to GitHub.
    Returns an HTTPS URL like https://github.com/owner/repo, or empty string."""
    import re
    try:
        result = subprocess.run(
            ["git", "-C", str(start_path), "remote", "get-url", "origin"],
            capture_output=True, text=True, timeout=5
        )
        raw = result.stdout.strip()
        if not raw:
            return ""
        # SSH: git@github.com:owner/repo.git  → https://github.com/owner/repo
        m = re.match(r"git@github\.com:([\w.\-]+/[\w.\-]+?)(\.git)?$", raw)
        if m:
            return f"https://github.com/{m.group(1)}"
        # HTTPS already: https://github.com/owner/repo(.git)
        m = re.match(r"(https://github\.com/[\w.\-]+/[\w.\-]+?)(\.git)?$", raw)
        if m:
            return m.group(1)
    except Exception:
        pass
    return ""


def main():
    prefs = load_user_prefs()

    parser = argparse.ArgumentParser(
        description="PPTX Forge: HTML Presenter Mode"
    )
    parser.add_argument("input", help="Path to slide data JSON file")
    parser.add_argument("-o", "--output", help="Output HTML path")
    parser.add_argument("--theme", default=prefs.get("theme", "light"),
                        type=normalize_theme, choices=list(THEMES.keys()),
                        help="Color theme (default from prefs or 'light')")
    parser.add_argument("--theme-css", help="Path to a CSS file to append as a custom theme override")
    parser.add_argument("--open", action="store_true",
                        default=prefs.get("open_after_render", False),
                        help="Open in default browser after generating")
    parser.add_argument("--pdf", action="store_true",
                        help="Also export PDF via LibreOffice headless")
    parser.add_argument("--pptx", action="store_true",
                        help="Also export PPTX via LibreOffice headless")
    parser.add_argument("--icons", default=None,
                        help="Path to folder containing SVG icon files (default: skill icons/ folder)")
    parser.add_argument("--no-narrate", action="store_true",
                        help="Suppress narration data and controls (narration buttons/CC/voice picker hidden)")
    parser.add_argument("--voice", default="",
                        help="edge-tts voice name for embedded narration (default: deck narrator or en-US-GuyNeural)")
    parser.add_argument("--audio-manifest", type=Path, help="Verified local Chatterbox narration.json with Heart/Michael tracks")
    parser.add_argument("--narration-voice", choices=["heart", "michael"], help="Initial embedded voice (both remain selectable)")
    parser.add_argument("--browser-tts", action="store_true",
                        help="Force browser Web Speech API instead of embedded neural audio")
    args = parser.parse_args()

    input_path = Path(args.input)
    if not input_path.exists():
        print(f"ERROR: Input file not found: {input_path}")
        sys.exit(1)

    deck = json.loads(input_path.read_text(encoding="utf-8"))
    deck_meta = deck.get("meta", {})
    deck_title = deck_meta.get("title") or deck.get("title") or input_path.stem or "Presentation"
    deck_storage_fingerprint = hashlib.sha1(str(input_path.resolve()).encode("utf-8")).hexdigest()[:12]
    deck_storage_key = f"pptx-forge-notes::{deck_title}::{deck_storage_fingerprint}"

    # Auto-discover GitHub remote if site not explicitly set in the deck
    if not deck.get("site"):
        _gh = _discover_github_remote(input_path.parent)
        if _gh:
            deck["site"] = _gh

    # Apply prefs as defaults for any slide that doesn't set brand/badge explicitly
    for slide in deck.get("slides", []):
        if slide.get("layout") == "title":
            if "brand" not in slide and prefs.get("default_brand"):
                slide["brand"] = prefs["default_brand"]
            if "badge_color" not in slide and prefs.get("default_badge_color"):
                slide["badge_color"] = prefs["default_badge_color"]
            if "badge_text_color" not in slide and prefs.get("default_badge_text_color"):
                slide["badge_text_color"] = prefs["default_badge_text_color"]

    theme_name = normalize_theme(deck_meta.get("theme", args.theme))
    theme = dict(THEMES.get(theme_name, THEMES["light"]))
    theme["_theme_name"] = theme_name

    for key in theme:
        if key in deck_meta:
            theme[key] = deck_meta[key]

    if args.theme_css:
        theme_css_path = Path(args.theme_css)
        if not theme_css_path.exists():
            print(f"ERROR: --theme-css file not found: {theme_css_path}")
            sys.exit(1)
        existing_css = theme.get("css_overrides", "")
        theme["css_overrides"] = f"{existing_css}\n{theme_css_path.read_text(encoding='utf-8')}"

    output_name = args.output or deck_meta.get("filename", input_path.stem + ".html").replace(".pptx", ".html")
    if not output_name.endswith(".html"):
        output_name = output_name.rsplit(".", 1)[0] + ".html"
    output_path = Path(output_name) if Path(output_name).is_absolute() else (Path.cwd() / output_name) if args.output else OUTPUT_DIR / output_name

    # Load icons: skill built-ins → shared logos (.assets/logos/) → project-local → --icons flag
    if args.icons:
        icons = _load_icons(Path(args.icons))
        _THEME_TINTABLE_ICONS.clear()
        _LOGO_ICON_NAMES.clear()
    else:
        builtin_icons = _load_icons(ICONS_DIR)                    # 1. skill built-in SVGs
        shared_logos = {**_load_brand_icons(), **_load_icons(SHARED_LOGOS_DIR)}              # 2. shared logos at repo root
        icons = dict(builtin_icons)
        _THEME_TINTABLE_ICONS.clear()
        _THEME_TINTABLE_ICONS.update(builtin_icons.keys())
        _LOGO_ICON_NAMES.clear()
        _LOGO_ICON_NAMES.update(shared_logos.keys())
        icons.update(shared_logos)                                # 2. shared logos at repo root
        icons.update(_load_icons(input_path.parent / "icons"))    # 3. project-local icons/ next to JSON

    print(f"PPTX Forge — HTML Presenter")
    print(f"  Input:  {input_path}")
    print(f"  Output: {output_path}")
    print(f"  Theme:  {theme_name}")
    print(f"  Slides: {len(deck.get('slides', []))}")
    if icons:
        print(f"  Icons:  {len(icons)} loaded ({', '.join(sorted(icons.keys()))})")
        if not args.icons:
            if SHARED_LOGOS_DIR.exists():
                shared_count = len(list(SHARED_LOGOS_DIR.glob("*.svg")))
                if shared_count:
                    print(f"          ({shared_count} from shared .assets/logos/)")

    # ── Narration: resolve mode, voice, generate embedded audio ────────────
    narrate = not args.no_narrate
    narration_mode = "browser"
    audio_sources = None
    audio_voices = {}; default_audio_voice = ""; narration_pause = 0.6
    if args.audio_manifest and (args.no_narrate or args.browser_tts):
        parser.error("--audio-manifest cannot be combined with --no-narrate or --browser-tts")
    if narrate and args.audio_manifest:
        from narration_assets import load_manifest
        audio_voices, default_audio_voice, narration_pause = load_manifest(args.audio_manifest, deck.get("slides", []))
        if args.narration_voice:
            if args.narration_voice not in audio_voices: parser.error("Requested voice is not in the manifest")
            default_audio_voice = args.narration_voice
        audio_sources = audio_voices[default_audio_voice]["sources"]
        narration_mode = "audio"
        print("  Narration: local Chatterbox, " + ", ".join(audio_voices))
    elif narrate:
        narration_mode = _resolve_html_narration_mode(deck, force_browser_tts=args.browser_tts)
        narration_voice = _resolve_narration_voice(deck, cli_voice=args.voice)
        if narration_voice.startswith("chatterbox:"):
            parser.error("Local Chatterbox requires --audio-manifest. Generate narration with scripts/narrate_deck.py first.")
        if narration_mode == "audio":
            print(f"  Narration: embedded neural audio ({narration_voice})")
            print(f"  Generating audio...")
            audio_sources = _generate_embedded_audio_sources(
                deck.get("slides", []), narration_voice, narrate
            )
            audio_count = sum(1 for s in audio_sources if s)
            print(f"  Audio: {audio_count} slide(s) with embedded MP3")
        else:
            print(f"  Narration: browser Web Speech API")
    else:
        print(f"  Narration: disabled")

    html = build_html(deck, theme, icons=icons, narrate=narrate,
                      narration_mode=narration_mode,
                      audio_narration_sources=audio_sources,
                      audio_narration_voices=audio_voices, default_audio_voice=default_audio_voice,
                      narration_pause=narration_pause,
                      json_dir=input_path.parent,
                      deck_storage_key=deck_storage_key)
    from scene import strip_unused_libraries
    html = strip_unused_libraries(html, deck)
    html = sanitize_cdn_script_guards(html)
    assert_cdn_script_guards(html)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(html, encoding="utf-8")

    size = output_path.stat().st_size
    print(f"\n  Done: {output_path}")
    print(f"  Size: {size:,} bytes")
    print(f"  Open in any browser — no server needed")

    if args.open:
        import webbrowser
        webbrowser.open(str(output_path.resolve()))

    # PDF export via Playwright (Chromium — perfect CSS rendering)
    if args.pdf:
        print()
        # Build a print-oriented HTML: same content but one slide per page, no nav JS
        print(f"  Generating print-optimized HTML...")
        print_html = sanitize_cdn_script_guards(build_print_html(deck, theme))
        assert_cdn_script_guards(print_html)
        print_path = output_path.with_suffix(".print.html")
        print_path.write_text(print_html, encoding="utf-8")
        print(f"  Print HTML: {print_path} ({print_path.stat().st_size:,} bytes)")

        pdf_path = output_path.with_suffix(".pdf")
        export_pdf_with_playwright(print_path, pdf_path)

        try:
            print_path.unlink()
        except OSError:
            pass

    # PPTX export via LibreOffice (PDF → PPTX)
    if args.pptx:
        print()
        print(f"  Generating print-optimized HTML for LibreOffice...")
        print_html = sanitize_cdn_script_guards(build_print_html(deck, theme))
        assert_cdn_script_guards(print_html)
        print_path = output_path.with_suffix(".print.html")
        print_path.write_text(print_html, encoding="utf-8")
        print(f"  Print HTML: {print_path} ({print_path.stat().st_size:,} bytes)")

        pptx_path = output_path.with_suffix(".pptx")
        export_with_libreoffice(print_path, "pptx", pptx_path)

        try:
            print_path.unlink()
        except OSError:
            pass

    return output_path


if __name__ == "__main__":
    main()
