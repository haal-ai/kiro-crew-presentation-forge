"""
render_pptx — Native python-pptx renderer
==========================================
Converts a JSON presentation deck (same format as render_html.py) into an
editable PPTX file.

Architecture:
  deck.json  →  build_pptx()  →  python-pptx Presentation  →  .pptx

Slide chrome (titles, bullets, tables, shapes) is native OOXML so humans can
edit in PowerPoint. Mermaid diagrams, ECharts, and SVG icons are rasterized
with Playwright into picture shapes (the only faithful way to carry those
graphics into PPTX) — not whole-slide screenshots.

Usage:
    python render_pptx.py slides.json
    python render_pptx.py slides.json -o my_deck.pptx
    python render_pptx.py slides.json --theme dark
"""

import argparse
import math
import asyncio
import json
import re
import sys
import io
import tempfile
import zipfile
from pathlib import Path
from portable_assets import custom_theme, normalize_theme

from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from PIL import Image
from pptx.enum.text import PP_ALIGN
from pptx.enum.dml import MSO_THEME_COLOR as _MTC
from pptx.enum.chart import XL_CHART_TYPE
from pptx.enum.shapes import MSO_CONNECTOR
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.oxml.ns import qn
from lxml import etree

# Same-folder import whether run as `python render_pptx.py` or via path bootstrap
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pptx_visuals import (  # noqa: E402
    image_ref_to_png_buf,
    render_echarts_to_png,
    render_mermaid_to_png,
    resolve_icon_path,
    shutdown_visuals,
    svg_path_to_png,
    try_native_category_chart,
)
import pptx_layouts as L  # noqa: E402  native graphical layouts (cards, icons, badges …)
import pptx_motion as M  # noqa: E402  transitions + entrance animations
import pptx_theme  # noqa: E402  real PowerPoint theme built from the deck theme

# Directory of the input JSON — used to resolve relative image paths
_JSON_DIR: Path = Path(".")


def _fit_picture(slide, png_buf: io.BytesIO, box_x, box_y, box_w, box_h):
    """Place a PNG inside a box, preserving aspect ratio and centering."""
    png_buf.seek(0)
    img = Image.open(png_buf)
    iw, ih = img.size
    if iw <= 0 or ih <= 0:
        return None
    box_x, box_y, box_w, box_h = int(box_x), int(box_y), int(box_w), int(box_h)
    scale = min(box_w / iw, box_h / ih)
    pw, ph = int(iw * scale), int(ih * scale)
    px = box_x + (box_w - pw) // 2
    py = box_y + (box_h - ph) // 2
    png_buf.seek(0)
    return slide.shapes.add_picture(png_buf, px, py, pw, ph)

# Maps theme-slot names to PPTX MSO_THEME_COLOR values.
# "text": None is intentional — primary body text must NOT have an explicit
# colour so PowerPoint inherits TEXT_1 (dk1) from the Office theme automatically.
# This is the only way theme-switching works correctly.
_TC_MAP = {
    "text":       None,          # TEXT_1 — NO explicit color, inherits from Office theme
    "subheading": _MTC.TEXT_2,       # tx2 — semantic TEXT_2, adapts with clrMap on design change
    "heading":    _MTC.ACCENT_1,     # ACCENT_1 — card titles, highlighted labels
    "accent":     _MTC.ACCENT_1,     # ACCENT_1 — decorative bars, primary accent
    "accent2":    _MTC.ACCENT_2,     # ACCENT_2 — secondary accent
    "accent3":    _MTC.ACCENT_3,
    "accent4":    _MTC.ACCENT_4,
    "accent5":    _MTC.ACCENT_5,
    "accent6":    _MTC.ACCENT_6,
    "bg":         _MTC.BACKGROUND_1, # bg1 — semantic BACKGROUND_1, adapts with clrMap
    "white":      _MTC.BACKGROUND_1, # bg1 — semantic BACKGROUND_1, adapts with clrMap
}

# Force UTF-8 on Windows
if sys.stdout.encoding != "utf-8":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

SCRIPT_DIR = Path(__file__).parent
OUTPUT_DIR = SCRIPT_DIR / "output"

# Slide dimensions: widescreen 13.333 × 7.5 inches
SW = Inches(13.333)
SH = Inches(7.5)
MARGIN = Inches(0.55)
CONTENT_TOP = Inches(1.4)
CONTENT_H = SH - CONTENT_TOP - MARGIN

# ── Themes ────────────────────────────────────────────────────────────────────

THEMES = {'default': {'bg': 'ffffff',
             'text': '1a1a2e',
             'heading': '0078d4',
             'subheading': '333333',
             'accent': '0078d4',
             'accent2': '00b4d8',
             'mermaid_line_color': '666666',
             'mermaid_node_bg': 'f0f6ff',
             'mermaid_text': '1a1a2e'},
 'dark': {'bg': '0f172a',
          'text': 'f1f5f9',
          'heading': '38bdf8',
          'subheading': '94a3b8',
          'accent': '38bdf8',
          'accent2': '818cf8',
          'mermaid_line_color': '94a3b8',
          'mermaid_node_bg': '1e293b',
          'mermaid_text': 'f1f5f9'},
 'light': {'bg': 'f8fafc',
           'text': '0f172a',
           'heading': '1d4ed8',
           'subheading': '475569',
           'accent': '1d4ed8',
           'accent2': '7c3aed',
           'mermaid_line_color': '475569',
           'mermaid_node_bg': 'e8f0fe',
           'mermaid_text': '0f172a'},
 'high-contrast': {'bg': '000000',
                   'text': 'ffffff',
                   'heading': 'ffff00',
                   'subheading': 'ffffff',
                   'accent': 'ffff00',
                   'accent2': '00ffff',
                   'mermaid_line_color': 'ffff00',
                   'mermaid_node_bg': '111111',
                   'mermaid_text': 'ffffff'},
 'warm': {'bg': 'fffbf0',
          'text': '2d2d2d',
          'heading': 'e65100',
          'subheading': '4e342e',
          'accent': 'e65100',
          'accent2': 'ff8f00',
          'mermaid_line_color': '4e342e',
          'mermaid_node_bg': 'fff3e0',
          'mermaid_text': '2d2d2d'},
 'corporate': {'bg': 'f5f5f5',
               'text': '212121',
               'heading': '1565c0',
               'subheading': '37474f',
               'accent': '1565c0',
               'accent2': '0277bd',
               'mermaid_line_color': '37474f',
               'mermaid_node_bg': 'e3f2fd',
               'mermaid_text': '212121'}}
THEMES["custom"] = dict(THEMES["light"])
THEMES["custom"].update(custom_theme().get('pptx', {}))

# ── Helper functions ──────────────────────────────────────────────────────────

