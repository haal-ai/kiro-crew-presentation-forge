"""pptx_layouts.py — native, graphical PowerPoint versions of the deck layouts.

Built from the shape vocabulary in pptx_shapes.py (cards, badges, native bullets,
native SVG icons, connectors), coloured with theme slots, with every item registered
for an entrance animation (pptx_motion.py) so a slide can build up like the HTML deck.

Layouts not listed in ``LAYOUTS`` keep their implementation in render_pptx.py.
"""
from __future__ import annotations

import math
from pathlib import Path

from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

import pptx_shapes as S
import pptx_theme
from pptx_visuals import (
    SHARED_IMAGES_DIR,
    image_ref_to_png_buf,
    render_mermaid_to_png,
    resolve_icon_path,
    resolve_image_path,
    svg_path_to_png,
    svg_text_to_png,
)

SW = Inches(13.333)
SH = Inches(7.5)
MARGIN = Inches(0.55)
CONTENT_TOP = Inches(1.45)
CONTENT_BOTTOM = SH - Inches(0.55)
CONTENT_W = SW - 2 * MARGIN
CONTENT_H = CONTENT_BOTTOM - CONTENT_TOP

# Per-build state, set by render_pptx.build_pptx.
STATE: dict = {"json_dir": Path("."), "theme": "dark", "reveal": []}


def I(inches: float) -> int:  # noqa: E743 — short on purpose, used everywhere below
    return int(Inches(inches))


# ── chrome ────────────────────────────────────────────────────────────────────

def reveal(shape) -> None:
    """Register *shape* (usually a group) for an entrance animation, in order."""
    if shape is None:
        return
    el = shape._element
    has_text = el.tag == qn("p:sp") and bool(getattr(shape, "has_text_frame", False)) and bool(
        shape.text_frame.text.strip())
    STATE["reveal"].append((shape.shape_id, has_text))


def reveal_group(slide, shapes, name: str | None = None):
    grp = S.group(slide, shapes, name)
    reveal(grp)
    return grp


def top_bar(slide):
    bar = S.rect(slide, 0, 0, SW, I(0.07), slot="accent1")
    S.set_gradient(bar, "accent1", "accent2")
    return bar


def slide_header(slide, title: str, subtitle: str | None = None):
    """Title in the REAL title placeholder (outline view, accessibility, Designer)."""
    top_bar(slide)
    ph = slide.shapes.title
    text = S.strip_html(title or "")
    if ph is None:
        S.text_box(slide, MARGIN, I(0.3), CONTENT_W, I(0.85), text, size=28, bold=True,
                   slot="accent1", anchor=MSO_ANCHOR.MIDDLE)
    elif not text:
        remove_title(slide)
    else:
        ph.left, ph.top, ph.width, ph.height = MARGIN, I(0.28), CONTENT_W, I(0.75 if subtitle else 0.9)
        tf = ph.text_frame
        tf.word_wrap = True
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        tf.margin_left = tf.margin_right = 0
        p = tf.paragraphs[0]
        p.alignment = PP_ALIGN.LEFT
        run = p.add_run()
        run.text = text
        run.font.size = Pt(28 if len(text) < 60 else 24)
        run.font.bold = True
        S.color_run(run, "accent1")
    if subtitle:
        S.text_box(slide, MARGIN, I(1.0), CONTENT_W, I(0.4), subtitle, size=15, slot="muted")


def remove_title(slide):
    ph = slide.shapes.title
    if ph is not None:
        ph._element.getparent().remove(ph._element)


def slide_num(slide, num):
    S.text_box(slide, SW - I(1.2), SH - I(0.42), I(0.9), I(0.3), str(num), size=10,
               slot="muted", align=PP_ALIGN.RIGHT)


def caption(slide, text, y=None, align=PP_ALIGN.LEFT):
    if text:
        S.text_box(slide, MARGIN, y if y is not None else SH - I(0.85), CONTENT_W, I(0.4), text,
                   size=13, italic=True, slot="muted", align=align)


# ── assets ────────────────────────────────────────────────────────────────────

def asset_path(name: str | None) -> Path | None:
    if not name:
        return None
    found = resolve_icon_path(name)
    if found is not None:
        return found
    stem = Path(name).stem
    for ext in (".svg", ".png", ".jpg", ".jpeg"):
        cand = SHARED_IMAGES_DIR / f"{stem}{ext}"
        if cand.is_file():
            return cand
    return resolve_image_path(name, STATE["json_dir"])


def _slot_rgb(slot: str) -> str:
    pal = pptx_theme.palette(STATE["theme"])
    return pal.get({"accent": "accent1", "text": "dk1", "muted": "dk2"}.get(slot, slot), pal["accent1"])


def place_icon(slide, name, x, y, size, slot="accent1"):
    """Native SVG icon (recoloured to *slot*) or a fitted raster image; None if not found."""
    path = asset_path(name)
    if path is None:
        return None
    if path.suffix.lower() == ".svg":
        return S.add_svg_icon(slide, path, x, y, size, _slot_rgb(slot), svg_text_to_png)
    png = image_ref_to_png_buf(str(path), None)
    if png is None:
        return None
    return slide.shapes.add_picture(png, int(x), int(y), int(size), int(size))


def icon_or_badge(slide, name, cx, cy, d, label, slot):
    """Icon in a soft circle, or a numbered/initial badge when there is no icon."""
    ring = S.oval(slide, cx, cy, d, slot=slot, alpha=0.16)
    icon = place_icon(slide, name, cx - d * 0.31, cy - d * 0.31, d * 0.62, slot) if name else None
    if icon is not None:
        return [ring, icon]
    ring._element.getparent().remove(ring._element)
    return [S.badge(slide, cx, cy, d, label, slot=slot)]


def _fit_font(n: int, sizes: tuple[int, ...]) -> int:
    return sizes[min(n, len(sizes)) - 1]


def _grid(n: int, max_cols: int = 3) -> tuple[int, int]:
    cols = min(n, max_cols) if n != 4 else 2 if max_cols < 4 else 4
    return cols, math.ceil(n / cols)


# ── layouts ───────────────────────────────────────────────────────────────────

def title(slide, s, num, t, prs):
    top_bar(slide)
    S.send_to_back(slide, S.oval(slide, SW - I(1.2), I(1.0), I(3.6), slot="accent1", alpha=0.08))
    S.send_to_back(slide, S.oval(slide, I(0.9), SH - I(0.7), I(2.6), slot="accent2", alpha=0.08))
    if s.get("badge"):
        w = I(min(5.5, 0.6 + 0.11 * len(str(s["badge"]))))
        S.pill(slide, (SW - w) // 2, I(1.95), w, I(0.42), s["badge"], slot="accent1",
               text_slot="accent1", size=13, alpha=0.18)
    ph = slide.shapes.title
    text = S.strip_html(s.get("title", ""))
    if ph is not None and text:
        ph.left, ph.top, ph.width, ph.height = MARGIN, I(2.5), CONTENT_W, I(1.5)
        tf = ph.text_frame
        tf.word_wrap = True
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        p = tf.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER
        run = p.add_run()
        run.text = text
        run.font.size = Pt(46 if len(text) < 40 else 38)
        run.font.bold = True
        S.color_run(run, "accent1")
    else:
        remove_title(slide)
    if s.get("subtitle"):
        S.text_box(slide, I(1.5), I(4.1), SW - I(3.0), I(1.0), s["subtitle"], size=22,
                   slot="muted", align=PP_ALIGN.CENTER)
    slide_num(slide, num)


def section(slide, s, num, t, prs):
    S.send_to_back(slide, S.oval(slide, SW - I(2.0), I(1.6), I(3.2), slot="bg", alpha=0.08))
    panel = S.rect(slide, I(0.35), I(0.35), SW - I(0.7), SH - I(0.7), rounded=True, radius=0.03)
    S.set_gradient(panel, "accent1", "accent2", angle=35)
    S.send_to_back(slide, panel)
    ph = slide.shapes.title
    text = S.strip_html(s.get("title", ""))
    if ph is not None and text:
        ph.left, ph.top, ph.width, ph.height = I(1.0), I(2.6), SW - I(2.0), I(1.5)
        tf = ph.text_frame
        tf.word_wrap = True
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        p = tf.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER
        run = p.add_run()
        run.text = text
        run.font.size = Pt(42)
        run.font.bold = True
        S.color_run(run, "bg")
    if s.get("subtitle"):
        S.text_box(slide, I(1.0), I(4.15), SW - I(2.0), I(0.8), s["subtitle"], size=20,
                   slot="bg", align=PP_ALIGN.CENTER)
    slide_num(slide, num)


def bullets(slide, s, num, t, prs):
    slide_header(slide, s.get("title", ""), s.get("subtitle"))
    items = [b.get("text", "") if isinstance(b, dict) else str(b) for b in s.get("bullets", [])]
    callout = s.get("callout", "")
    bottom = CONTENT_BOTTOM - (I(1.1) if callout else 0)
    size = 24 if len(items) <= 4 else 22 if len(items) <= 6 else 18
    S.bullet_list(slide, items, MARGIN + I(0.1), CONTENT_TOP + I(0.15), CONTENT_W - I(0.2),
                  bottom - CONTENT_TOP - I(0.15), size=size, space_pt=12)
    if callout:
        y = CONTENT_BOTTOM - I(0.9)
        shapes = S.card(slide, MARGIN, y, CONTENT_W, I(0.85), bar_slot="accent1", bar="left")
        shapes.append(S.text_box(slide, MARGIN + I(0.3), y, CONTENT_W - I(0.5), I(0.85), callout,
                                 size=17, slot="text", anchor=MSO_ANCHOR.MIDDLE))
        reveal_group(slide, shapes)
    slide_num(slide, num)