def _rgb(hex_str: str) -> RGBColor:
    h = hex_str.lstrip("#")
    return RGBColor(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _strip_html(text: str) -> str:
    """Remove HTML tags and decode common entities."""
    text = re.sub(r"<[^>]+>", "", str(text))
    text = (text.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
            .replace("&nbsp;", " ").replace("&#39;", "'").replace("&quot;", '"')
            .replace("&#8594;", "→").replace("&#8595;", "↓").replace("&#10077;", "\u201c"))
    return text.strip()


def _decode_entities(text: str) -> str:
    """Decode HTML entities without stripping tags."""
    return (text.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
            .replace("&nbsp;", " ").replace("&#39;", "'").replace("&quot;", '"')
            .replace("&#8594;", "→").replace("&#8595;", "↓").replace("&#10077;", "\u201c"))


def _parse_html_segments(html_text: str) -> list:
    """Parse an HTML string into plain-text and hyperlink segments.

    Returns a list of:
      ('text', str)           — plain text segment
      ('link', str, str)      — (display_text, url)
    """
    segments = []
    last = 0
    for m in re.finditer(r'<a\s[^>]*href=[\'"]([^\'"]+)[\'"][^>]*>(.*?)</a>',
                         html_text, re.IGNORECASE | re.DOTALL):
        if m.start() > last:
            plain = _decode_entities(re.sub(r"<[^>]+>", "", html_text[last:m.start()]))
            if plain.strip():
                segments.append(("text", plain))
        link_text = _decode_entities(re.sub(r"<[^>]+>", "", m.group(2)))
        segments.append(("link", link_text, m.group(1)))
        last = m.end()
    if last < len(html_text):
        plain = _decode_entities(re.sub(r"<[^>]+>", "", html_text[last:]))
        if plain.strip():
            segments.append(("text", plain))
    return segments


def _add_hyperlink_to_run(run, url: str, slide_part) -> None:
    """Attach a clickable external hyperlink to a python-pptx run."""
    rId = slide_part.relate_to(url, RT.HYPERLINK, is_external=True)
    rPr = run._r.get_or_add_rPr()
    hl = etree.SubElement(rPr, qn("a:hlinkClick"))
    hl.set(qn("r:id"), rId)


def _add_caption_textbox(slide, x, y, w, h, html_text, font_size=14,
                          italic=False, color="subheading", align=PP_ALIGN.LEFT):
    """Add a textbox that renders <a href> tags as real clickable hyperlinks."""
    txBox = slide.shapes.add_textbox(int(x), int(y), int(w), int(h))
    tf = txBox.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.alignment = align

    segments = _parse_html_segments(str(html_text))
    if not segments:
        segments = [("text", _strip_html(html_text))]

    for seg in segments:
        run = p.add_run()
        run.font.size = Pt(font_size)
        run.font.italic = italic
        if seg[0] == "link":
            run.text = seg[1]
            run.font.underline = True
            # Use accent color for links so they stand out
            run.font.color.theme_color = _TC_MAP.get("accent") or _MTC.ACCENT_1
            _add_hyperlink_to_run(run, seg[2], slide.part)
        else:
            run.text = seg[1]
            if color in _TC_MAP:
                tc = _TC_MAP[color]
                if tc is not None:
                    run.font.color.theme_color = tc
            else:
                run.font.color.rgb = _rgb(color)
    return txBox


def _add_textbox(slide, x, y, w, h, text, font_size=18, bold=False, color="000000",
                 align=PP_ALIGN.LEFT, italic=False):
    txBox = slide.shapes.add_textbox(int(x), int(y), int(w), int(h))
    tf = txBox.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.alignment = align
    run = p.add_run()
    run.text = _strip_html(text)
    run.font.size = Pt(font_size)
    run.font.bold = bold
    run.font.italic = italic
    if color in _TC_MAP:
        tc = _TC_MAP[color]
        if tc is not None:            # None means "no color" — inherits TEXT_1
            run.font.color.theme_color = tc
    else:
        run.font.color.rgb = _rgb(color)
    return txBox


def _add_para(tf, text, font_size=16, bold=False, color="000000",
              align=PP_ALIGN.LEFT, italic=False, space_before=0):
    p = tf.add_paragraph()
    p.alignment = align
    if space_before:
        p.space_before = Pt(space_before)
    run = p.add_run()
    run.text = _strip_html(text)
    run.font.size = Pt(font_size)
    run.font.bold = bold
    run.font.italic = italic
    if color in _TC_MAP:
        tc = _TC_MAP[color]
        if tc is not None:            # None means "no color" — inherits TEXT_1
            run.font.color.theme_color = tc
    else:
        run.font.color.rgb = _rgb(color)
    return p


def _add_rect(slide, x, y, w, h, fill_hex):
    shape = slide.shapes.add_shape(1, int(x), int(y), int(w), int(h))
    shape.fill.solid()
    tc = _TC_MAP.get(fill_hex)
    if tc is not None:
        shape.fill.fore_color.theme_color = tc
    else:
        shape.fill.fore_color.rgb = _rgb(fill_hex)
    shape.line.fill.background()
    return shape


def _slide_bg(slide, theme):
    pass  # Background comes from the generated PowerPoint theme (pptx_theme): bg1 = deck bg


def _slide_header(slide, title, theme, subtitle=None):
    """Title in the real title placeholder + the accent bar (shared with pptx_layouts)."""
    L.slide_header(slide, title, subtitle)


def _slide_num(slide, num, theme):
    L.slide_num(slide, num)


def _narration(slide, text):
    if text:
        tf = slide.notes_slide.notes_text_frame
        tf.text = _strip_html(text)


ICONS_DIR = SCRIPT_DIR.parent / "icons"

# ---------------------------------------------------------------------------
# Auto-icon selection — keyword-to-icon scoring map
# Each icon maps to a list of keywords to match against the slide text.
# Layout-based defaults are applied as a tiebreaker.
# ---------------------------------------------------------------------------
_ICON_KEYWORDS: dict[str, list[str]] = {
    "agent":              ["agent", "autonomous", "agentic", "automate", "loop"],
    "llm":                ["llm", "language model", "model", "gpt", "claude", "reasoning", "inference", "token"],
    "logic":              ["workflow", "process", "engine", "runtime", "logic", "json-rpc", "protocol"],
    "human":              ["user", "developer", "person", "human", "practitioner", "programmer"],
    "users":              ["team", "group", "organization", "people", "colleagues", "orchestrat"],
    "document":           ["document", "file", "report", "spec", "documentation", "article", "content"],
    "data-code-doc":      ["code", "data", "script", "snippet", "sdk", "library", "api", "codebase"],
    "ai-assitance":       ["assistance", "assistant", "chat", "suggestion", "prompt", "copilot chat"],
    "coder":              ["ide", "vs code", "editor", "coding", "write code", "implement", "vscode"],
    "terminal":           ["terminal", "cli", "tui", "command line", "shell", "gh copilot", "bash"],
    "cloud-connection":   ["cloud", "remote", "infrastructure", "server", "azure", "github infra", "saas"],
    "build":              ["build", "compile", "ci", "pipeline", "deploy", "construct", "package"],
    "bug-defect":         ["bug", "defect", "error", "fix", "review comment", "issue", "flaw", "security"],
    "human-idea":         ["insight", "key insight", "idea", "understand", "concept", "the key", "think"],
    "human-explore":      ["explore", "research", "discover", "browse", "investigate", "find"],
    "human-hierarchy":    ["hierarchy", "structure", "organization", "orchestration", "manage", "multi-agent"],
    "human-relation":     ["collaborate", "interact", "relation", "partner", "integrate", "handoff"],
    "meeting":            ["meeting", "review", "discuss", "share", "presentation", "demo", "talk"],
    "metric":             ["metric", "stats", "statistics", "number", "measure", "count", "scale", "kpi"],
    "performance":        ["performance", "speed", "fast", "efficient", "benchmark", "latency", "throughput"],
    "progression":        ["step", "phase", "roadmap", "progress", "stage", "sequence", "journey"],
    "success":            ["success", "result", "outcome", "complete", "done", "achieve", "win", "impact"],
    "world":              ["platform", "ecosystem", "global", "industry", "landscape", "world", "overview", "architecture"],
    "todo-list":          ["todo", "task", "backlog", "checklist", "action item", "assign", "ticket"],
    "improvment":         ["improve", "enhance", "better", "upgrade", "optimiz", "refactor", "evolve"],
    "support":            ["support", "help", "assist", "service", "enable", "empower"],
    "details":            ["detail", "specification", "deep dive", "technical", "how it works", "under the hood"],
    "relation":           ["connect", "link", "dependency", "interop", "bridge", "integration"],
    "block-arrow":        ["flow", "direction", "forward", "transition", "next step", "from", "to"],
    "human-idea":         ["insight", "key", "idea", "understand", "concept"],
    "progression":        ["step by step", "progression", "incremental", "iterative"],
    "metric":             ["stat", "count", "number", "scale", "growth", "×", "%"],
    "world":              ["ecosystem", "landscape", "overview", "surface", "platform", "github copilot"],
}

# Layout-based default icon (used when keyword scoring produces no clear winner)
_LAYOUT_DEFAULT_ICON: dict[str, str] = {
    "title":        "world",
    "section":      "block-arrow",
    "agenda":       "todo-list",
    "stats":        "metric",
    "quote":        "human-idea",
    "step_by_step": "progression",
    "timeline":     "progression",
    "checklist":    "todo-list",
    "key_points":   "details",
    "explain_split":"details",
    "two_column":   "relation",
    "comparison":   "human-idea",
    "bullets":      "document",
    "code_snippet": "data-code-doc",
    "person_grid":  "users",
    "diagram":      "logic",
    "cycle":        "logic",
    "flow":         "block-arrow",
    "column_flow":  "human-hierarchy",
    "icon_grid":    None,   # already visual — skip
    "icon_flow":    None,
}

# Layouts that are already fully visual — never add a background watermark
_NO_WATERMARK_LAYOUTS = {"icon_grid", "icon_flow", "diagram", "person_grid"}


def _auto_select_icon(slide_data: dict) -> str | None:
    """
    Score all available SVG icons against the slide's text content using
    keyword matching.  Returns the icon name with the highest score,
    or the layout default if scoring is tied/empty, or None for visual layouts.

    The slide JSON is never modified — the result is used only at render time.
    """
    layout = slide_data.get("layout", "")
    if layout in _NO_WATERMARK_LAYOUTS:
        return None

    # Collect all text from the slide dict (titles, bullets, body text …)
    def _gather_text(obj) -> str:
        if isinstance(obj, str):
            return obj.lower()
        if isinstance(obj, list):
            return " ".join(_gather_text(v) for v in obj)
        if isinstance(obj, dict):
            return " ".join(_gather_text(v) for v in obj.values())
        return ""

    text = _gather_text(slide_data)

    # Score each icon
    scores: dict[str, int] = {}
    for icon, keywords in _ICON_KEYWORDS.items():
        # Only score icons that actually exist in the icons directory
        if not (ICONS_DIR / f"{icon}.svg").exists():
            continue
        score = sum(1 for kw in keywords if kw in text)
        if score > 0:
            scores[icon] = score

    if scores:
        return max(scores, key=lambda k: scores[k])

    # Fall back to layout default
    default = _LAYOUT_DEFAULT_ICON.get(layout)
    if default and (ICONS_DIR / f"{default}.svg").exists():
        return default

    return None


def _place_icon_watermark(slide, icon_name: str, opacity: float = 0.07) -> None:
    """
    Render an SVG icon at large size with reduced opacity and place it centered
    behind all other content on the slide.  The icon acts as a subtle visual cue.
    opacity: 0.0–1.0 (0.07 = 7%, barely visible but adds visual texture)
    """
    svg_path = ICONS_DIR / f"{icon_name}.svg"
    if not svg_path.exists():
        # Try case-insensitive match
        matches = list(ICONS_DIR.glob(f"{icon_name}*.svg"))
        if not matches:
            return
        svg_path = matches[0]

    try:
        # Transparent raster so watermarks work on dark and light slides
        buf = svg_path_to_png(svg_path, size_px=720, bg="transparent")
        if buf is None:
            return
        img = Image.open(buf).convert("RGBA")
        r, g, b, a = img.split()
        a = a.point(lambda x: int(x * opacity))
        img = Image.merge("RGBA", (r, g, b, a))
        out = io.BytesIO()
        img.save(out, format="PNG")
        out.seek(0)

        icon_h = SH * 0.62
        icon_w = icon_h
        x = (SW - icon_w) / 2
        y = (SH - icon_h) / 2
        pic = slide.shapes.add_picture(out, int(x), int(y), int(icon_w), int(icon_h))
        sp_tree = slide.shapes._spTree
        sp_tree.remove(pic._element)
        sp_tree.insert(2, pic._element)
    except Exception as e:
        print(f"  [watermark] skipped {icon_name}: {e}", file=sys.stderr)


# ── Layout renderers ──────────────────────────────────────────────────────────

def _layout_title(slide, s, num, t, prs):
    _slide_bg(slide, t)
    _add_rect(slide, 0, 0, SW, Inches(0.1), "accent")
    _add_rect(slide, 0, SH - Inches(0.1), SW, Inches(0.1), "accent2")
    badge = s.get("badge", "")
    if badge:
        _add_textbox(slide, MARGIN, Inches(1.9), SW - 2 * MARGIN, Inches(0.45),
                     badge, font_size=17, bold=True,
                     color=s.get("badge_text_color", "accent"), align=PP_ALIGN.CENTER)
    _add_textbox(slide, MARGIN, Inches(2.5), SW - 2 * MARGIN, Inches(1.5),
                 s.get("title", ""), font_size=42, bold=True,
                 color="text", align=PP_ALIGN.CENTER)
    sub = s.get("subtitle", "")
    if sub:
        _add_textbox(slide, MARGIN, Inches(4.15), SW - 2 * MARGIN, Inches(0.85),
                     sub, font_size=24, color="subheading", align=PP_ALIGN.CENTER)
    _slide_num(slide, num, t)


def _layout_section(slide, s, num, t, prs):
    bg = slide.background
    bg.fill.solid()
    bg.fill.fore_color.theme_color = _MTC.ACCENT_1
    _add_textbox(slide, MARGIN, Inches(2.7), SW - 2 * MARGIN, Inches(1.6),
                 s.get("title", ""), font_size=42, bold=True,
                 color="white", align=PP_ALIGN.CENTER)
    sub = s.get("subtitle", "")
    if sub:
        _add_textbox(slide, MARGIN, Inches(4.5), SW - 2 * MARGIN, Inches(0.8),
                     sub, font_size=24, color="white", align=PP_ALIGN.CENTER)
    _slide_num(slide, num, t)


def _layout_bullets(slide, s, num, t, prs):
    _slide_bg(slide, t)
    _slide_header(slide, s.get("title", ""), t)
    raw = s.get("bullets", [])
    items_text = []
    for b in raw:
        items_text.append(b.get("text", "") if isinstance(b, dict) else str(b))
    txBox = slide.shapes.add_textbox(MARGIN, CONTENT_TOP, SW - 2 * MARGIN, CONTENT_H)
    tf = txBox.text_frame
    tf.word_wrap = True
    first = True
    for item in items_text:
        p = tf.paragraphs[0] if first else tf.add_paragraph()
        first = False
        p.space_before = Pt(6)
        run = p.add_run()
        run.text = "• " + _strip_html(item)
        run.font.size = Pt(20)
    callout = s.get("callout", "")
    if callout:
        _add_textbox(slide, MARGIN, SH - Inches(1.3), SW - 2 * MARGIN, Inches(0.8),
                     callout, font_size=16, italic=True, color="subheading")
    _slide_num(slide, num, t)


def _layout_two_column(slide, s, num, t, prs):
    _slide_bg(slide, t)
    _slide_header(slide, s.get("title", ""), t)
    col_w = (SW - 3 * MARGIN) // 2

    def _render_col(col, x):
        y = CONTENT_TOP
        if col.get("title"):
            _add_textbox(slide, int(x), int(y), int(col_w), Inches(0.45),
                         col["title"], font_size=22, bold=True, color="heading")
            y = int(y + Inches(0.5))
        if col.get("text"):
            _add_textbox(slide, int(x), int(y), int(col_w), Inches(0.9),
                         col["text"], font_size=17, color="text")
            y = int(y + Inches(0.95))
        bullets = col.get("bullets") or col.get("points") or []
        if bullets:
            txBox = slide.shapes.add_textbox(int(x), int(y), int(col_w),
                                             int(CONTENT_TOP + CONTENT_H - y - Inches(0.1)))
            tf = txBox.text_frame
            tf.word_wrap = True
            first = True
            for b in bullets:
                p = tf.paragraphs[0] if first else tf.add_paragraph()
                first = False
                p.space_before = Pt(4)
                run = p.add_run()
                run.text = "• " + _strip_html(str(b))
                run.font.size = Pt(17)
            # Estimate used height for mermaid below
            y = int(y + min(Inches(0.38) * len(bullets) + Inches(0.2),
                            CONTENT_TOP + CONTENT_H - y - Inches(1.2)))
        mm = col.get("mermaid", "")
        if mm:
            remain_h = int(CONTENT_TOP + CONTENT_H - y)
            if remain_h > int(Inches(1.2)):
                png = render_mermaid_to_png(mm, t, width=1100, height=800)
                if png is not None:
                    _fit_picture(slide, png, int(x), int(y), int(col_w), remain_h)

    _render_col(s.get("left", {}), MARGIN)
    _render_col(s.get("right", {}), MARGIN + col_w + MARGIN)
    _slide_num(slide, num, t)


def _layout_comparison(slide, s, num, t, prs):
    _slide_bg(slide, t)
    _slide_header(slide, s.get("title", ""), t)
    col_w = (SW - 3 * MARGIN) // 2

    def _render_side(items, title, x, icon, color):
        _add_textbox(slide, int(x), CONTENT_TOP, int(col_w), Inches(0.55),
                     title, font_size=22, bold=True, color=color)
        txBox = slide.shapes.add_textbox(int(x), int(CONTENT_TOP + Inches(0.65)),
                                         int(col_w), int(CONTENT_H - Inches(0.65)))
        tf = txBox.text_frame
        tf.word_wrap = True
        first = True
        for item in items:
            p = tf.paragraphs[0] if first else tf.add_paragraph()
            first = False
            p.space_before = Pt(6)
            run = p.add_run()
            run.text = icon + " " + _strip_html(str(item))
            run.font.size = Pt(18)

    _render_side(s.get("pros", []), s.get("left_title", "Pros"), MARGIN, "✓", "22c55e")
    _render_side(s.get("cons", []), s.get("right_title", "Cons"),
                 MARGIN + col_w + MARGIN, "✗", "ef4444")
    _slide_num(slide, num, t)


def _layout_diagram(slide, s, num, t, prs):
    """Mermaid → PNG picture + optional editable side text."""
    _slide_bg(slide, t)
    _slide_header(slide, s.get("title", ""), t)
    code = s.get("mermaid", "")
    side = s.get("side_text", "")
    has_side = bool(str(side).strip())

    if has_side:
        diagram_x = MARGIN
        diagram_w = SW - 2 * MARGIN - Inches(4.2)
        side_x = int(SW - MARGIN - Inches(4.0))
        _add_textbox(slide, side_x, CONTENT_TOP, Inches(4.0), CONTENT_H,
                     side, font_size=17, color="text")
    else:
        diagram_x = MARGIN
        diagram_w = SW - 2 * MARGIN

    # High-res raster so Mermaid edges/labels stay crisp when scaled into the slide
    png = render_mermaid_to_png(code, t, width=1920, height=1080) if code else None
    if png is not None:
        _fit_picture(slide, png, diagram_x, CONTENT_TOP, diagram_w, CONTENT_H)
    elif code:
        _add_textbox(slide, diagram_x, CONTENT_TOP, diagram_w, Inches(0.4),
                     "Diagram could not be rendered — Mermaid source below.",
                     font_size=13, italic=True, color="subheading")
        _add_textbox(slide, diagram_x, int(CONTENT_TOP + Inches(0.45)),
                     diagram_w, int(CONTENT_H - Inches(0.45)),
                     code, font_size=12, color="subheading")
    _slide_num(slide, num, t)


def _layout_canvas(slide, s, num, t, prs):
    """Freeform canvas with %-positioned cards and connectors (editable shapes)."""
    _slide_bg(slide, t)
    _slide_header(slide, s.get("title", ""), t, subtitle=s.get("subtitle"))

    items = s.get("items", [])
    connectors = s.get("connectors", [])
    # Content area in EMU
    origin_x = int(MARGIN)
    origin_y = int(CONTENT_TOP)
    area_w = int(SW - 2 * MARGIN)
    area_h = int(CONTENT_H - Inches(0.35))  # leave room for caption

    def _box(item):
        x = origin_x + int(float(item.get("x", 0)) / 100.0 * area_w)
        y = origin_y + int(float(item.get("y", 0)) / 100.0 * area_h)
        w = max(int(float(item.get("w", 12)) / 100.0 * area_w), int(Inches(0.8)))
        h = max(int(float(item.get("h", 12)) / 100.0 * area_h), int(Inches(0.6)))
        return x, y, w, h

    centers = {}
    for item in items:
        iid = item.get("id") or item.get("label") or str(id(item))
        x, y, w, h = _box(item)
        centers[iid] = (x + w // 2, y + h // 2)
        style = (item.get("style") or "card").lower()
        if style == "outline":
            shape = slide.shapes.add_shape(1, x, y, w, h)  # rectangle
            shape.fill.background()
            shape.line.color.theme_color = _MTC.ACCENT_1
            shape.line.width = Pt(1.5)
        else:
            fill = "accent" if style == "accent" else "accent2"
            # soft card: light fill via theme accent tint
            shape = slide.shapes.add_shape(5, x, y, w, h)  # rounded rect
            shape.fill.solid()
            shape.fill.fore_color.theme_color = _TC_MAP.get(fill) or _MTC.ACCENT_1
            try:
                shape.fill.fore_color.brightness = 0.85
            except Exception:
                pass
            shape.line.fill.background()
            try:
                shape.adjustments[0] = 0.08
            except Exception:
                pass

        label = item.get("label") or item.get("title") or ""
        note = item.get("note") or item.get("sublabel") or ""
        body = item.get("body") or item.get("text") or ""
        text_top = y + int(Inches(0.08))
        icon_file = item.get("icon_file", "")
        emoji = item.get("icon", "")
        if icon_file:
            asset = resolve_icon_path(icon_file)
            if asset is not None:
                bg = "#" + str(t.get("bg", "ffffff")).lstrip("#")
                if asset.suffix.lower() == ".svg":
                    png = svg_path_to_png(asset, size_px=128, bg=bg)
                else:
                    png = image_ref_to_png_buf(str(asset), None)
                if png is not None:
                    icon_h = min(int(Inches(0.55)), max(h // 3, int(Inches(0.35))))
                    _fit_picture(slide, png, x + int(Inches(0.1)), text_top,
                                 w - int(Inches(0.2)), icon_h)
                    text_top += icon_h + int(Inches(0.05))
        elif emoji and len(str(emoji)) <= 4:
            _add_textbox(slide, x, text_top, w, int(Inches(0.4)),
                         str(emoji), font_size=18, align=PP_ALIGN.CENTER)
            text_top += int(Inches(0.4))

        bits = []
        if label:
            bits.append(label)
        if note:
            bits.append(note)
        if body:
            bits.append(body)
        if bits:
            tx = slide.shapes.add_textbox(x + int(Inches(0.08)), text_top,
                                          w - int(Inches(0.16)),
                                          y + h - text_top - int(Inches(0.06)))
            tf = tx.text_frame
            tf.word_wrap = True
            tf.auto_size = None
            first = True
            for bi, bit in enumerate(bits):
                p = tf.paragraphs[0] if first else tf.add_paragraph()
                first = False
                p.alignment = PP_ALIGN.CENTER
                run = p.add_run()
                run.text = _strip_html(str(bit))
                run.font.size = Pt(14 if bi == 0 else 11)
                run.font.bold = bi == 0
                if bi == 0:
                    run.font.color.theme_color = _MTC.DARK_1
                else:
                    run.font.color.theme_color = _MTC.TEXT_2

    # Connectors between centers
    for conn in connectors:
        a = centers.get(conn.get("from"))
        b = centers.get(conn.get("to"))
        if not a or not b:
            continue
        try:
            line = slide.shapes.add_connector(
                MSO_CONNECTOR.STRAIGHT, a[0], a[1], b[0], b[1]
            )
            line.line.color.theme_color = _MTC.ACCENT_1
            line.line.width = Pt(1.25)
            if (conn.get("style") or "").lower() == "dashed":
                line.line.dash_style = 3  # dash
        except Exception:
            pass

    caption = s.get("caption", "")
    if caption:
        _add_caption_textbox(slide, MARGIN, int(CONTENT_TOP + CONTENT_H - Inches(0.05)),
                             SW - 2 * MARGIN, Inches(0.35),
                             caption, font_size=12, italic=True, color="subheading",
                             align=PP_ALIGN.CENTER)
    _slide_num(slide, num, t)


def _layout_table(slide, s, num, t, prs):
    _slide_bg(slide, t)
    _slide_header(slide, s.get("title", ""), t)
    headers = s.get("headers", [])
    rows = s.get("rows", [])
    if not headers and not rows:
        _slide_num(slide, num, t)
        return
    n_cols = max(len(headers), max((len(r) for r in rows), default=0))
    n_rows = len(rows) + (1 if headers else 0)
    if n_cols == 0 or n_rows == 0:
        _slide_num(slide, num, t)
        return
    tbl_w = SW - 2 * MARGIN
    # Scale row height and font to fit all rows within the content area
    max_row_h = int(Inches(0.52))
    row_h = min(int(CONTENT_H // n_rows), max_row_h)
    tbl_h = row_h * n_rows
    # Clamp to available height
    if tbl_h > int(CONTENT_H):
        tbl_h = int(CONTENT_H)
        row_h = tbl_h // n_rows
    # Scale font: 14pt baseline, shrink when rows > 6
    body_font = max(9, 14 - max(0, n_rows - 6))
    header_font = max(10, body_font + 1)
    tbl = slide.shapes.add_table(n_rows, n_cols, int(MARGIN), int(CONTENT_TOP),
                                 int(tbl_w), int(tbl_h)).table
    # Proportional column widths: first col 22%, last col 20%, middle cols share rest
    if n_cols >= 3:
        first_w = int(tbl_w * 0.22)
        last_w = int(tbl_w * 0.20)
        mid_w = int((tbl_w - first_w - last_w) // (n_cols - 2))
        col_widths = [first_w] + [mid_w] * (n_cols - 2) + [last_w]
    else:
        col_widths = [int(tbl_w // n_cols)] * n_cols
    for c in range(n_cols):
        tbl.columns[c].width = col_widths[c]
    if headers:
        for c, h in enumerate(headers[:n_cols]):
            cell = tbl.cell(0, c)
            cell.text = _strip_html(str(h))
            cell.fill.solid()
            cell.fill.fore_color.theme_color = _MTC.ACCENT_1
            para = cell.text_frame.paragraphs[0]
            para.alignment = PP_ALIGN.CENTER
            run = para.runs[0] if para.runs else para.add_run()
            run.font.bold = True
            run.font.size = Pt(header_font)
            run.font.color.theme_color = _MTC.BACKGROUND_1
        row_offset = 1
    else:
        row_offset = 0
    is_dark = t["bg"] not in ("ffffff", "f5f5f5", "f0f4f8", "fffbf0")
    for ri, row in enumerate(rows):
        for ci, cell_val in enumerate(row[:n_cols]):
            cell = tbl.cell(ri + row_offset, ci)
            cell.text = _strip_html(str(cell_val))
            cell.text_frame.word_wrap = True
            if ri % 2 == 0:
                cell.fill.solid()
                cell.fill.fore_color.theme_color = _MTC.LIGHT_2
            else:
                cell.fill.background()
            para = cell.text_frame.paragraphs[0]
            run = para.runs[0] if para.runs else para.add_run()
            run.font.size = Pt(body_font)
    _slide_num(slide, num, t)


def _layout_timeline(slide, s, num, t, prs):
    _slide_bg(slide, t)
    _slide_header(slide, s.get("title", ""), t)
    phases = s.get("phases", [])
    colors_hex = ["accent", "accent2", "accent3", "accent4", "accent5"]
    n = len(phases)
    if n == 0:
        _slide_num(slide, num, t)
        return
    col_w = (SW - 2 * MARGIN) // n
    for i, ph in enumerate(phases):
        color = colors_hex[i % len(colors_hex)]
        x = MARGIN + i * col_w
        _add_rect(slide, int(x + Inches(0.08)), CONTENT_TOP,
                  int(col_w - Inches(0.16)), Inches(0.07), color)
        _add_textbox(slide, int(x + Inches(0.08)), int(CONTENT_TOP + Inches(0.12)),
                     int(col_w - Inches(0.16)), Inches(0.55),
                     ph.get("name", ""), font_size=17, bold=True, color=color)
        time_str = ph.get("time", "")
        if time_str:
            _add_textbox(slide, int(x + Inches(0.08)), int(CONTENT_TOP + Inches(0.72)),
                         int(col_w - Inches(0.16)), Inches(0.38),
                         time_str, font_size=13, color="subheading")
        txBox = slide.shapes.add_textbox(int(x + Inches(0.08)),
                                         int(CONTENT_TOP + Inches(1.15)),
                                         int(col_w - Inches(0.16)),
                                         int(CONTENT_H - Inches(1.15)))
        tf = txBox.text_frame
        tf.word_wrap = True
        first = True
        for item in ph.get("items", []):
            p = tf.paragraphs[0] if first else tf.add_paragraph()
            first = False
            p.space_before = Pt(4)
            run = p.add_run()
            run.text = "• " + _strip_html(str(item))
            run.font.size = Pt(14)
    _slide_num(slide, num, t)


def _layout_quote(slide, s, num, t, prs):
    _slide_bg(slide, t)
    _add_textbox(slide, MARGIN, Inches(1.5), SW - 2 * MARGIN, Inches(1.0),
                 "\u201c", font_size=80, bold=True, color="accent",
                 align=PP_ALIGN.CENTER)
    _add_textbox(slide, MARGIN, Inches(2.5), SW - 2 * MARGIN, Inches(2.8),
                 s.get("text", ""), font_size=32, italic=True,
                 color="text", align=PP_ALIGN.CENTER)
    attr = s.get("attribution", "")
    if attr:
        _add_textbox(slide, MARGIN, Inches(5.5), SW - 2 * MARGIN, Inches(0.6),
                     "\u2014 " + attr, font_size=20, color="subheading",
                     align=PP_ALIGN.CENTER)
    _slide_num(slide, num, t)


def _layout_key_points(slide, s, num, t, prs):
    _slide_bg(slide, t)
    _slide_header(slide, s.get("title", ""), t)
    points = s.get("points", [])
    n = len(points)
    if n == 0:
        _slide_num(slide, num, t)
        return
    cols = min(n, 3)
    rows = (n + cols - 1) // cols
    cell_w = (SW - 2 * MARGIN) / cols
    cell_h = CONTENT_H / rows
    for i, pt in enumerate(points):
        col = i % cols
        row = i // cols
        x = MARGIN + col * cell_w
        y = CONTENT_TOP + row * cell_h
        _add_rect(slide, int(x), int(y + Inches(0.1)),
                  Inches(0.06), int(cell_h - Inches(0.2)), "accent")
        title_txt = pt.get("title", "")
        icon_txt = pt.get("icon", "")
        body_txt = pt.get("text", pt.get("body", ""))
        tb_x = int(x + Inches(0.18))
        tb_w = int(cell_w - Inches(0.28))
        if title_txt:
            display = (icon_txt + "  " if icon_txt else "") + title_txt
            _add_textbox(slide, tb_x, int(y + Inches(0.12)), tb_w, Inches(0.65),
                         display, font_size=15, bold=True, color="heading")
        if body_txt:
            _add_textbox(slide, tb_x, int(y + Inches(0.82)), tb_w,
                         int(cell_h - Inches(0.95)),
                         body_txt, font_size=13, color="text")
    _slide_num(slide, num, t)


def _layout_explain_split(slide, s, num, t, prs):
    _slide_bg(slide, t)
    _slide_header(slide, s.get("title", ""), t)
    points = s.get("points", [])
    n = len(points)
    if n == 0:
        _slide_num(slide, num, t)
        return
    row_h = CONTENT_H / n
    label_w = Inches(3.6)
    body_w = SW - 2 * MARGIN - label_w - Inches(0.25)
    # Scale fonts down when many items to avoid title wrapping
    label_fs = 17 if n <= 4 else (15 if n <= 5 else (14 if n <= 6 else 12))
    body_fs  = 15 if n <= 4 else (13 if n <= 5 else (12 if n <= 6 else 11))
    colors_hex = ["accent", "accent2"]
    for i, pt in enumerate(points):
        y = CONTENT_TOP + i * row_h
        color = colors_hex[i % 2]
        icon = pt.get("icon", "")
        title = pt.get("title", "")
        body = pt.get("body", pt.get("text", ""))
        _add_rect(slide, int(MARGIN), int(y + Inches(0.06)),
                  Inches(0.055), int(row_h - Inches(0.12)), color)
        label = (icon + "  " if icon and not icon.startswith("<") else "") + title
        _add_textbox(slide, int(MARGIN + Inches(0.12)), int(y + Inches(0.1)),
                     int(label_w - Inches(0.15)), int(row_h - Inches(0.2)),
                     label, font_size=label_fs, bold=True, color="heading")
        _add_textbox(slide, int(MARGIN + label_w + Inches(0.25)),
                     int(y + Inches(0.1)),
                     int(body_w), int(row_h - Inches(0.2)),
                     body, font_size=body_fs, color="text")
        if i < n - 1:
            line_color = "2a2e40" if t["bg"] not in ("ffffff", "f5f5f5", "f0f4f8") else "dddddd"
            _add_rect(slide, int(MARGIN), int(y + row_h - Inches(0.015)),
                      int(SW - 2 * MARGIN), Inches(0.015), line_color)
    caption = s.get("caption", "")
    if caption:
        _add_caption_textbox(slide, MARGIN, int(CONTENT_TOP + CONTENT_H + Inches(0.05)),
                             SW - 2 * MARGIN, Inches(0.4),
                             caption, font_size=14, italic=True, color="subheading")
    _slide_num(slide, num, t)


def _layout_agenda(slide, s, num, t, prs):
    _slide_bg(slide, t)
    _slide_header(slide, s.get("title", ""), t)
    items = s.get("items", [])
    two_col = s.get("two_col", len(items) > 5)
    n = len(items)
    colors_hex = ["accent", "accent2"]
    if two_col:
        col_w = (SW - 3 * MARGIN) // 2
        mid = (n + 1) // 2
        cols_items = [items[:mid], items[mid:]]
        item_h = CONTENT_H / max(mid, n - mid) if n > 0 else CONTENT_H
    else:
        col_w = SW - 2 * MARGIN
        cols_items = [items]
        item_h = CONTENT_H / n if n > 0 else CONTENT_H
    for ci, col_items in enumerate(cols_items):
        x = MARGIN + ci * (col_w + MARGIN)
        offset = sum(len(c) for c in cols_items[:ci])
        for li, item in enumerate(col_items):
            idx = offset + li
            color = colors_hex[idx % 2]
            y = CONTENT_TOP + li * item_h
            _add_rect(slide, int(x), int(y + Inches(0.06)),
                      Inches(0.055), int(item_h - Inches(0.12)), color)
            _add_textbox(slide, int(x + Inches(0.12)), int(y + item_h / 2 - Inches(0.25)),
                         Inches(0.48), Inches(0.5),
                         f"{idx + 1:02d}", font_size=17, bold=True,
                         color=color, align=PP_ALIGN.CENTER)
            label = item.get("label", "")
            sub = item.get("sublabel", "")
            text = label + ("  " + sub if sub else "")
            _add_textbox(slide, int(x + Inches(0.7)), int(y + Inches(0.1)),
                         int(col_w - Inches(0.75)), int(item_h - Inches(0.2)),
                         text, font_size=18, bold=True, color="text")
    _slide_num(slide, num, t)


def _layout_stats(slide, s, num, t, prs):
    _slide_bg(slide, t)
    _slide_header(slide, s.get("title", ""), t)
    items = s.get("items", [])
    n = len(items)
    if n == 0:
        _slide_num(slide, num, t)
        return
    cols = n  # no cap — all items shown; font scales down
    col_w = (SW - 2 * MARGIN) / cols
    # Scale fonts to fit column width
    if n <= 3:
        num_fs, lbl_fs, sub_fs = 64, 20, 14
    elif n == 4:
        num_fs, lbl_fs, sub_fs = 52, 18, 13
    elif n == 5:
        num_fs, lbl_fs, sub_fs = 42, 15, 12
    else:
        num_fs, lbl_fs, sub_fs = 34, 13, 11
    colors_hex = ["accent", "accent2"]
    y_center = SH // 2
    for i, it in enumerate(items):
        color = colors_hex[i % 2]
        x = MARGIN + i * col_w
        _add_textbox(slide, int(x), int(y_center - Inches(0.85)), int(col_w),
                     Inches(1.2), str(it.get("value", "")),
                     font_size=num_fs, bold=True, color=color, align=PP_ALIGN.CENTER)
        _add_textbox(slide, int(x), int(y_center + Inches(0.45)), int(col_w),
                     Inches(0.6), str(it.get("label", "")),
                     font_size=lbl_fs, bold=True, color="text", align=PP_ALIGN.CENTER)
        sub = str(it.get("sublabel", ""))
        if sub:
            _add_textbox(slide, int(x), int(y_center + Inches(1.1)), int(col_w),
                         Inches(0.6), sub,
                         font_size=sub_fs, color="subheading", align=PP_ALIGN.CENTER)
    _slide_num(slide, num, t)


def _layout_step_by_step(slide, s, num, t, prs):
    _slide_bg(slide, t)
    _slide_header(slide, s.get("title", ""), t)
    steps = s.get("steps", [])
    two_col = s.get("two_col", False)
    colors_hex = ["accent", "accent2"]
    n = len(steps)
    if n == 0:
        _slide_num(slide, num, t)
        return
    if two_col:
        mid = (n + 1) // 2
        cols_steps = [steps[:mid], steps[mid:]]
        col_w = (SW - 3 * MARGIN) // 2
        step_h = CONTENT_H / max(mid, n - mid)
    else:
        cols_steps = [steps]
        col_w = SW - 2 * MARGIN
        step_h = CONTENT_H / n
    for ci, col_steps in enumerate(cols_steps):
        x = MARGIN + ci * (col_w + MARGIN)
        offset = sum(len(c) for c in cols_steps[:ci])
        for si, step in enumerate(col_steps):
            idx = offset + si
            color = colors_hex[idx % 2]
            y = CONTENT_TOP + si * step_h
            _add_rect(slide, int(x), int(y + Inches(0.07)),
                      Inches(0.36), Inches(0.36), color)
            _add_textbox(slide, int(x + Inches(0.02)), int(y + Inches(0.07)),
                         Inches(0.32), Inches(0.36),
                         str(idx + 1), font_size=14, bold=True,
                         color="white", align=PP_ALIGN.CENTER)
            icon = step.get("icon", "")
            title = step.get("title", "")
            body = step.get("body", "") or step.get("text", "")
            title_display = (icon + "  " if icon else "") + title
            _add_textbox(slide, int(x + Inches(0.46)), int(y + Inches(0.07)),
                         int(col_w - Inches(0.52)), Inches(0.38),
                         title_display, font_size=16, bold=True, color="heading")
            if body:
                _add_textbox(slide, int(x + Inches(0.46)), int(y + Inches(0.48)),
                             int(col_w - Inches(0.52)), int(step_h - Inches(0.55)),
                             body, font_size=13, color="text")
    _slide_num(slide, num, t)


def _layout_code_snippet(slide, s, num, t, prs):
    _slide_bg(slide, t)
    _slide_header(slide, s.get("title", ""), t)
    lang = s.get("lang", "")
    caption = s.get("caption", "")
    code_top = int(CONTENT_TOP + (Inches(0.35) if lang else 0))
    code_h = int(CONTENT_H - (Inches(0.35) if lang else 0) - (Inches(0.45) if caption else 0))
    # Code blocks always use a dark VS-Code-style background with explicit white
    # text so the result is legible regardless of the slide/Office theme.
    CODE_BG  = "1e1e1e"  # VS Code dark background
    LANG_BG  = "2d2d2d"  # slightly lighter for the language bar
    CODE_FG  = _rgb("d4d4d4")  # VS Code default text colour
    LANG_FG  = _rgb("9cdcfe")  # VS Code blue for language label
    if lang:
        _add_rect(slide, int(MARGIN), int(CONTENT_TOP), int(SW - 2 * MARGIN), int(Inches(0.35)), LANG_BG)
        txL = slide.shapes.add_textbox(int(MARGIN + Inches(0.15)), int(CONTENT_TOP + Inches(0.04)),
                                       Inches(4), Inches(0.28))
        tfL = txL.text_frame
        rL = tfL.paragraphs[0].add_run()
        rL.text = lang
        rL.font.size = Pt(12)
        rL.font.color.rgb = LANG_FG
    _add_rect(slide, int(MARGIN), code_top, int(SW - 2 * MARGIN), code_h, CODE_BG)
    txBox = slide.shapes.add_textbox(int(MARGIN + Inches(0.2)), int(code_top + Inches(0.15)),
                                     int(SW - 2 * MARGIN - Inches(0.4)),
                                     int(code_h - Inches(0.3)))
    tf = txBox.text_frame
    tf.word_wrap = False
    p = tf.paragraphs[0]
    run = p.add_run()
    run.text = _strip_html(s.get("code", ""))
    run.font.size = Pt(13)
    run.font.color.rgb = CODE_FG
    if caption:
        _add_caption_textbox(slide, MARGIN, int(CONTENT_TOP + CONTENT_H - Inches(0.4)),
                             SW - 2 * MARGIN, Inches(0.38),
                             caption, font_size=13, italic=True, color="subheading")
    _slide_num(slide, num, t)


def _layout_checklist(slide, s, num, t, prs):
    _slide_bg(slide, t)
    _slide_header(slide, s.get("title", ""), t)
    items = s.get("items", [])
    two_col = s.get("two_col", False)
    STATUS = {"done": ("✓", "22c55e"), "fail": ("✗", "ef4444"),
              "warn": ("⚠", "f59e0b"), "todo": ("○", "subheading")}
    n = len(items)
    if n == 0:
        _slide_num(slide, num, t)
        return
    if two_col:
        mid = (n + 1) // 2
        cols_items = [items[:mid], items[mid:]]
        col_w = (SW - 3 * MARGIN) // 2
        row_h = CONTENT_H / max(mid, n - mid)
    else:
        cols_items = [items]
        col_w = SW - 2 * MARGIN
        row_h = CONTENT_H / n
    for ci, col_items in enumerate(cols_items):
        x = MARGIN + ci * (col_w + MARGIN)
        for li, it in enumerate(col_items):
            y = CONTENT_TOP + li * row_h
            sym, color = STATUS.get(it.get("status", "todo"), STATUS["todo"])
            _add_textbox(slide, int(x), int(y + Inches(0.08)), Inches(0.44),
                         int(row_h - Inches(0.1)),
                         sym, font_size=19, bold=True, color=color,
                         align=PP_ALIGN.CENTER)
            label = it.get("label", "")
            detail = it.get("detail", "")
            text = label + ("  " + detail if detail else "")
            _add_textbox(slide, int(x + Inches(0.5)), int(y + Inches(0.08)),
                         int(col_w - Inches(0.55)), int(row_h - Inches(0.1)),
                         text, font_size=16, color="text")
    _slide_num(slide, num, t)


def _layout_image_text(slide, s, num, t, prs):
    """Split layout: visual (Mermaid or image) + editable text column."""
    _slide_bg(slide, t)
    _slide_header(slide, s.get("title", ""), t)
    image_side = (s.get("image_side") or "left").lower()
    col_gap = Inches(0.35)
    col_w = (SW - 2 * MARGIN - col_gap) // 2
    left_x = MARGIN
    right_x = MARGIN + col_w + col_gap
    vis_x = left_x if image_side != "right" else right_x
    text_x = right_x if image_side != "right" else left_x

    # Visual column
    mermaid = s.get("mermaid", "")
    image_ref = s.get("image", "")
    placed = False
    if mermaid:
        png = render_mermaid_to_png(mermaid, t, width=1400, height=1000)
        if png is not None:
            _fit_picture(slide, png, vis_x, CONTENT_TOP, col_w, CONTENT_H)
            placed = True
    if not placed and image_ref:
        png = image_ref_to_png_buf(image_ref, _JSON_DIR)
        if png is not None:
            _fit_picture(slide, png, vis_x, CONTENT_TOP, col_w, CONTENT_H)
            placed = True
    if not placed:
        _add_textbox(slide, vis_x, CONTENT_TOP, col_w, Inches(0.5),
                     "[visual unavailable]", font_size=14, italic=True,
                     color="subheading", align=PP_ALIGN.CENTER)

    # Text column
    y = CONTENT_TOP
    sub = s.get("subtitle", "")
    if sub:
        _add_textbox(slide, text_x, int(y), col_w, Inches(0.55),
                     sub, font_size=22, bold=True, color="heading")
        y = int(y + Inches(0.6))
    body = s.get("body", "")
    if body:
        _add_textbox(slide, text_x, int(y), col_w, Inches(1.4),
                     body, font_size=17, color="text")
        y = int(y + Inches(1.45))
    bullets = s.get("bullets", [])
    if bullets:
        txBox = slide.shapes.add_textbox(text_x, int(y), col_w,
                                         int(CONTENT_TOP + CONTENT_H - y))
        tf = txBox.text_frame
        tf.word_wrap = True
        first = True
        for b in bullets:
            p = tf.paragraphs[0] if first else tf.add_paragraph()
            first = False
            p.space_before = Pt(5)
            run = p.add_run()
            run.text = "• " + _strip_html(str(b))
            run.font.size = Pt(17)
    _slide_num(slide, num, t)


def _layout_journey(slide, s, num, t, prs):
    """PPTX fallback: render journey slides as a flow of progressive stages."""
    adapted_steps = []
    for idx, item in enumerate(s.get("items", [])):
        label = item.get("label") or item.get("title") or item.get("name") or f"Stage {idx + 1}"
        bullets = []
        for value in (item.get("stage"), item.get("sublabel"), item.get("text"), item.get("body")):
            if value:
                bullets.append(str(value))
        adapted_steps.append({"label": label, "bullets": bullets[:2]})

    adapted = {
        "title": s.get("title", ""),
        "steps": adapted_steps,
        "body": s.get("caption") or s.get("subtitle", ""),
    }
    _layout_flow(slide, adapted, num, t, prs)


def _layout_progression(slide, s, num, t, prs):
    """PPTX fallback: render progression slides as a clean flow with a takeaway."""
    adapted_steps = []
    for idx, item in enumerate(s.get("items", [])):
        label = item.get("label") or item.get("title") or item.get("name") or f"Stage {idx + 1}"
        bullets = []
        for value in (item.get("stage"), item.get("sublabel"), item.get("text"), item.get("body")):
            if value:
                bullets.append(str(value))

        adapted_steps.append({"label": label, "bullets": bullets[:2]})

    adapted = {
        "title": s.get("title", ""),
        "steps": adapted_steps,
        "body": s.get("takeaway") or s.get("body") or s.get("caption") or s.get("subtitle", ""),
    }
    _layout_flow(slide, adapted, num, t, prs)


def _layout_person_grid(slide, s, num, t, prs):
    _slide_bg(slide, t)
    _slide_header(slide, s.get("title", ""), t)
    people = s.get("people", [])
    n = len(people)
    if n == 0:
        _slide_num(slide, num, t)
        return
    cols = s.get("cols", min(n, 4))
    rows = (n + cols - 1) // cols
    cell_w = (SW - 2 * MARGIN) / cols
    cell_h = CONTENT_H / rows
    for i, p in enumerate(people):
        col = i % cols
        row = i // cols
        x = MARGIN + col * cell_w
        y = CONTENT_TOP + row * cell_h
        name = p.get("name", "")
        initials = "".join(w[0].upper() for w in name.split()[:2]) if name else "?"
        bx = int(x + cell_w / 2 - Inches(0.44))
        _add_rect(slide, bx, int(y + Inches(0.1)), Inches(0.88), Inches(0.88), "accent")
        _add_textbox(slide, bx, int(y + Inches(0.1)), Inches(0.88), Inches(0.88),
                     initials, font_size=21, bold=True, color="white",
                     align=PP_ALIGN.CENTER)
        _add_textbox(slide, int(x + Inches(0.1)), int(y + Inches(1.08)),
                     int(cell_w - Inches(0.2)), Inches(0.44),
                     name, font_size=15, bold=True, color="text",
                     align=PP_ALIGN.CENTER)
        _add_textbox(slide, int(x + Inches(0.1)), int(y + Inches(1.56)),
                     int(cell_w - Inches(0.2)), Inches(0.34),
                     p.get("role", ""), font_size=12, color="accent",
                     align=PP_ALIGN.CENTER)
        detail = p.get("detail", "")
        if detail:
            _add_textbox(slide, int(x + Inches(0.1)), int(y + Inches(1.95)),
                         int(cell_w - Inches(0.2)), Inches(0.34),
                         detail, font_size=11, italic=True, color="subheading",
                         align=PP_ALIGN.CENTER)
    _slide_num(slide, num, t)


def _layout_icon_flow(slide, s, num, t, prs):
    """Render icon_flow rows as a two-row grid of labeled boxes (SVGs not supported in PPTX)."""
    _slide_bg(slide, t)
    _slide_header(slide, s.get("title", ""), t)
    rows_data = s.get("rows", [])
    if not rows_data:
        _slide_num(slide, num, t)
        return
    n_rows = len(rows_data)
    row_h = CONTENT_H / n_rows
    for ri, row in enumerate(rows_data):
        items = row.get("items", [])
        arrows = row.get("arrows", [])
        n_items = len(items)
        # Build interleaved list: item, arrow, item, arrow, item
        all_parts = []
        for ii, item in enumerate(items):
            all_parts.append(("item", item))
            if ii < len(arrows):
                all_parts.append(("arrow", arrows[ii]))
        n_parts = len(all_parts)
        part_w = (SW - 2 * MARGIN) / n_parts if n_parts else SW - 2 * MARGIN
        y = CONTENT_TOP + ri * row_h
        for pi, (kind, data) in enumerate(all_parts):
            x = MARGIN + pi * part_w
            if kind == "item":
                _add_rect(slide, int(x + Inches(0.05)), int(y + Inches(0.1)),
                          int(part_w - Inches(0.1)), int(row_h - Inches(0.25)),
                          "accent" if ri == 0 else "accent2")
                _add_textbox(slide, int(x + Inches(0.1)), int(y + Inches(0.2)),
                             int(part_w - Inches(0.2)), Inches(0.45),
                             data.get("label", ""),
                             font_size=18, bold=True, color="white",
                             align=PP_ALIGN.CENTER)
                sub = data.get("sublabel", "")
                if sub:
                    _add_textbox(slide, int(x + Inches(0.1)), int(y + Inches(0.68)),
                                 int(part_w - Inches(0.2)), Inches(0.35),
                                 sub, font_size=13, color="white",
                                 align=PP_ALIGN.CENTER)
            else:  # arrow
                _add_textbox(slide, int(x), int(y + Inches(0.3)),
                             int(part_w), Inches(0.4),
                             f"→ {data}",
                             font_size=13, color="subheading",
                             align=PP_ALIGN.CENTER)
    caption = s.get("caption", "")
    if caption:
        _add_caption_textbox(slide, MARGIN, int(CONTENT_TOP + CONTENT_H + Inches(0.05)),
                             SW - 2 * MARGIN, Inches(0.4),
                             caption, font_size=13, italic=True, color="subheading",
                             align=PP_ALIGN.CENTER)
    _slide_num(slide, num, t)


def _layout_icon_grid(slide, s, num, t, prs):
    """Grid of SVG/PNG icons (rasterized) + editable labels."""
    _slide_bg(slide, t)
    _slide_header(slide, s.get("title", ""), t, subtitle=s.get("subtitle"))
    items = s.get("items", [])
    n = len(items)
    if n == 0:
        _slide_num(slide, num, t)
        return
    cols = int(s.get("cols") or min(n, 4))
    rows = (n + cols - 1) // cols
    cell_w = (SW - 2 * MARGIN) / cols
    # Leave a little air under the header and above caption
    grid_top = CONTENT_TOP + Inches(0.1)
    grid_h = CONTENT_H - Inches(0.45)
    cell_h = grid_h / rows
    icon_size = int(s.get("icon_size") or 88)
    bg = "#" + str(t.get("bg", "ffffff")).lstrip("#")
    for i, it in enumerate(items):
        col = i % cols
        row = i // cols
        x = MARGIN + col * cell_w
        y = grid_top + row * cell_h
        icon_file = it.get("icon_file") or ""
        icon_box_h = int(Inches(max(0.85, min(1.35, icon_size / 72))))
        # Vertically bias icon toward the upper half of the cell
        icon_y = int(y + max(Inches(0.15), (cell_h - Inches(1.8)) / 3))
        asset = resolve_icon_path(icon_file) if icon_file else None
        if asset is not None:
            if asset.suffix.lower() == ".svg":
                png = svg_path_to_png(asset, size_px=max(160, icon_size * 2), bg=bg)
            else:
                png = image_ref_to_png_buf(str(asset), None)
            if png is not None:
                _fit_picture(slide, png,
                             int(x + Inches(0.2)), icon_y,
                             int(cell_w - Inches(0.4)), icon_box_h)
        elif it.get("icon") and len(str(it.get("icon"))) <= 4:
            _add_textbox(slide, int(x), icon_y, int(cell_w), icon_box_h,
                         str(it.get("icon")), font_size=32, align=PP_ALIGN.CENTER)
        label_y = icon_y + icon_box_h + int(Inches(0.18))
        _add_textbox(slide, int(x + Inches(0.1)), label_y,
                     int(cell_w - Inches(0.2)), Inches(0.4),
                     it.get("label", ""), font_size=16, bold=True, color="text",
                     align=PP_ALIGN.CENTER)
        sub = ""
        if it.get("text"):
            sub = it["text"]
        elif it.get("sublabels"):
            sub = it["sublabels"][0] if isinstance(it["sublabels"], list) else str(it["sublabels"])
        elif it.get("sublabel"):
            sub = it["sublabel"]
        if sub:
            _add_textbox(slide, int(x + Inches(0.1)),
                         label_y + int(Inches(0.4)),
                         int(cell_w - Inches(0.2)), Inches(0.55),
                         sub, font_size=12, color="subheading", align=PP_ALIGN.CENTER)
    caption = s.get("caption", "")
    if caption:
        _add_caption_textbox(slide, MARGIN, int(SH - Inches(0.55)),
                             SW - 2 * MARGIN, Inches(0.35),
                             caption, font_size=12, italic=True, color="subheading",
                             align=PP_ALIGN.CENTER)
    _slide_num(slide, num, t)


def _layout_chart(slide, s, num, t, prs):
    """Native python-pptx chart when possible; else ECharts → PNG picture."""
    _slide_bg(slide, t)
    _slide_header(slide, s.get("title", ""), t)
    option = s.get("echarts_option") or {}
    caption = s.get("caption", "")
    chart_top = CONTENT_TOP
    chart_h = CONTENT_H - (Inches(0.4) if caption else Inches(0))

    native = try_native_category_chart(option)
    placed = False
    if native is not None:
        kind, chart_data = native
        try:
            xl_type = {
                "bar": XL_CHART_TYPE.COLUMN_CLUSTERED,
                "line": XL_CHART_TYPE.LINE_MARKERS,
                "pie": XL_CHART_TYPE.PIE,
            }[kind]
            slide.shapes.add_chart(
                xl_type, MARGIN, chart_top, SW - 2 * MARGIN, chart_h, chart_data
            )
            placed = True
        except Exception as exc:
            print(f"  [chart] native chart failed, falling back to raster: {exc}",
                  file=sys.stderr)

    if not placed:
        # Prefer explicit chart_type hint inside option for echarts
        if s.get("chart_type") and "series" in option:
            for ser in option.get("series") or []:
                if isinstance(ser, dict) and not ser.get("type"):
                    ser["type"] = s["chart_type"]
        png = render_echarts_to_png(option, t, width=1600, height=900)
        if png is not None:
            _fit_picture(slide, png, MARGIN, chart_top, SW - 2 * MARGIN, chart_h)
            placed = True

    if not placed:
        _add_textbox(slide, MARGIN, CONTENT_TOP, SW - 2 * MARGIN, Inches(0.5),
                     "Chart could not be rendered.",
                     font_size=14, italic=True, color="subheading")

    if caption:
        _add_caption_textbox(slide, MARGIN, int(CONTENT_TOP + CONTENT_H - Inches(0.05)),
                             SW - 2 * MARGIN, Inches(0.35),
                             caption, font_size=12, italic=True, color="subheading",
                             align=PP_ALIGN.CENTER)
    _slide_num(slide, num, t)


def _layout_cycle(slide, s, num, t, prs):
    """SmartArt-style cycle: 3–8 ovals arranged in a ring with rotated arrow shapes."""
    from pptx.enum.text import MSO_ANCHOR

    _ACCENT_COLORS = [
        _MTC.ACCENT_1, _MTC.ACCENT_2, _MTC.ACCENT_3,
        _MTC.ACCENT_4, _MTC.ACCENT_5, _MTC.ACCENT_6,
    ]

    _slide_bg(slide, t)
    _slide_header(slide, s.get("title", ""), t)

    steps = s.get("steps", [])
    n = len(steps)
    if n < 2:
        _slide_num(slide, num, t)
        return
    n = min(n, 8)
    steps = steps[:n]
    arrow_labels = s.get("arrow_labels", [])

    # ── Body text (optional right-hand panel) ────────────────────────────────
    body_text = s.get("body", s.get("message", "")).strip()
    has_body  = bool(body_text)

    # ── Geometry (all values in inches, converted to EMU at draw time) ────────
    SW_IN = 13.333
    SH_IN = 7.5
    M_IN  = 0.55          # margin
    CT_IN = 1.60          # content top (below header)
    CH_IN = SH_IN - CT_IN - M_IN   # ≈ 5.35"

    if has_body:
        # Ring occupies left 55 %; text panel occupies right 42 %
        ring_area_w = SW_IN * 0.55
        cx_in = ring_area_w / 2
    else:
        cx_in = SW_IN / 2                       # centred
    cy_in = CT_IN + CH_IN / 2                   # ≈ 4.28"

    avail_r = min(cx_in - M_IN - 0.9, CH_IN / 2 - 0.35)
    max_ring = avail_r
    ring_r   = max_ring * max(0.72, 1.0 - (n - 3) * 0.025)
    node_r   = max(0.42, min(0.70, ring_r * 0.34 - n * 0.01))

    # ── Node positions ────────────────────────────────────────────────────────
    positions = []
    for i in range(n):
        angle = 2 * math.pi * i / n - math.pi / 2
        positions.append((
            cx_in + ring_r * math.cos(angle),
            cy_in + ring_r * math.sin(angle),
        ))

    # ── Arrows (drawn first so circles appear on top) ─────────────────────────
    ARR_H = 0.16   # arrow shape height in inches
    for i in range(n):
        x1, y1 = positions[i]
        x2, y2 = positions[(i + 1) % n]
        dx, dy = x2 - x1, y2 - y1
        dist   = math.hypot(dx, dy)

        # Gap between circle edges
        gap = dist - 2 * node_r - 0.08
        if gap <= 0:
            continue

        # Midpoint between the two circle edge-start / edge-end points
        sx = x1 + (dx / dist) * node_r
        sy = y1 + (dy / dist) * node_r
        ex = x2 - (dx / dist) * node_r
        ey = y2 - (dy / dist) * node_r
        mx = (sx + ex) / 2
        my = (sy + ey) / 2

        angle_deg = math.degrees(math.atan2(dy, dx))

        # shape type 13 = MSO_AUTO_SHAPE_TYPE.RIGHT_ARROW
        arw = slide.shapes.add_shape(
            13,
            Inches(mx - gap / 2),
            Inches(my - ARR_H / 2),
            Inches(gap),
            Inches(ARR_H),
        )
        arw.fill.solid()
        arw.fill.fore_color.theme_color = _MTC.ACCENT_1
        arw.line.fill.background()
        arw.rotation = angle_deg

        # Optional label near arrow (textbox offset toward ring center)
        if i < len(arrow_labels) and arrow_labels[i]:
            perp = 0.25   # offset distance in inches
            tcx, tcy = cx_in - mx, cy_in - my
            tc_len = math.hypot(tcx, tcy)
            if tc_len > 0:
                ox, oy = tcx / tc_len * perp, tcy / tc_len * perp
            else:
                ox, oy = 0.0, -perp
            _add_textbox(
                slide,
                Inches(mx + ox - 0.55),
                Inches(my + oy - 0.18),
                Inches(1.1),
                Inches(0.36),
                str(arrow_labels[i]),
                font_size=10,
                color="accent2",
                align=PP_ALIGN.CENTER,
            )

    # ── Oval nodes (drawn last — on top) ──────────────────────────────────────
    label_pt = max(9, min(15, int(node_r * 18)))
    body_pt  = max(8, min(12, int(node_r * 13)))

    for i, (step, (x, y)) in enumerate(zip(steps, positions)):
        d = node_r * 2
        oval = slide.shapes.add_shape(
            9,                          # MSO_AUTO_SHAPE_TYPE.OVAL
            Inches(x - node_r),
            Inches(y - node_r),
            Inches(d),
            Inches(d),
        )
        oval.fill.solid()
        oval.fill.fore_color.theme_color = _ACCENT_COLORS[i % 6]
        oval.line.fill.background()

        tf = oval.text_frame
        tf.word_wrap = True
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE

        label = step.get("label", step.get("title", f"Step {i + 1}"))
        body  = step.get("text",  step.get("body", ""))

        p = tf.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER
        run = p.add_run()
        run.text = _strip_html(label)
        run.font.size = Pt(label_pt)
        run.font.bold = True
        run.font.color.theme_color = _MTC.LIGHT_1

        if body:
            p2 = tf.add_paragraph()
            p2.alignment = PP_ALIGN.CENTER
            p2.space_before = Pt(3)
            r2 = p2.add_run()
            r2.text = _strip_html(body)
            r2.font.size = Pt(body_pt)
            r2.font.color.theme_color = _MTC.LIGHT_1

    # ── Right-hand text panel (only when body is provided) ───────────────────
    if has_body:
        PX = SW_IN * 0.58          # panel left edge in inches
        PW = SW_IN - PX - M_IN    # panel width
        PY = CT_IN + 0.3
        PH = CH_IN - 0.3

        # Vertical accent bar
        bar = slide.shapes.add_shape(
            1,  # MSO_AUTO_SHAPE_TYPE.RECTANGLE
            Inches(PX - 0.08), Inches(PY), Inches(0.04), Inches(PH),
        )
        bar.fill.solid()
        bar.fill.fore_color.theme_color = _MTC.ACCENT_1
        bar.line.fill.background()

        # Body text — split on newlines to use bullet-style paragraphs
        txBox = slide.shapes.add_textbox(
            Inches(PX), Inches(PY), Inches(PW), Inches(PH),
        )
        tf = txBox.text_frame
        tf.word_wrap = True
        lines = [l.strip() for l in body_text.splitlines() if l.strip()]
        for idx, line in enumerate(lines):
            p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
            p.alignment = PP_ALIGN.LEFT
            if idx > 0:
                p.space_before = Pt(10)
            run = p.add_run()
            # Prefix non-first lines that look like bullet points with a dot
            run.text = _strip_html(line)
            run.font.size = Pt(18)

    _slide_num(slide, num, t)


def _layout_flow(slide, s, num, t, prs):
    """Horizontal step flow: 2–6 rounded boxes with right-arrows, optional body text below."""
    _ACCENT_COLORS = [
        _MTC.ACCENT_1, _MTC.ACCENT_2, _MTC.ACCENT_3,
        _MTC.ACCENT_4, _MTC.ACCENT_5, _MTC.ACCENT_6,
    ]

    _slide_bg(slide, t)
    _slide_header(slide, s.get("title", ""), t)

    steps = s.get("steps", [])
    n = min(max(len(steps), 0), 6)
    if n < 2:
        _slide_num(slide, num, t)
        return
    steps = steps[:n]

    body_text = s.get("body", s.get("message", "")).strip()
    has_body  = bool(body_text)

    SW_IN = 13.333
    SH_IN = 7.5
    M_IN  = 0.55
    CT_IN = 1.60
    CH_IN = SH_IN - CT_IN - M_IN   # ≈ 5.35"

    ARROW_W = 0.30
    BOX_H   = 2.6 if not has_body else 2.2

    if has_body:
        body_h   = 1.0
        box_area = CH_IN - body_h - 0.3
        box_y    = CT_IN + (box_area - BOX_H) / 2
        body_y   = CT_IN + box_area + 0.2
    else:
        box_y = CT_IN + (CH_IN - BOX_H) / 2

    avail_w = SW_IN - 2 * M_IN
    box_w   = (avail_w - (n - 1) * ARROW_W) / n

    label_pt  = max(14, min(20, int(24 - n * 1.2)))
    bullet_pt = max(11, min(15, int(18 - n * 0.8)))

    for i, step in enumerate(steps):
        bx = M_IN + i * (box_w + ARROW_W)

        # Rounded rectangle
        box = slide.shapes.add_shape(
            5,  # MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE
            Inches(bx), Inches(box_y), Inches(box_w), Inches(BOX_H),
        )
        box.fill.solid()
        box.fill.fore_color.theme_color = _ACCENT_COLORS[i % 6]
        box.line.fill.background()
        box.adjustments[0] = 0.04   # corner rounding ratio

        tf = box.text_frame
        tf.word_wrap = True
        tf.margin_left   = Inches(0.14)
        tf.margin_right  = Inches(0.10)
        tf.margin_top    = Inches(0.14)
        tf.margin_bottom = Inches(0.10)

        label   = step.get("label", step.get("title", f"Step {i + 1}"))
        bullets = step.get("bullets", [])
        if not bullets and step.get("text"):
            bullets = [step["text"]]

        p = tf.paragraphs[0]
        p.alignment = PP_ALIGN.LEFT
        run = p.add_run()
        run.text = _strip_html(label)
        run.font.size = Pt(label_pt)
        run.font.bold = True
        run.font.color.theme_color = _MTC.LIGHT_1

        for b in bullets:
            p2 = tf.add_paragraph()
            p2.alignment = PP_ALIGN.LEFT
            p2.space_before = Pt(3)
            r2 = p2.add_run()
            r2.text = "\u2022 " + _strip_html(str(b))
            r2.font.size = Pt(bullet_pt)
            r2.font.color.theme_color = _MTC.LIGHT_1

        # Arrow after box (except last)
        if i < n - 1:
            ax = bx + box_w
            ay = box_y + BOX_H / 2 - 0.14
            arw = slide.shapes.add_shape(
                13,  # RIGHT_ARROW
                Inches(ax), Inches(ay), Inches(ARROW_W), Inches(0.28),
            )
            arw.fill.solid()
            arw.fill.fore_color.theme_color = _ACCENT_COLORS[i % 6]
            arw.line.fill.background()

    # Body text below flow — full-width top bar so it reads as a slide-level note
    if has_body:
        lines = [l.strip() for l in body_text.splitlines() if l.strip()]
        # Thin top rule spanning full content width
        bar = slide.shapes.add_shape(
            1, Inches(M_IN), Inches(body_y), Inches(SW_IN - 2 * M_IN), Inches(0.04),
        )
        bar.fill.solid()
        bar.fill.fore_color.theme_color = _MTC.ACCENT_1
        bar.line.fill.background()
        txBox = slide.shapes.add_textbox(
            Inches(M_IN), Inches(body_y + 0.08),
            Inches(SW_IN - 2 * M_IN), Inches(body_h - 0.12),
        )
        tf2 = txBox.text_frame
        tf2.word_wrap = True
        for idx, line in enumerate(lines):
            p = tf2.paragraphs[0] if idx == 0 else tf2.add_paragraph()
            p.alignment = PP_ALIGN.LEFT
            if idx > 0:
                p.space_before = Pt(6)
            run = p.add_run()
            run.text = _strip_html(line)
            run.font.size = Pt(16)

    _slide_num(slide, num, t)


def _layout_column_flow(slide, s, num, t, prs):
    """2–6 side-by-side columns: coloured header box + stacked item boxes with down arrows.

    Kanban mode: set ``status`` on a column (or name the label "To Do", "WIP",
    "Blocked", "Done", "Abandoned", "Review") to get semantic, fixed RGB colours
    that don't depend on the presentation theme.

    Items can be plain strings OR dicts::

        {"text": "...", "percent": 75, "status": "blocked"}

    ``percent`` draws a thin horizontal progress bar below the item box.
    ``status`` prepends a unicode indicator to the item text.
    """
    # ── Kanban fixed-RGB palette (semantic, theme-independent) ──────────────
    _KANBAN_RGB = {
        "todo":        RGBColor(0x64, 0x74, 0x8b),
        "to do":       RGBColor(0x64, 0x74, 0x8b),
        "backlog":     RGBColor(0x64, 0x74, 0x8b),
        "wip":         RGBColor(0x3b, 0x82, 0xf6),
        "in progress": RGBColor(0x3b, 0x82, 0xf6),
        "in_progress": RGBColor(0x3b, 0x82, 0xf6),
        "doing":       RGBColor(0x3b, 0x82, 0xf6),
        "blocked":     RGBColor(0xef, 0x44, 0x44),
        "stuck":       RGBColor(0xef, 0x44, 0x44),
        "done":        RGBColor(0x22, 0xc5, 0x5e),
        "complete":    RGBColor(0x22, 0xc5, 0x5e),
        "completed":   RGBColor(0x22, 0xc5, 0x5e),
        "closed":      RGBColor(0x22, 0xc5, 0x5e),
        "abandoned":   RGBColor(0x94, 0xa3, 0xb8),
        "cancelled":   RGBColor(0x94, 0xa3, 0xb8),
        "canceled":    RGBColor(0x94, 0xa3, 0xb8),
        "dropped":     RGBColor(0x94, 0xa3, 0xb8),
        "review":      RGBColor(0xf5, 0x9e, 0x0b),
        "testing":     RGBColor(0xf5, 0x9e, 0x0b),
        "qa":          RGBColor(0xf5, 0x9e, 0x0b),
        "validation":  RGBColor(0xf5, 0x9e, 0x0b),
    }
    _ITEM_PREFIX = {
        "done": "✓ ", "completed": "✓ ", "complete": "✓ ", "closed": "✓ ",
        "blocked": "⚠ ", "stuck": "⚠ ",
        "abandoned": "✕ ", "cancelled": "✕ ", "canceled": "✕ ", "dropped": "✕ ",
        "review": "◎ ", "testing": "◎ ", "qa": "◎ ",
    }
    _ACCENT_COLORS = [
        _MTC.ACCENT_1, _MTC.ACCENT_2, _MTC.ACCENT_3,
        _MTC.ACCENT_4, _MTC.ACCENT_5, _MTC.ACCENT_6,
    ]

    def _lighten_rgb(rgb, factor=0.80):
        return RGBColor(
            int(rgb[0] + (255 - rgb[0]) * factor),
            int(rgb[1] + (255 - rgb[1]) * factor),
            int(rgb[2] + (255 - rgb[2]) * factor),
        )

    _slide_bg(slide, t)
    _slide_header(slide, s.get("title", ""), t)

    columns = s.get("columns", [])
    n = min(max(len(columns), 0), 6)
    if n < 2:
        _slide_num(slide, num, t)
        return
    columns = columns[:n]

    SW_IN = 13.333
    SH_IN = 7.5
    M_IN  = 0.55
    CT_IN = 1.60
    CH_IN = SH_IN - CT_IN - M_IN   # ≈ 5.35"

    COL_GAP  = 0.22
    avail_w  = SW_IN - 2 * M_IN - (n - 1) * COL_GAP
    col_w    = avail_w / n
    HEADER_H = 0.52
    ARROW_H  = 0.20
    BAR_H    = 0.10   # height of optional progress bar strip per item
    TOP_PAD  = 0.15

    # Detect if any item uses percent (affects slot height)
    has_percent = any(
        isinstance(item, dict) and item.get("percent") is not None
        for col in columns
        for item in col.get("items", col.get("bullets", []))
    )
    bar_slot = BAR_H if has_percent else 0.0

    max_items = max(
        len(col.get("items", col.get("bullets", [])))
        for col in columns
    )
    max_items = max(max_items, 1)
    avail_item_h = (
        CH_IN - HEADER_H - TOP_PAD
        - max_items * ARROW_H
        - max_items * bar_slot
    )
    ITEM_H = max(0.34, min(0.58, avail_item_h / max_items))
    SLOT_H = ITEM_H + bar_slot

    label_pt = max(13, min(18, int(22 - n * 1.0)))
    item_pt  = max(10, min(14, int(17 - n * 0.7)))

    for i, col in enumerate(columns):
        cx  = M_IN + i * (col_w + COL_GAP)
        cy  = CT_IN + TOP_PAD
        acc = _ACCENT_COLORS[i % 6]

        label = col.get("label", col.get("title", f"Col {i + 1}"))
        items = col.get("items", col.get("bullets", []))

        # Resolve column colour: explicit status > label match > theme accent
        explicit_status = col.get("status", "").lower().strip()
        kan_rgb = (
            _KANBAN_RGB.get(explicit_status)
            or _KANBAN_RGB.get(label.lower().strip())
        )

        # ── Header box ──────────────────────────────────────────────────────
        hdr = slide.shapes.add_shape(
            5, Inches(cx), Inches(cy), Inches(col_w), Inches(HEADER_H),
        )
        hdr.fill.solid()
        if kan_rgb:
            hdr.fill.fore_color.rgb = kan_rgb
        else:
            hdr.fill.fore_color.theme_color = acc
        hdr.line.fill.background()
        hdr.adjustments[0] = 0.04

        tf = hdr.text_frame
        tf.word_wrap = True
        tf.margin_left = tf.margin_right = Inches(0.10)
        tf.margin_top  = tf.margin_bottom = Inches(0.05)
        p = tf.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER
        run = p.add_run()
        run.text = _strip_html(label)
        run.font.size = Pt(label_pt)
        run.font.bold = True
        run.font.color.theme_color = _MTC.LIGHT_1
        # Count badge
        cnt_run = p.add_run()
        cnt_run.text = f"  {len(items)}"
        cnt_run.font.size = Pt(max(10, label_pt - 3))
        cnt_run.font.bold = False
        cnt_run.font.color.theme_color = _MTC.LIGHT_1

        curr_y = cy + HEADER_H

        for raw_item in items:
            # Normalise item
            if isinstance(raw_item, dict):
                item_text   = raw_item.get("text", str(raw_item))
                percent     = raw_item.get("percent")
                item_status = raw_item.get("status", "").lower().strip()
            else:
                item_text   = str(raw_item)
                percent     = None
                item_status = ""

            # Prepend status indicator
            prefix = _ITEM_PREFIX.get(item_status, "")
            if percent is not None:
                display_text = f"{prefix}{_strip_html(item_text)}  {int(max(0, min(100, percent)))}%"
            else:
                display_text = f"{prefix}{_strip_html(item_text)}"

            # Down arrow
            arw = slide.shapes.add_shape(
                13,
                Inches(cx + col_w / 2 - 0.09),
                Inches(curr_y),
                Inches(0.18),
                Inches(ARROW_H),
            )
            arw.fill.solid()
            if kan_rgb:
                arw.fill.fore_color.rgb = kan_rgb
            else:
                arw.fill.fore_color.theme_color = acc
            arw.line.fill.background()
            arw.rotation = 90
            curr_y += ARROW_H

            if curr_y + SLOT_H > SH_IN - M_IN:
                break

            # Item box
            box = slide.shapes.add_shape(
                5, Inches(cx), Inches(curr_y), Inches(col_w), Inches(ITEM_H),
            )
            box.fill.solid()
            # Surface card + coloured outline: readable on dark AND light themes (a tinted
            # accent fill with Text 1 was light-on-light on dark decks).
            box.fill.fore_color.theme_color = _MTC.BACKGROUND_2
            box.line.width = Pt(1.25)
            if kan_rgb:
                box.line.color.rgb = kan_rgb
            else:
                box.line.color.theme_color = acc
            box.adjustments[0] = 0.04

            tf2 = box.text_frame
            tf2.word_wrap = True
            tf2.margin_left = tf2.margin_right = Inches(0.10)
            tf2.margin_top  = tf2.margin_bottom = Inches(0.04)
            p2 = tf2.paragraphs[0]
            p2.alignment = PP_ALIGN.CENTER
            run2 = p2.add_run()
            run2.text = display_text
            run2.font.size = Pt(item_pt)
            run2.font.color.theme_color = _MTC.TEXT_1
            curr_y += ITEM_H

            # Optional progress bar (track + fill)
            if percent is not None and bar_slot > 0:
                pct = max(0, min(100, int(percent)))
                track = slide.shapes.add_shape(
                    1, Inches(cx), Inches(curr_y), Inches(col_w), Inches(BAR_H),
                )
                track.fill.solid()
                track.fill.fore_color.rgb = RGBColor(0xcb, 0xd5, 0xe1)
                track.line.fill.background()
                if pct > 0:
                    fill_w = col_w * pct / 100
                    bar = slide.shapes.add_shape(
                        1, Inches(cx), Inches(curr_y), Inches(fill_w), Inches(BAR_H),
                    )
                    bar.fill.solid()
                    if kan_rgb:
                        bar.fill.fore_color.rgb = kan_rgb
                    else:
                        bar.fill.fore_color.theme_color = acc
                    bar.line.fill.background()
                curr_y += BAR_H

    _slide_num(slide, num, t)


from scene import render_pptx as _render_scene

LAYOUT_RENDERERS = {
    "scene": _render_scene,
    "title":         _layout_title,
    "section":       _layout_section,
    "bullets":       _layout_bullets,
    "two_column":    _layout_two_column,
    "comparison":    _layout_comparison,
    "diagram":       _layout_diagram,
    "table":         _layout_table,
    "timeline":      _layout_timeline,
    "quote":         _layout_quote,
    "key_points":    _layout_key_points,
    "icon_grid":     _layout_icon_grid,
    "icon_flow":     _layout_icon_flow,
    "explain_split": _layout_explain_split,
    "agenda":        _layout_agenda,
    "stats":         _layout_stats,
    "step_by_step":  _layout_step_by_step,
    "code_snippet":  _layout_code_snippet,
    "checklist":     _layout_checklist,
    "image_text":    _layout_image_text,
    "canvas":        _layout_canvas,
    "journey":       _layout_journey,
    "progression":   _layout_progression,
    "person_grid":   _layout_person_grid,
    "cycle":         _layout_cycle,
    "flow":          _layout_flow,
    "column_flow":   _layout_column_flow,
    "chart":         _layout_chart,
}


# ── TTS narration ─────────────────────────────────────────────────────────────

async def _tts_to_file(text: str, path: Path, voice: str) -> None:
    """Generate an MP3 from text using edge-tts and save to path."""
    import ssl
    import edge_tts
    import edge_tts.communicate as _comm
    try:
        # Preferred: verify TLS against the OS trust store (company proxies such as
        # Netskope install their root CA there).
        import truststore  # type: ignore
        truststore.inject_into_ssl()
    except ImportError:
        # Legacy fallback: corporate proxy uses a self-signed cert — disable verification
        _ctx = ssl.create_default_context()
        _ctx.check_hostname = False
        _ctx.verify_mode = ssl.CERT_NONE
        _comm._SSL_CTX = _ctx
    comm = edge_tts.Communicate(text, voice=voice)
    await comm.save(str(path))


def _mp3_duration_ms(mp3_bytes: bytes) -> int:
    """Return MP3 duration in milliseconds. Uses mutagen, falls back to 48kbps CBR estimate."""
    try:
        from mutagen.mp3 import MP3
        import io
        return int(MP3(io.BytesIO(mp3_bytes)).info.length * 1000) + 2000
    except Exception:
        # Fallback: edge-tts uses 48kbps CBR mono
        id3_end = 0
        if mp3_bytes[:3] == b'ID3':
            id3_end = (
                (mp3_bytes[6] & 0x7F) << 21 | (mp3_bytes[7] & 0x7F) << 14 |
                (mp3_bytes[8] & 0x7F) << 7  | (mp3_bytes[9] & 0x7F)
            ) + 10
        audio_bytes = max(len(mp3_bytes) - id3_end, 1)
        return int(audio_bytes * 8 / 48000 * 1000) + 2000


def _ordered_slide_paths(file_map: dict) -> list[str]:
    """Resolve the actual package part names in logical presentation order."""
    import posixpath
    root = etree.fromstring(file_map['ppt/presentation.xml'])
    rels = etree.fromstring(file_map['ppt/_rels/presentation.xml.rels'])
    targets = {r.get('Id'): r.get('Target') for r in rels}
    ids = root.find('{http://schemas.openxmlformats.org/presentationml/2006/main}sldIdLst')
    paths = []
    for item in ids:
        target = targets[item.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id')]
        path = target.lstrip('/') if target.startswith('/') else posixpath.normpath(posixpath.join('ppt', target))
        if path not in file_map:raise ValueError(f'Missing source slide part: {path}')
        paths.append(path)
    return paths


def _inject_audio_into_pptx(pptx_path: Path, audio_map: dict) -> dict:
    """
    Post-process a saved PPTX zip to embed MP3 narration per slide.
    XML structure matches exactly what PowerPoint 365 generates for Insert→Audio→Record Audio.

    audio_map: {slide_index_0based: mp3_bytes}
    """
    CONTENT_TYPE_TMPL = (
        '<Override PartName="/ppt/media/{fname}" ContentType="audio/mpeg"/>'
    )

    def _rels_entries(rId_audio: str, rId_media: str, fname: str) -> str:
        # Two relationships required — standard audio (r:link) + p14 media (r:embed)
        return (
            f'<Relationship Id="{rId_audio}"'
            f' Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/audio"'
            f' Target="../media/{fname}"/>'
            f'<Relationship Id="{rId_media}"'
            f' Type="http://schemas.microsoft.com/office/2007/relationships/media"'
            f' Target="../media/{fname}"/>'
        )

    def _pic_xml(rId_audio: str, rId_media: str, shape_id: int) -> str:
        # Matches PowerPoint's own Insert→Audio shape exactly:
        # - a:audioFile r:link  (the old-style ref, required)
        # - p14:media r:embed   (the modern ref, required for playback)
        # - hlinkClick with empty r:id — that's what PowerPoint itself emits
        return (
            f'<p:pic'
            f' xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'
            f' xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
            f' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
            f' xmlns:p14="http://schemas.microsoft.com/office/powerpoint/2010/main">'
            f'<p:nvPicPr>'
            f'<p:cNvPr id="{shape_id}" name="Audio {shape_id}">'
            f'<a:hlinkClick r:id="" action="ppaction://media"/>'
            f'</p:cNvPr>'
            f'<p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr>'
            f'<p:nvPr>'
            f'<a:audioFile r:link="{rId_audio}"/>'
            f'<p:extLst>'
            f'<p:ext uri="{{DAA4B4D4-6D71-4841-9C94-3DE7FCFB9230}}">'
            f'<p14:media r:embed="{rId_media}"/>'
            f'</p:ext>'
            f'</p:extLst>'
            f'</p:nvPr>'
            f'</p:nvPicPr>'
            f'<p:blipFill><a:blip/><a:stretch><a:fillRect/></a:stretch></p:blipFill>'
            f'<p:spPr>'
            f'<a:xfrm><a:off x="9144000" y="6858000"/><a:ext cx="304800" cy="304800"/></a:xfrm>'
            f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>'
            f'</p:spPr>'
            f'</p:pic>'
        )

    audio_info: dict = {}

    with zipfile.ZipFile(pptx_path, "r") as zin:
        file_map = {n: zin.read(n) for n in zin.namelist()}

    content_types_xml = file_map["[Content_Types].xml"].decode("utf-8")
    slide_paths = _ordered_slide_paths(file_map)

    for slide_idx, mp3_bytes in audio_map.items():
        slide_num = slide_idx + 1
        fname = f"slide_audio_{slide_num}.mp3"
        media_path = f"ppt/media/{fname}"
        slide_path = slide_paths[slide_idx]
        slide_dir, slide_name = slide_path.rsplit('/', 1)
        rels_path = f"{slide_dir}/_rels/{slide_name}.rels"

        file_map[media_path] = mp3_bytes

        if fname not in content_types_xml:
            content_types_xml = content_types_xml.replace(
                "</Types>", f'{CONTENT_TYPE_TMPL.format(fname=fname)}</Types>'
            )

        rId_audio = f"rIdAudio{slide_num}"
        rId_media = f"rIdMedia{slide_num}"
        rels_xml = file_map.get(rels_path, b"").decode("utf-8")
        if not rels_xml:
            rels_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                '<Relationships xmlns="http://schemas.openxmlformats.org/'
                'package/2006/relationships"></Relationships>'
            )
        if rId_audio not in rels_xml:
            rels_xml = rels_xml.replace(
                "</Relationships>",
                f'{_rels_entries(rId_audio, rId_media, fname)}</Relationships>'
            )
        file_map[rels_path] = rels_xml.encode("utf-8")

        original_slide_xml = file_map[slide_path].decode("utf-8")
        slide_xml = original_slide_xml
        existing_ids = [int(x) for x in re.findall(r'<p:cNvPr\b[^>]*\bid="(\d+)"', original_slide_xml)]
        shape_id = max([900 + slide_num, *existing_ids]) + 1
        dur_ms = _mp3_duration_ms(mp3_bytes)
        if "audioFile" not in original_slide_xml:
            slide_xml = slide_xml.replace(
                "</p:spTree>",
                f"{_pic_xml(rId_audio, rId_media, shape_id)}</p:spTree>"
            )
        # The transition (auto-advance after the audio) and the timing tree (audio start
        # + entrance animations) are written by _apply_motion, which owns <p:timing>.
        audio_info[slide_idx] = (shape_id, dur_ms)
        file_map[slide_path] = slide_xml.encode("utf-8")

    file_map["[Content_Types].xml"] = content_types_xml.encode("utf-8")

    with zipfile.ZipFile(pptx_path, "w", zipfile.ZIP_DEFLATED) as zout:
        for name, data in file_map.items():
            zout.writestr(name, data)
    return audio_info


def _apply_motion(pptx_path: Path, reveals: list, audio_info: dict,
                  transition: str = "fade", animate: str = "auto") -> None:
    """Write each slide's transition and timing tree (entrance animations + narration).

    reveals:    per slide (0-based), ``[(shape_id, has_text), …]`` registered by the layouts,
                or ``None`` for a slide with animations switched off.
    audio_info: ``{slide_idx: (audio_shape_id, duration_ms)}`` from _inject_audio_into_pptx.
    """
    with zipfile.ZipFile(pptx_path, "r") as zin:
        file_map = {n: zin.read(n) for n in zin.namelist()}
    slide_paths = _ordered_slide_paths(file_map)
    for idx in range(len(reveals)):
        path = slide_paths[idx]
        if path not in file_map:
            continue
        xml = file_map[path].decode("utf-8")
        audio = audio_info.get(idx)
        if "<p:transition" not in xml and "AlternateContent" not in xml.split("</p:cSld>")[-1]:
            trans = M.transition_xml(transition, adv_ms=audio[1] if audio else None)
            if trans:
                if "</p:clrMapOvr>" in xml:
                    xml = xml.replace("</p:clrMapOvr>", "</p:clrMapOvr>" + trans, 1)
                else:
                    xml = xml.replace("</p:cSld>", "</p:cSld>" + trans, 1)
        elif audio:
            xml = M.add_adv_time(xml, audio[1])
        mode = "none" if reveals[idx] is None else animate
        xml = M.put_timing(xml, M.timing_xml(reveals[idx] or [], audio=audio, mode=mode))
        file_map[path] = xml.encode("utf-8")
    with zipfile.ZipFile(pptx_path, "w", zipfile.ZIP_DEFLATED) as zout:
        for name, data in file_map.items():
            zout.writestr(name, data)


def _inject_theme_xml(output_path: Path, theme_xml: bytes, label: str = "?") -> None:
    """Replace ppt/theme/theme1.xml in output_path with raw theme_xml bytes."""
    import shutil
    tmp = output_path.with_suffix('.tmp.pptx')
    with zipfile.ZipFile(output_path, 'r') as zin, \
         zipfile.ZipFile(tmp, 'w', compression=zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            if item.filename == 'ppt/theme/theme1.xml':
                zout.writestr(item, theme_xml)
            else:
                zout.writestr(item, zin.read(item.filename))
    shutil.move(str(tmp), str(output_path))
    print(f"  ✓ Replaced ppt/theme/theme1.xml with '{label}'")


def _inject_theme_from_pptx(output_path: Path, theme_source: Path,
                             theme_index: int = 1) -> None:
    """
    Extract ppt/theme/theme<theme_index>.xml from a reference PPTX and inject it
    as ppt/theme/theme1.xml in the output.  All semantic color references
    (tx2, bg1, accent1…) then resolve to the reference file's palette.

    theme_index: which theme to pull from the source (1=default, 2=second master, etc.)
                 Use --theme-index to target a specific design when the source has
                 multiple masters (e.g. Custom file has theme2 = Custom Standard Slides).
    """
    import shutil
    src_key = f"ppt/theme/theme{theme_index}.xml"
    print(f"[render_pptx] Injecting theme from: {theme_source.name} ({src_key})")
    with zipfile.ZipFile(theme_source, 'r') as src_zip:
        if src_key not in src_zip.namelist():
            available = [n for n in src_zip.namelist() if re.match(r'ppt/theme/theme\d+\.xml', n)]
            print(f"  ERROR: {src_key} not found. Available: {available}", file=sys.stderr)
            return
        # Show which scheme we're injecting
        xml = src_zip.read(src_key).decode('utf-8')
        name_m = re.search(r'<a:clrScheme[^>]*name="([^"]+)"', xml)
        scheme_name = name_m.group(1) if name_m else "unknown"
        print(f"  Color scheme: {scheme_name}")
        src_theme_data = src_zip.read(src_key)

    _inject_theme_xml(output_path, src_theme_data, scheme_name)


def _run_coro(coro):
    """Run an async coroutine to completion, safe whether or not an event loop
    is already running in this thread.

    Python 3.14 tightened asyncio: a bare ``asyncio.run()`` (and the
    ``get_event_loop()`` path it uses) raises ``RuntimeError: asyncio.run()
    cannot be called from a running event loop`` when a loop is already running
    in the current thread. During a narrated PPTX build the shared
    ``sync_playwright().start()`` driver in ``pptx_visuals`` leaves such a loop
    running (it is started, not torn down, until ``shutdown_visuals()``), so the
    old bare ``asyncio.run(...)`` here crashed on 3.14 even though it worked on
    3.10–3.13.

    Strategy: if no loop is running, use ``asyncio.run`` (unchanged behaviour).
    If one IS running, execute the coroutine on a separate worker thread that
    owns its own fresh event loop, so we never touch the caller's loop.
    """
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        # No running loop in this thread — the original, fast path.
        return asyncio.run(coro)

    # A loop is already running (e.g. sync_playwright's driver on Py 3.14):
    # run the coroutine on its own thread + loop and wait for the result.
    import concurrent.futures

    def _worker():
        loop = asyncio.new_event_loop()
        try:
            asyncio.set_event_loop(loop)
            return loop.run_until_complete(coro)
        finally:
            asyncio.set_event_loop(None)
            loop.close()

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
        return ex.submit(_worker).result()


VOICE_ALIASES = {
    "male": "en-AU-WilliamMultilingualNeural",
    "female": "en-US-AvaMultilingualNeural",
}


def _audio_from_html(html_path: Path, n_slides: int) -> dict:
    """Read the per-slide narration MP3s already baked into an HTML deck.

    render_html.py stores them as ``const narrationAudioSrcs = ["data:audio/mp3;base64,…", "", …]``,
    one entry per slide ("" = no audio). Reusing them keeps the exact voice the HTML has
    and needs no network. Returns ``{slide_index_0based: mp3_bytes}``.
    """
    import base64
    import re
    text = Path(html_path).read_text(encoding="utf-8")
    m = re.search(r"const narrationAudioSrcs\s*=\s*\[", text)
    if not m:
        print(f"WARNING: no embedded narration audio in {html_path}", file=sys.stderr)
        return {}
    end = text.find("]", m.end())  # base64 and data-URI prefixes never contain ']'
    try:
        srcs = json.loads(text[m.end() - 1:end + 1])
    except ValueError:
        print(f"WARNING: could not read narrationAudioSrcs in {html_path}", file=sys.stderr)
        return {}
    if len(srcs) != n_slides:
        print(f"WARNING: {html_path.name} has audio for {len(srcs)} slides, the deck has "
              f"{n_slides}; matching them in order", file=sys.stderr)
    audio_map = {}
    for i, src in enumerate(srcs[:n_slides]):
        if isinstance(src, str) and src.startswith("data:audio") and "base64," in src:
            audio_map[i] = base64.b64decode(src.split("base64,", 1)[1])
    return audio_map


def _add_narration_to_pptx(slides_data: list, voice: str, output_path: Path,
                           audio_map: dict | None = None) -> dict:
    """Embed narration audio into the saved PPTX file.

    With *audio_map* (``{slide_idx: mp3_bytes}``, e.g. from :func:`_audio_from_html`) that
    audio is used as is; otherwise each slide's narration is synthesised with edge-tts.
    """
    if audio_map is not None:
        print(f"[render_pptx] Reusing {len(audio_map)} narration track(s) from the HTML deck")
        if audio_map:
            info = _inject_audio_into_pptx(output_path, audio_map)
            print(f"  ✓ {len(audio_map)} slides have embedded narration")
            return info
        return {}
    voice = VOICE_ALIASES.get(voice, voice)
    print("[render_pptx] Generating TTS narration...")
    audio_map = {}
    for i, s in enumerate(slides_data):
        text = s.get("narration", "") or s.get("notes", "")
        if not text:
            continue
        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tf:
            mp3_path = Path(tf.name)
        try:
            _run_coro(_tts_to_file(_strip_html(text), mp3_path, voice))
            audio_map[i] = mp3_path.read_bytes()
            print(f"  [{i+1}/{len(slides_data)}] slide_{i:03d}.mp3  ({len(audio_map[i]):,} bytes)")
        finally:
            mp3_path.unlink(missing_ok=True)

    if audio_map:
        print("[render_pptx] Embedding audio into PPTX...")
        info = _inject_audio_into_pptx(output_path, audio_map)
        print(f"  ✓ {len(audio_map)} slides have embedded narration")
        return info
    return {}



# ── Build + CLI ────────────────────────────────────────────────────────────────

def build_pptx(deck: dict, theme_name: str = "dark",
               narrate: bool = False, voice: str = "male",
               output_path: Path | None = None,
               json_dir: Path | None = None,
               transition: str | None = None,
               animate: str | None = None,
               watermark: bool | None = None,
               theme_from: Path | None = None,
               theme_index: int = 1,
               audio_from: Path | None = None) -> Presentation:
    """Build the deck. With *output_path* the file is also saved and finalised: theme,
    narration audio, transitions and animations (``prs._forge_saved`` is then True).

    *audio_from* = a rendered HTML deck whose embedded narration audio is reused
    (implies narration, no TTS call). *voice* accepts ``male`` / ``female`` or any
    edge-tts voice name and is only used when the audio is synthesised here."""
    global _JSON_DIR
    if json_dir is not None:
        _JSON_DIR = Path(json_dir)
    opts = deck.get("pptx") or {}
    transition = transition or opts.get("transition", "fade")
    animate = animate or opts.get("animate", "auto")
    if watermark is None:
        watermark = bool(opts.get("watermark", False))
    theme_name = normalize_theme(theme_name)
    theme = THEMES.get(theme_name, THEMES["light"])
    L.STATE.update(json_dir=_JSON_DIR, theme=theme_name)
    prs = Presentation()
    prs.slide_width = SW
    prs.slide_height = SH
    title_only = prs.slide_layouts[5]  # "Title Only": every slide gets a REAL title placeholder

    slides_data = deck.get("slides", [])
    reveals: list = []

    try:
        for i, s in enumerate(slides_data):
            layout_name = s.get("layout", "bullets")
            renderer = L.LAYOUTS.get(layout_name) or LAYOUT_RENDERERS.get(layout_name)
            slide = prs.slides.add_slide(title_only)
            L.STATE["reveal"] = []
            if renderer:
                renderer(slide, s, i + 1, theme, prs)
            else:
                _slide_header(slide, s.get("title", f"[{layout_name}]"), theme)
                _add_textbox(slide, MARGIN, CONTENT_TOP, SW - 2 * MARGIN, Inches(0.45),
                             f"Unknown layout: {layout_name}",
                             font_size=15, italic=True, color="subheading")
            if slide.shapes.title is not None and not slide.shapes.title.text_frame.text.strip():
                L.remove_title(slide)  # never leave an empty "Click to add title" box
            reveals.append(None if s.get("animate") is False else list(L.STATE["reveal"]))
            # Background icon watermark — opt-in (deck "pptx": {"watermark": true} or
            # --watermark). An explicit slide "icon": "<name>" always places one;
            # "icon": null suppresses it.
            if "icon" in s:
                icon = s["icon"]
            else:
                icon = _auto_select_icon(s) if watermark else None
            if icon:
                _place_icon_watermark(slide, icon, opacity=s.get("icon_opacity", 0.05))
            if layout_name != "scene":
                _narration(slide, s.get("narration", ""))
    finally:
        shutdown_visuals()

    if output_path:
        output_path = Path(output_path)
        prs.save(str(output_path))
        if theme_from:
            _inject_theme_from_pptx(output_path, Path(theme_from), theme_index=theme_index)
        else:
            _inject_theme_xml(output_path, pptx_theme.theme_xml(theme_name),
                              f"Presentation Forge {theme_name}")
        if audio_from:
            audio_info = _add_narration_to_pptx(
                slides_data, voice, output_path,
                audio_map=_audio_from_html(Path(audio_from), len(slides_data)))
        elif narrate:
            audio_info = _add_narration_to_pptx(slides_data, voice, output_path)
        else:
            audio_info = {}
        _apply_motion(output_path, reveals, audio_info, transition=transition, animate=animate)
        prs._forge_saved = True  # type: ignore[attr-defined]
        prs._narration_saved = True  # type: ignore[attr-defined]  (older callers)

    return prs



def main():
    parser = argparse.ArgumentParser(
        description="Native PPTX renderer — JSON deck → editable python-pptx slides"
    )
    parser.add_argument("input", help="Path to deck JSON file")
    parser.add_argument("-o", "--output", help="Output PPTX path (default: output/<name>.pptx)")
    parser.add_argument("--theme", default="dark", type=normalize_theme, choices=list(THEMES.keys()),
                        help="Slide theme (default: dark)")
    parser.add_argument("--narrate", action="store_true",
                        help="Generate TTS audio and embed it in each slide (auto-plays on entry)")
    parser.add_argument("--voice", default="male",
                        help="male (en-AU-WilliamMultilingualNeural, default), female "
                             "(en-US-AvaMultilingualNeural) or any edge-tts voice name")
    parser.add_argument("--audio-from", metavar="HTML",
                        help="Reuse the narration audio already embedded in this rendered HTML "
                             "deck (same voice, no network). Implies --narrate.")
    parser.add_argument("--theme-from", metavar="PPTX",
                        help="Copy the Office color theme from this PPTX file into the output "
                             "(apply any design in PowerPoint, save it, then pass it here)")
    parser.add_argument("--theme-index", type=int, default=1, metavar="N",
                        help="Which theme to extract from --theme-from (default: 1). "
                             "Use 2 for the second slide master's theme, etc.")
    parser.add_argument("--transition", choices=list(M.TRANSITIONS), default=None,
                        help="Slide transition: fade (default), morph (PowerPoint 2019+/365, "
                             "falls back to fade) or none. Deck override: \"pptx\": {\"transition\": …}")
    parser.add_argument("--animate", choices=list(M.ANIMATE_MODES), default=None,
                        help="Entrance animations for cards/steps: auto (default — build up on their "
                             "own, spread over the narration when narrated), click, or none")
    parser.add_argument("--watermark", action="store_true", default=None,
                        help="Add the automatic faint background icon on text slides (off by default)")
    args = parser.parse_args()

    input_path = Path(args.input)
    if not input_path.exists():
        print(f"ERROR: Input file not found: {input_path}", file=sys.stderr)
        sys.exit(1)

    deck = json.loads(input_path.read_text(encoding="utf-8"))
    theme_name = normalize_theme(deck.get("meta", {}).get("theme", args.theme))
    if theme_name not in THEMES:
        theme_name = args.theme

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    output_path = Path(args.output) if args.output else OUTPUT_DIR / (input_path.stem + ".pptx")
    theme_from = None
    if args.theme_from:
        theme_from = Path(args.theme_from)
        if not theme_from.exists():
            print(f"ERROR: --theme-from file not found: {theme_from}", file=sys.stderr)
            sys.exit(1)

    print(f"[render_pptx] Input:  {input_path}")
    print(f"[render_pptx] Theme:  {theme_name}")
    audio_from = None
    if args.audio_from:
        audio_from = Path(args.audio_from)
        if not audio_from.exists():
            print(f"ERROR: --audio-from file not found: {audio_from}", file=sys.stderr)
            sys.exit(1)
        args.narrate = True
        print(f"[render_pptx] Audio:  reused from {audio_from}")
    elif args.narrate:
        print(f"[render_pptx] Voice:  {VOICE_ALIASES.get(args.voice, args.voice)}")
    print(f"[render_pptx] Output: {output_path}")

    prs = build_pptx(deck, theme_name, narrate=args.narrate, voice=args.voice,
                     output_path=output_path, json_dir=input_path.parent,
                     transition=args.transition, animate=args.animate,
                     watermark=args.watermark, theme_from=theme_from,
                     theme_index=args.theme_index, audio_from=audio_from)

    print(f"\n  ✓ Generated: {output_path}")
    print(f"    Size: {output_path.stat().st_size:,} bytes")
    print(f"    Slides: {len(prs.slides)}")
    if args.narrate:
        print(f"    Audio: embedded per-slide (auto-play on entry)")


if __name__ == "__main__":
    main()