def _column_card(slide, col, x, y, w, h, slot, t):
    shapes = S.card(slide, x, y, w, h, bar_slot=slot)
    box = slide.shapes.add_textbox(x + I(0.25), y + I(0.25), w - I(0.5), h - I(0.4))
    tf = box.text_frame
    tf.word_wrap = True
    first = True

    def para(text, size, bold=False, slot_="text", before=0):
        nonlocal first
        p = tf.paragraphs[0] if first else tf.add_paragraph()
        first = False
        p.space_before = Pt(before)
        r = p.add_run()
        r.text = S.strip_html(text)
        r.font.size = Pt(size)
        r.font.bold = bold
        S.color_run(r, slot_)
        return p

    if col.get("title"):
        para(col["title"], 21, bold=True, slot_=slot)
    if col.get("text"):
        para(col["text"], 16, before=6)
    items = col.get("bullets") or col.get("points") or []
    for b in items:
        p = para(str(b), 16, before=6)
        S.set_bullet(p, slot=slot)
    shapes.append(box)
    mm = col.get("mermaid", "")
    if mm:
        png = render_mermaid_to_png(mm, t, width=1100, height=800)
        if png is not None:
            used = I(0.6 + 0.42 * (len(items) + (1 if col.get("text") else 0)))
            shapes.append(_fit(slide, png, x + I(0.25), y + used, w - I(0.5), h - used - I(0.25)))
    return shapes


def _fit(slide, png, x, y, w, h):
    from PIL import Image
    png.seek(0)
    iw, ih = Image.open(png).size
    scale = min(w / iw, h / ih)
    pw, ph = int(iw * scale), int(ih * scale)
    png.seek(0)
    return slide.shapes.add_picture(png, int(x + (w - pw) / 2), int(y + (h - ph) / 2), pw, ph)


def two_column(slide, s, num, t, prs):
    slide_header(slide, s.get("title", ""), s.get("subtitle"))
    gap = I(0.35)
    w = (CONTENT_W - gap) // 2
    for i, key in enumerate(("left", "right")):
        x = MARGIN + i * (w + gap)
        reveal_group(slide, _column_card(slide, s.get(key, {}), x, CONTENT_TOP + I(0.1), w,
                                         CONTENT_H - I(0.15), S.accent(i), t))
    slide_num(slide, num)


def comparison(slide, s, num, t, prs):
    slide_header(slide, s.get("title", ""), s.get("subtitle"))
    gap = I(0.35)
    w = (CONTENT_W - gap) // 2
    sides = ((s.get("left_title", "Pros"), s.get("pros", []), "done", "✓"),
             (s.get("right_title", "Cons"), s.get("cons", []), "fail", "✗"))
    for i, (head, items, status, mark) in enumerate(sides):
        x = MARGIN + i * (w + gap)
        y = CONTENT_TOP + I(0.1)
        h = CONTENT_H - I(0.15)
        rgb = S.STATUS_RGB[status]
        shapes = S.card(slide, x, y, w, h)
        shapes.append(S.rect(slide, x + I(0.12), y, w - I(0.24), I(0.06), rgb=rgb))
        shapes.append(S.badge(slide, x + I(0.55), y + I(0.62), I(0.6), mark, rgb=rgb, text_slot="bg", size=18))
        shapes.append(S.text_box(slide, x + I(1.0), y + I(0.32), w - I(1.2), I(0.6), head, size=21,
                                 bold=True, rgb=rgb, anchor=MSO_ANCHOR.MIDDLE))
        shapes.append(S.bullet_list(slide, items, x + I(0.3), y + I(1.1), w - I(0.6), h - I(1.3),
                                    size=17, char=mark, bullet_slot=None, bullet_rgb=rgb, space_pt=10))
        reveal_group(slide, shapes)
    slide_num(slide, num)


def timeline(slide, s, num, t, prs):
    slide_header(slide, s.get("title", ""), s.get("subtitle"))
    phases = s.get("phases", [])
    n = len(phases)
    if n:
        gap = I(0.25)
        w = (CONTENT_W - (n - 1) * gap) // n
        line_y = CONTENT_TOP + I(0.4)
        line = S.rect(slide, MARGIN, line_y - I(0.02), CONTENT_W, I(0.04), slot="muted", alpha=0.5)
        reveal(line)
        for i, ph in enumerate(phases):
            slot = S.accent(i)
            x = MARGIN + i * (w + gap)
            shapes = [S.badge(slide, x + I(0.35), line_y, I(0.5), str(i + 1), slot=slot, size=14)]
            if ph.get("time"):
                shapes.append(S.pill(slide, x + I(0.75), line_y - I(0.17), I(1.25), I(0.34),
                                     ph["time"], slot=slot, text_slot="text", size=11, alpha=0.25))
            cy = line_y + I(0.45)
            ch = CONTENT_BOTTOM - cy
            shapes += S.card(slide, x, cy, w, ch, bar_slot=slot)
            shapes.append(S.text_box(slide, x + I(0.22), cy + I(0.2), w - I(0.4), I(0.5), ph.get("name", ""),
                                     size=19, bold=True, slot=slot))
            shapes.append(S.bullet_list(slide, ph.get("items", []), x + I(0.22), cy + I(0.75), w - I(0.4),
                                        ch - I(0.9), size=14, bullet_slot=slot, space_pt=6))
            reveal_group(slide, shapes)
    slide_num(slide, num)


def quote(slide, s, num, t, prs):
    remove_title(slide)
    top_bar(slide)
    S.oval(slide, SW // 2, I(1.75), I(1.1), slot="accent1", alpha=0.15)
    S.text_box(slide, SW // 2 - I(0.6), I(1.05), I(1.2), I(1.2), "\u201c", size=72, bold=True,
               slot="accent1", align=PP_ALIGN.CENTER)
    S.text_box(slide, I(1.3), I(2.55), SW - I(2.6), I(2.6), s.get("text", ""), size=30, italic=True,
               slot="text", align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
    if s.get("attribution"):
        S.text_box(slide, MARGIN, I(5.35), CONTENT_W, I(0.6), "\u2014 " + s["attribution"], size=18,
                   slot="muted", align=PP_ALIGN.CENTER)
    slide_num(slide, num)


def key_points(slide, s, num, t, prs):
    slide_header(slide, s.get("title", ""), s.get("subtitle"))
    points = s.get("points", [])
    n = len(points)
    if n:
        cols, rows = _grid(n, 3)
        gap = I(0.3)
        w = (CONTENT_W - (cols - 1) * gap) // cols
        h = min(I(2.9), (CONTENT_H - (rows - 1) * gap) // rows)
        top = CONTENT_TOP + (CONTENT_H - rows * h - (rows - 1) * gap) // 2
        for i, pt in enumerate(points):
            slot = S.accent(i)
            x = MARGIN + (i % cols) * (w + gap)
            y = top + (i // cols) * (h + gap)
            shapes = S.card(slide, x, y, w, h, bar_slot=slot)
            shapes += icon_or_badge(slide, pt.get("icon_file") or pt.get("icon_name"), x + I(0.65),
                                    y + I(0.7), I(0.8), str(i + 1), slot)
            shapes.append(S.text_box(slide, x + I(1.2), y + I(0.38), w - I(1.4), I(0.7), pt.get("title", ""),
                                     size=19, bold=True, slot=slot, anchor=MSO_ANCHOR.MIDDLE))
            body = pt.get("text", pt.get("body", ""))
            if body:
                shapes.append(S.text_box(slide, x + I(0.3), y + I(1.25), w - I(0.6), h - I(1.4), body,
                                         size=15, slot="text"))
            reveal_group(slide, shapes)
    caption(slide, s.get("caption"))
    slide_num(slide, num)


def explain_split(slide, s, num, t, prs):
    slide_header(slide, s.get("title", ""), s.get("subtitle"))
    points = s.get("points", [])
    n = len(points)
    if n:
        cap = I(0.5) if s.get("caption") else 0
        gap = I(0.2)
        h = min(I(1.45), (CONTENT_H - cap - (n - 1) * gap) // n)
        top = CONTENT_TOP + (CONTENT_H - cap - n * h - (n - 1) * gap) // 2
        left_w = I(3.8)
        body_fs = 16 if n <= 4 else 14
        for i, pt in enumerate(points):
            slot = S.accent(i)
            y = top + i * (h + gap)
            shapes = S.card(slide, MARGIN, y, left_w, h, bar_slot=slot, bar="left")
            shapes += icon_or_badge(slide, pt.get("icon_file"), MARGIN + I(0.6), y + h // 2, I(0.62),
                                    "→", slot)
            shapes.append(S.text_box(slide, MARGIN + I(1.05), y, left_w - I(1.2), h, pt.get("title", ""),
                                     size=18, bold=True, slot=slot, anchor=MSO_ANCHOR.MIDDLE))
            bx = MARGIN + left_w + I(0.2)
            shapes += S.card(slide, bx, y, CONTENT_W - left_w - I(0.2), h, shadow=False)
            shapes.append(S.text_box(slide, bx + I(0.3), y, CONTENT_W - left_w - I(0.8), h,
                                     pt.get("body", pt.get("text", "")), size=body_fs, slot="text",
                                     anchor=MSO_ANCHOR.MIDDLE))
            reveal_group(slide, shapes)
    caption(slide, s.get("caption"), y=CONTENT_BOTTOM - I(0.4))
    slide_num(slide, num)


def agenda(slide, s, num, t, prs):
    slide_header(slide, s.get("title", ""), s.get("subtitle"))
    items = s.get("items", [])
    n = len(items)
    if n:
        two = s.get("two_col", n > 5)
        cols = 2 if two else 1
        per_col = math.ceil(n / cols)
        gap = I(0.22)
        colgap = I(0.35)
        w = (CONTENT_W - (cols - 1) * colgap) // cols
        h = min(I(1.05), (CONTENT_H - (per_col - 1) * gap) // per_col)
        top = CONTENT_TOP + (CONTENT_H - per_col * h - (per_col - 1) * gap) // 2
        for i, it in enumerate(items):
            slot = S.accent(i)
            x = MARGIN + (i // per_col) * (w + colgap)
            y = top + (i % per_col) * (h + gap)
            shapes = S.card(slide, x, y, w, h)
            shapes.append(S.badge(slide, x + I(0.55), y + h // 2, min(I(0.62), h - I(0.2)), f"{i + 1:02d}",
                                  slot=slot, size=14))
            box = slide.shapes.add_textbox(x + I(1.05), y, w - I(1.25), h)
            S.shape_text(box, [it.get("label", ""), it.get("sublabel", "")], size=13, slot="muted",
                         anchor=MSO_ANCHOR.MIDDLE, inset=0.02, first_size=19, first_slot="text")
            shapes.append(box)
            reveal_group(slide, shapes)
    slide_num(slide, num)


def stats(slide, s, num, t, prs):
    slide_header(slide, s.get("title", ""), s.get("subtitle"))
    items = s.get("items", [])
    n = len(items)
    if n:
        gap = I(0.3)
        w = (CONTENT_W - (n - 1) * gap) // n
        h = I(3.0)
        y = CONTENT_TOP + (CONTENT_H - h) // 2 - I(0.15)
        value_fs = _fit_font(n, (72, 64, 56, 46, 38, 32))
        for i, it in enumerate(items):
            slot = S.accent(i)
            x = MARGIN + i * (w + gap)
            shapes = S.card(slide, x, y, w, h, bar_slot=slot)
            shapes.append(S.text_box(slide, x, y + I(0.3), w, I(1.3), str(it.get("value", "")), size=value_fs,
                                     bold=True, slot=slot, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE))
            shapes.append(S.text_box(slide, x + I(0.2), y + I(1.65), w - I(0.4), I(0.5), str(it.get("label", "")),
                                     size=18 if n <= 4 else 15, bold=True, slot="text", align=PP_ALIGN.CENTER))
            if it.get("sublabel"):
                shapes.append(S.text_box(slide, x + I(0.2), y + I(2.15), w - I(0.4), I(0.7), str(it["sublabel"]),
                                         size=13, slot="muted", align=PP_ALIGN.CENTER))
            reveal_group(slide, shapes)
    caption(slide, s.get("caption"), align=PP_ALIGN.CENTER)
    slide_num(slide, num)


def step_by_step(slide, s, num, t, prs):
    slide_header(slide, s.get("title", ""), s.get("subtitle"))
    steps = s.get("steps", [])
    n = len(steps)
    if n:
        cols = 2 if (s.get("two_col") or n > 5) else 1
        per_col = math.ceil(n / cols)
        colgap = I(0.4)
        w = (CONTENT_W - (cols - 1) * colgap) // cols
        row_h = min(I(1.15), CONTENT_H // per_col)
        top = CONTENT_TOP + (CONTENT_H - per_col * row_h) // 2
        d = min(I(0.58), row_h - I(0.25))
        for c in range(cols):
            count = min(per_col, n - c * per_col)
            if count > 1:
                x = MARGIN + c * (w + colgap) + d // 2
                S.rect(slide, x - I(0.015), top + row_h // 2, I(0.03), (count - 1) * row_h, slot="muted", alpha=0.45)
        for i, st in enumerate(steps):
            slot = S.accent(i)
            c, r = divmod(i, per_col)
            x = MARGIN + c * (w + colgap)
            y = top + r * row_h
            shapes = [S.badge(slide, x + d // 2, y + row_h // 2, d, str(i + 1), slot=slot, size=15)]
            box = slide.shapes.add_textbox(x + d + I(0.25), y, w - d - I(0.3), row_h)
            S.shape_text(box, [st.get("title", ""), st.get("body", "") or st.get("text", "")], size=14,
                         slot="muted", anchor=MSO_ANCHOR.MIDDLE, inset=0.02, first_size=18, first_slot="text")
            shapes.append(box)
            reveal_group(slide, shapes)
    slide_num(slide, num)


def checklist(slide, s, num, t, prs):
    slide_header(slide, s.get("title", ""), s.get("subtitle"))
    items = s.get("items", [])
    n = len(items)
    marks = {"done": "✓", "fail": "✗", "warn": "!", "todo": "○"}
    if n:
        cols = 2 if (s.get("two_col") or n > 6) else 1
        per_col = math.ceil(n / cols)
        gap = I(0.2)
        colgap = I(0.35)
        w = (CONTENT_W - (cols - 1) * colgap) // cols
        h = min(I(1.0), (CONTENT_H - (per_col - 1) * gap) // per_col)
        top = CONTENT_TOP + (CONTENT_H - per_col * h - (per_col - 1) * gap) // 2
        for i, it in enumerate(items):
            status = it.get("status", "todo") if it.get("status") in marks else "todo"
            x = MARGIN + (i // per_col) * (w + colgap)
            y = top + (i % per_col) * (h + gap)
            shapes = S.card(slide, x, y, w, h)
            shapes.append(S.badge(slide, x + I(0.5), y + h // 2, min(I(0.5), h - I(0.25)), marks[status],
                                  rgb=S.STATUS_RGB[status], text_slot="bg", size=15))
            box = slide.shapes.add_textbox(x + I(0.95), y, w - I(1.1), h)
            S.shape_text(box, [it.get("label", ""), it.get("detail", "")], size=13, slot="muted",
                         anchor=MSO_ANCHOR.MIDDLE, inset=0.02, first_size=17, first_slot="text")
            shapes.append(box)
            reveal_group(slide, shapes)
    slide_num(slide, num)


def person_grid(slide, s, num, t, prs):
    slide_header(slide, s.get("title", ""), s.get("subtitle"))
    people = s.get("people", [])
    n = len(people)
    if n:
        cols = int(s.get("cols") or min(n, 4))
        rows = math.ceil(n / cols)
        gap = I(0.3)
        w = (CONTENT_W - (cols - 1) * gap) // cols
        h = min(I(3.6), (CONTENT_H - (rows - 1) * gap) // rows)
        top = CONTENT_TOP + (CONTENT_H - rows * h - (rows - 1) * gap) // 2
        d = min(I(1.3), h // 3)
        for i, p in enumerate(people):
            slot = S.accent(i)
            x = MARGIN + (i % cols) * (w + gap)
            y = top + (i // cols) * (h + gap)
            shapes = S.card(slide, x, y, w, h, bar_slot=slot)
            cx, cy = x + w // 2, y + I(0.3) + d // 2
            avatar = _avatar(slide, p.get("avatar") or p.get("image"), cx, cy, d, slot)
            if avatar is None:
                name = p.get("name", "")
                initials = "".join(part[0].upper() for part in name.split()[:2]) or "?"
                avatar = S.badge(slide, cx, cy, d, initials, slot=slot, size=24)
            shapes.append(avatar)
            box = slide.shapes.add_textbox(x + I(0.2), cy + d // 2 + I(0.1), w - I(0.4), h - d - I(0.5))
            S.shape_text(box, [p.get("name", ""), p.get("role", ""), p.get("detail", "")], size=13,
                         slot="muted", align=PP_ALIGN.CENTER, inset=0.02, first_size=18, first_slot="text")
            if len(box.text_frame.paragraphs) > 1 and box.text_frame.paragraphs[1].runs:
                S.color_run(box.text_frame.paragraphs[1].runs[0], slot)
            shapes.append(box)
            reveal_group(slide, shapes)
    slide_num(slide, num)


def _avatar(slide, ref, cx, cy, d, slot):
    path = asset_path(ref) if ref else None
    if path is None:
        return None
    ring = S.oval(slide, cx, cy, d + I(0.08), slot=slot)
    if path.suffix.lower() == ".svg":
        inner = S.oval(slide, cx, cy, d, slot="surface")
        icon = place_icon(slide, ref, cx - d * 0.33, cy - d * 0.33, d * 0.66, slot)
        return S.group(slide, [ring, inner, icon])
    png = image_ref_to_png_buf(str(path), None)
    if png is None:
        ring._element.getparent().remove(ring._element)
        return None
    return S.group(slide, [ring, S.picture_in_circle(slide, png, cx, cy, d)])


def icon_grid(slide, s, num, t, prs):
    slide_header(slide, s.get("title", ""), s.get("subtitle"))
    items = s.get("items", [])
    n = len(items)
    if n:
        cols = int(s.get("cols") or min(n, 4))
        rows = math.ceil(n / cols)
        gap = I(0.3)
        w = (CONTENT_W - (cols - 1) * gap) // cols
        h = min(I(2.6), (CONTENT_H - I(0.5) - (rows - 1) * gap) // rows)
        top = CONTENT_TOP + (CONTENT_H - I(0.5) - rows * h - (rows - 1) * gap) // 2
        d = min(I(1.15), h // 2)
        for i, it in enumerate(items):
            slot = S.accent(i)
            x = MARGIN + (i % cols) * (w + gap)
            y = top + (i // cols) * (h + gap)
            cx, cy = x + w // 2, y + d // 2 + I(0.1)
            label = it.get("label", "")
            shapes = icon_or_badge(slide, it.get("icon_file") or it.get("icon_name"), cx, cy, d,
                                   (label[:1] or "?").upper(), slot)
            sub = it.get("text") or it.get("sublabel") or ""
            if not sub and it.get("sublabels"):
                sub = it["sublabels"][0] if isinstance(it["sublabels"], list) else str(it["sublabels"])
            box = slide.shapes.add_textbox(x, cy + d // 2 + I(0.12), w, h - d - I(0.2))
            S.shape_text(box, [label, sub], size=13, slot="muted", align=PP_ALIGN.CENTER, inset=0.02,
                         first_size=17, first_slot="text")
            shapes.append(box)
            reveal_group(slide, shapes)
    caption(slide, s.get("caption"), align=PP_ALIGN.CENTER)
    slide_num(slide, num)


def icon_flow(slide, s, num, t, prs):
    slide_header(slide, s.get("title", ""), s.get("subtitle"))
    rows = s.get("rows", [])
    if rows:
        avail = CONTENT_H - (I(0.45) if s.get("caption") else 0)
        row_h = avail // len(rows)
        k = 0
        for r, row in enumerate(rows):
            items = row.get("items", [])
            arrows = row.get("arrows", [])
            n = len(items)
            if not n:
                continue
            slot_w = CONTENT_W // n
            d = min(I(1.15), row_h // 2)
            cy = CONTENT_TOP + r * row_h + d // 2 + I(0.15)
            for i, it in enumerate(items):
                slot = S.accent(k)
                k += 1
                cx = MARGIN + i * slot_w + slot_w // 2
                shapes = icon_or_badge(slide, it.get("icon_file") or it.get("icon_name"), cx, cy, d,
                                       str(k), slot)
                box = slide.shapes.add_textbox(cx - slot_w // 2 + I(0.1), cy + d // 2 + I(0.08),
                                               slot_w - I(0.2), I(0.8))
                S.shape_text(box, [it.get("label", ""), it.get("sublabel", "")], size=12, slot="muted",
                             align=PP_ALIGN.CENTER, inset=0.02, first_size=16, first_slot="text")
                shapes.append(box)
                if i > 0:
                    x1 = cx - slot_w + d // 2 + I(0.12)
                    x2 = cx - d // 2 - I(0.12)
                    shapes.append(S.arrow(slide, x1, cy, x2, cy, slot="muted"))
                    if i - 1 < len(arrows) and arrows[i - 1]:
                        shapes.append(S.text_box(slide, x1, cy - I(0.38), x2 - x1, I(0.3), arrows[i - 1],
                                                 size=11, slot="muted", align=PP_ALIGN.CENTER))
                reveal_group(slide, shapes)
    caption(slide, s.get("caption"), y=CONTENT_BOTTOM - I(0.4), align=PP_ALIGN.CENTER)
    slide_num(slide, num)


def flow(slide, s, num, t, prs):
    slide_header(slide, s.get("title", ""), s.get("subtitle"))
    steps = s.get("steps", [])[:6]
    n = len(steps)
    body = str(s.get("body", s.get("message", "")) or "").strip()
    if n:
        gap = I(0.45)
        w = (CONTENT_W - (n - 1) * gap) // n
        h = I(2.6) if body else I(3.4)
        y = CONTENT_TOP + I(0.35)
        for i, st in enumerate(steps):
            slot = S.accent(i)
            x = MARGIN + i * (w + gap)
            shapes = S.card(slide, x, y, w, h, bar_slot=slot)
            shapes.append(S.badge(slide, x + I(0.5), y + I(0.55), I(0.55), str(i + 1), slot=slot, size=15))
            label = st.get("label", st.get("title", f"Step {i + 1}"))
            shapes.append(S.text_box(slide, x + I(0.9), y + I(0.25), w - I(1.05), I(0.6), label, size=18,
                                     bold=True, slot=slot, anchor=MSO_ANCHOR.MIDDLE))
            items = st.get("bullets") or []
            desc = st.get("description") or st.get("text") or st.get("body") or ""
            fs = 15 if n <= 4 else 13
            if desc and not items:
                shapes.append(S.text_box(slide, x + I(0.25), y + I(1.0), w - I(0.45), h - I(1.15), desc,
                                         size=fs, slot="text"))
            else:
                shapes.append(S.bullet_list(slide, items + ([desc] if desc else []), x + I(0.25), y + I(1.0),
                                            w - I(0.45), h - I(1.15), size=fs - 1, bullet_slot=slot, space_pt=6))
            if i:
                shapes.append(S.arrow(slide, x - gap + I(0.06), y + h // 2, x - I(0.06), y + h // 2,
                                      slot="muted", width_pt=2.25))
            reveal_group(slide, shapes)
        if body:
            by = y + h + I(0.35)
            bh = min(CONTENT_BOTTOM - by, I(1.1))
            shapes = S.card(slide, MARGIN, by, CONTENT_W, bh, bar_slot="accent1", bar="left", shadow=False)
            shapes.append(S.text_box(slide, MARGIN + I(0.3), by, CONTENT_W - I(0.5), bh, body,
                                     size=16, slot="text", anchor=MSO_ANCHOR.MIDDLE))
            reveal_group(slide, shapes)
    slide_num(slide, num)


def _adapt_stages(s, takeaway_keys):
    steps = []
    for i, item in enumerate(s.get("items", [])):
        label = item.get("label") or item.get("title") or item.get("name") or f"Stage {i + 1}"
        lines = [str(v) for v in (item.get("stage"), item.get("sublabel"), item.get("text"), item.get("body")) if v]
        steps.append({"label": label, "bullets": lines[:2]})
    body = next((s.get(k) for k in takeaway_keys if s.get(k)), "")
    return {"title": s.get("title", ""), "subtitle": s.get("subtitle"), "steps": steps, "body": body}


def journey(slide, s, num, t, prs):
    flow(slide, _adapt_stages(s, ("caption",)), num, t, prs)


def progression(slide, s, num, t, prs):
    flow(slide, _adapt_stages(s, ("takeaway", "body", "caption")), num, t, prs)


def image_text(slide, s, num, t, prs):
    """Visual (Mermaid or image) + ONE text frame, so subtitle, body and bullets never overlap."""
    slide_header(slide, s.get("title", ""), None)
    gap = I(0.4)
    w = (CONTENT_W - gap) // 2
    right = (s.get("image_side") or "left").lower() == "right"
    vis_x, text_x = (MARGIN + w + gap, MARGIN) if right else (MARGIN, MARGIN + w + gap)
    visual = None
    if s.get("mermaid"):
        png = render_mermaid_to_png(s["mermaid"], t, width=1400, height=1000)
        visual = _fit(slide, png, vis_x, CONTENT_TOP, w, CONTENT_H) if png is not None else None
    if visual is None and s.get("image"):
        png = image_ref_to_png_buf(s["image"], STATE["json_dir"])
        visual = _fit(slide, png, vis_x, CONTENT_TOP, w, CONTENT_H) if png is not None else None
    if visual is None:  # no visual: give the text the whole width instead of a placeholder
        text_x, w = MARGIN, CONTENT_W
    box = slide.shapes.add_textbox(text_x, CONTENT_TOP + I(0.1), w, CONTENT_H - I(0.1))
    tf = box.text_frame
    tf.word_wrap = True
    first = True

    def para(text, size, bold=False, slot="text", before=0):
        nonlocal first
        p = tf.paragraphs[0] if first else tf.add_paragraph()
        first = False
        p.space_before = Pt(before)
        r = p.add_run()
        r.text = S.strip_html(text)
        r.font.size = Pt(size)
        r.font.bold = bold
        S.color_run(r, slot)
        return p

    if s.get("subtitle"):
        para(s["subtitle"], 24, bold=True, slot="accent1")
    if s.get("body"):
        para(s["body"], 17, before=8)
    for b in s.get("bullets", []):
        S.set_bullet(para(str(b), 17, before=8))
    slide_num(slide, num)


LAYOUTS = {
    "title": title, "section": section, "bullets": bullets, "two_column": two_column,
    "comparison": comparison, "timeline": timeline, "quote": quote, "key_points": key_points,
    "explain_split": explain_split, "agenda": agenda, "stats": stats, "step_by_step": step_by_step,
    "checklist": checklist, "person_grid": person_grid, "icon_grid": icon_grid, "icon_flow": icon_flow,
    "flow": flow, "journey": journey, "progression": progression, "image_text": image_text,
}
