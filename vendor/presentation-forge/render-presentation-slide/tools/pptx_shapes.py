"""pptx_shapes.py — the native shape vocabulary of the PPTX renderer.

Cards, number badges, avatars, accent bars, native bullets and native SVG icons, all
coloured with THEME SLOTS (see pptx_theme.py) so a deck re-colours from PowerPoint's
Design tab and opens the same way in PowerPoint, Keynote, Google Slides and LibreOffice.

Nothing here is SmartArt on purpose: grouped native shapes look the same, stay editable
everywhere, and do not depend on PowerPoint regenerating a diagram from its data model.
"""
from __future__ import annotations

import hashlib
import io
import re
from pathlib import Path

from lxml import etree
from pptx.enum.dml import MSO_THEME_COLOR as MTC
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.opc.package import Part
from pptx.opc.packuri import PackURI
from pptx.oxml.ns import qn
from pptx.util import Emu, Pt

SLOT = {
    "text": MTC.TEXT_1, "muted": MTC.TEXT_2, "bg": MTC.BACKGROUND_1,
    "surface": MTC.BACKGROUND_2, "accent": MTC.ACCENT_1, "accent1": MTC.ACCENT_1,
    "accent2": MTC.ACCENT_2, "accent3": MTC.ACCENT_3, "accent4": MTC.ACCENT_4,
    "accent5": MTC.ACCENT_5, "accent6": MTC.ACCENT_6,
}
ACCENTS = ("accent1", "accent2", "accent3", "accent4", "accent5", "accent6")
_SCHEME_VAL = {"text": "tx1", "muted": "tx2", "bg": "bg1", "surface": "bg2", "accent": "accent1",
               **{a: a for a in ACCENTS}}
# Status colours are semantic (green = done …), the same in every theme, like the HTML.
STATUS_RGB = {"done": "22C55E", "fail": "EF4444", "warn": "F59E0B", "todo": "94A3B8"}

A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
_SVG_EXT_URI = "{96DAC541-7B7A-43D3-8B79-37D633B846F1}"
_ASVG_NS = "http://schemas.microsoft.com/office/drawing/2016/SVG/main"


def accent(i: int) -> str:
    return ACCENTS[i % len(ACCENTS)]


# ── colour plumbing ────────────────────────────────────────────────────────────

def _color_el(slot: str | None = None, rgb: str | None = None, alpha: float | None = None):
    if rgb:
        el = etree.Element(qn("a:srgbClr"), val=rgb.lstrip("#").upper())
    else:
        el = etree.Element(qn("a:schemeClr"), val=_SCHEME_VAL.get(slot or "accent1", slot or "accent1"))
    if alpha is not None and alpha < 1:
        etree.SubElement(el, qn("a:alpha"), val=str(int(alpha * 100000)))
    return el


def _sppr(shape):
    return shape._element.spPr


def _insert_in_sppr(sppr, el, after=("a:xfrm", "a:custGeom", "a:prstGeom")):
    """Insert *el* in spPr after the last of *after* present (schema order)."""
    anchor = None
    for tag in after:
        found = sppr.find(qn(tag))
        if found is not None:
            anchor = found
    if anchor is None:
        sppr.insert(0, el)
    else:
        anchor.addnext(el)


def set_fill(shape, slot: str | None = "surface", rgb: str | None = None, alpha: float | None = None):
    sppr = _sppr(shape)
    for tag in ("a:noFill", "a:solidFill", "a:gradFill", "a:pattFill", "a:blipFill"):
        for old in sppr.findall(qn(tag)):
            sppr.remove(old)
    fill = etree.Element(qn("a:solidFill"))
    fill.append(_color_el(slot, rgb, alpha))
    _insert_in_sppr(sppr, fill)


def set_gradient(shape, slot_a: str = "accent1", slot_b: str = "accent2", angle: int = 0):
    sppr = _sppr(shape)
    for tag in ("a:noFill", "a:solidFill", "a:gradFill", "a:pattFill", "a:blipFill"):
        for old in sppr.findall(qn(tag)):
            sppr.remove(old)
    grad = etree.Element(qn("a:gradFill"), rotWithShape="1")
    gs = etree.SubElement(grad, qn("a:gsLst"))
    for pos, slot in ((0, slot_a), (100000, slot_b)):
        stop = etree.SubElement(gs, qn("a:gs"), pos=str(pos))
        stop.append(_color_el(slot))
    etree.SubElement(grad, qn("a:lin"), ang=str(angle * 60000), scaled="0")
    _insert_in_sppr(sppr, grad)


def set_line(shape, slot: str | None = None, rgb: str | None = None, alpha: float | None = None,
             width_pt: float = 0.75):
    """Outline; slot=None and rgb=None removes it."""
    sppr = _sppr(shape)
    for old in sppr.findall(qn("a:ln")):
        sppr.remove(old)
    ln = etree.Element(qn("a:ln"), w=str(int(width_pt * 12700)))
    if slot is None and rgb is None:
        etree.SubElement(ln, qn("a:noFill"))
    else:
        sf = etree.SubElement(ln, qn("a:solidFill"))
        sf.append(_color_el(slot, rgb, alpha))
    _insert_in_sppr(sppr, ln, after=("a:xfrm", "a:custGeom", "a:prstGeom", "a:noFill",
                                    "a:solidFill", "a:gradFill"))


def set_shadow(shape, alpha: float = 0.28, blur_pt: float = 10, dist_pt: float = 3):
    sppr = _sppr(shape)
    for old in sppr.findall(qn("a:effectLst")):
        sppr.remove(old)
    eff = etree.Element(qn("a:effectLst"))
    sh = etree.SubElement(eff, qn("a:outerShdw"), blurRad=str(int(blur_pt * 12700)),
                          dist=str(int(dist_pt * 12700)), dir="5400000", algn="t", rotWithShape="0")
    sh.append(_color_el(rgb="000000", alpha=alpha))
    _insert_in_sppr(sppr, eff, after=("a:xfrm", "a:custGeom", "a:prstGeom", "a:noFill",
                                     "a:solidFill", "a:gradFill", "a:ln"))


def color_run(run, slot: str | None = "text", rgb: str | None = None):
    if rgb:
        from pptx.dml.color import RGBColor
        run.font.color.rgb = RGBColor.from_string(rgb.lstrip("#").upper())
    elif slot:
        run.font.color.theme_color = SLOT[slot]


# ── text ──────────────────────────────────────────────────────────────────────

def strip_html(text) -> str:
    text = re.sub(r"<[^>]+>", "", str(text or ""))
    for a, b in (("&amp;", "&"), ("&lt;", "<"), ("&gt;", ">"), ("&nbsp;", " "), ("&#39;", "'"),
                 ("&quot;", '"'), ("&#8594;", "→"), ("&#8595;", "↓")):
        text = text.replace(a, b)
    return text.strip()


def text_box(slide, x, y, w, h, text, size=16, bold=False, italic=False, slot="text", rgb=None,
             align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP, wrap=True, inset=0.0):
    box = slide.shapes.add_textbox(int(x), int(y), int(w), int(h))
    tf = box.text_frame
    tf.word_wrap = wrap
    tf.vertical_anchor = anchor
    tf.margin_left = tf.margin_right = Emu(int(inset * 914400))
    tf.margin_top = tf.margin_bottom = Emu(int(inset * 914400 / 2))
    p = tf.paragraphs[0]
    p.alignment = align
    run = p.add_run()
    run.text = strip_html(text)
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.italic = italic
    color_run(run, slot, rgb)
    return box


def shape_text(shape, lines, size=14, bold_first=True, slot="text", align=PP_ALIGN.LEFT,
               anchor=MSO_ANCHOR.TOP, inset=0.14, first_size=None, first_slot=None):
    """Write paragraphs into an auto shape (first line bold/title by default)."""
    tf = shape.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    tf.margin_left = tf.margin_right = Emu(int(inset * 914400))
    tf.margin_top = tf.margin_bottom = Emu(int(inset * 914400 * 0.7))
    first = True
    for line in lines:
        if line is None or line == "":
            continue
        p = tf.paragraphs[0] if first else tf.add_paragraph()
        p.alignment = align
        if not first:
            p.space_before = Pt(4)
        run = p.add_run()
        run.text = strip_html(line)
        run.font.size = Pt(first_size if (first and first_size) else size)
        run.font.bold = bool(first and bold_first)
        color_run(run, first_slot if (first and first_slot) else slot)
        first = False


def set_bullet(paragraph, char: str = "•", slot: str | None = "accent1", rgb: str | None = None,
               level: int = 0, indent_in: float = 0.3):
    """Turn a paragraph into a REAL bullet (PowerPoint bullet, not a typed character)."""
    pPr = paragraph._p.get_or_add_pPr()
    pPr.set("marL", str(int(indent_in * 914400 * (level + 1))))
    pPr.set("indent", str(-int(indent_in * 914400)))
    if level:
        pPr.set("lvl", str(level))
    for tag in ("a:buClrTx", "a:buClr", "a:buSzTx", "a:buSzPct", "a:buSzPts", "a:buFontTx",
                "a:buFont", "a:buNone", "a:buAutoNum", "a:buChar", "a:buBlip"):
        for old in pPr.findall(qn(tag)):
            pPr.remove(old)
    clr = etree.Element(qn("a:buClr"))
    clr.append(_color_el(slot, rgb))
    font = etree.Element(qn("a:buFont"), typeface="Arial")
    ch = etree.Element(qn("a:buChar"), char=char)
    # schema order: lnSpc, spcBef, spcAft, buClr, buSz, buFont, buChar, tabLst, defRPr
    anchor = None
    for tag in ("a:lnSpc", "a:spcBef", "a:spcAft"):
        found = pPr.find(qn(tag))
        if found is not None:
            anchor = found
    els = [clr, font, ch]
    if anchor is None:
        for i, el in enumerate(els):
            pPr.insert(i, el)
    else:
        for el in reversed(els):
            anchor.addnext(el)


def bullet_list(slide_or_tf, items, x=None, y=None, w=None, h=None, size=18, slot="text",
                char="•", bullet_slot="accent1", bullet_rgb=None, space_pt=6):
    """Native bullet list in a new text box (or into an existing text frame)."""
    if hasattr(slide_or_tf, "shapes"):
        box = slide_or_tf.shapes.add_textbox(int(x), int(y), int(w), int(h))
        tf = box.text_frame
    else:
        box, tf = None, slide_or_tf
    tf.word_wrap = True
    first = not (tf.paragraphs and tf.paragraphs[0].runs)
    for item in items:
        p = tf.paragraphs[0] if first else tf.add_paragraph()
        first = False
        p.space_before = Pt(space_pt)
        run = p.add_run()
        run.text = strip_html(item.get("text", "") if isinstance(item, dict) else item)
        run.font.size = Pt(size)
        color_run(run, slot)
        set_bullet(p, char=char, slot=bullet_slot, rgb=bullet_rgb)
    return box


# ── shapes ────────────────────────────────────────────────────────────────────

def rect(slide, x, y, w, h, slot="accent1", rgb=None, alpha=None, rounded=False, radius=0.08):
    shp = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE if rounded else MSO_SHAPE.RECTANGLE,
                                 int(x), int(y), int(w), int(h))
    if rounded:
        shp.adjustments[0] = radius
    set_fill(shp, slot, rgb, alpha)
    set_line(shp)
    return shp


def card(slide, x, y, w, h, bar_slot: str | None = None, bar: str = "top", radius=0.06,
         shadow=True, fill_slot="surface", border=True):
    """Rounded surface card (+ optional accent bar on top or left). Returns the shapes."""
    body = rect(slide, x, y, w, h, slot=fill_slot, rounded=True, radius=radius)
    if border:
        set_line(body, slot="muted", alpha=0.35, width_pt=0.75)
    if shadow:
        set_shadow(body)
    shapes = [body]
    if bar_slot:
        t = Emu(int(0.06 * 914400))
        if bar == "left":
            shapes.append(rect(slide, x, y + Emu(int(0.12 * 914400)), t, h - Emu(int(0.24 * 914400)),
                               slot=bar_slot))
        else:
            shapes.append(rect(slide, x + Emu(int(0.12 * 914400)), y, w - Emu(int(0.24 * 914400)), t,
                               slot=bar_slot))
    return shapes


def oval(slide, cx, cy, d, slot="accent1", rgb=None, alpha=None):
    shp = slide.shapes.add_shape(MSO_SHAPE.OVAL, int(cx - d / 2), int(cy - d / 2), int(d), int(d))
    set_fill(shp, slot, rgb, alpha)
    set_line(shp)
    return shp


def badge(slide, cx, cy, d, text, slot="accent1", rgb=None, text_slot="bg", size=None):
    """Filled circle with a short centred label (step number, initials, status mark)."""
    shp = oval(slide, cx, cy, d, slot, rgb)
    tf = shp.text_frame
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    tf.word_wrap = False
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.CENTER
    run = p.add_run()
    run.text = str(text)
    run.font.bold = True
    run.font.size = Pt(size or max(9, int(d / 12700 * 0.42)))
    color_run(run, text_slot)
    return shp


def pill(slide, x, y, w, h, text, slot="accent1", text_slot="bg", size=11, alpha=None):
    shp = rect(slide, x, y, w, h, slot=slot, rounded=True, radius=0.5, alpha=alpha)
    shape_text(shp, [text], size=size, bold_first=True, slot=text_slot, align=PP_ALIGN.CENTER,
               anchor=MSO_ANCHOR.MIDDLE, inset=0.04)
    return shp


def arrow(slide, x1, y1, x2, y2, slot="muted", width_pt=1.75, alpha=None):
    """Straight connector with an arrow head at the end."""
    from pptx.enum.shapes import MSO_CONNECTOR
    con = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, int(x1), int(y1), int(x2), int(y2))
    ln = con.line._get_or_add_ln()
    for old in list(ln):
        ln.remove(old)
    ln.set("w", str(int(width_pt * 12700)))
    sf = etree.SubElement(ln, qn("a:solidFill"))
    sf.append(_color_el(slot, alpha=alpha))
    etree.SubElement(ln, qn("a:tailEnd"), type="triangle", w="med", len="med")
    return con


def group(slide, shapes, name: str | None = None):
    shapes = [s for s in shapes if s is not None]
    if not shapes:
        return None
    grp = slide.shapes.add_group_shape(shapes)
    if name:
        grp.name = name
    return grp


def send_to_back(slide, shape):
    """Move *shape* behind everything else (decorations behind the title placeholder)."""
    tree = slide.shapes._spTree
    tree.remove(shape._element)
    tree.insert(2, shape._element)  # after nvGrpSpPr + grpSpPr
    return shape


# ── icons ─────────────────────────────────────────────────────────────────────

def _recolor_svg(svg: str, rgb: str) -> str:
    """Single-colour icons: replace every explicit fill/stroke colour with *rgb*.

    Multi-colour illustrations are returned unchanged (recolouring would flatten them).
    """
    colors = {c.lower() for c in re.findall(r'(?:fill|stroke)[=:]\s*"?(#[0-9A-Fa-f]{3,8})', svg)}
    if len(colors) > 1:
        return svg
    col = "#" + rgb.lstrip("#")
    svg = re.sub(r'(fill|stroke)="(?!none)(#[0-9A-Fa-f]{3,8}|rgb\([^)]*\)|currentColor|black|white)"',
                 lambda m: f'{m.group(1)}="{col}"', svg)
    svg = re.sub(r"(fill|stroke):\s*(?!none)(#[0-9A-Fa-f]{3,8}|currentColor)", lambda m: f"{m.group(1)}:{col}", svg)
    if "fill=" not in svg and "fill:" not in svg:
        svg = re.sub(r"<svg\b", f'<svg fill="{col}"', svg, count=1)
    return svg


def add_svg_icon(slide, svg_path: Path, x, y, size, rgb: str, png_from_svg) -> object | None:
    """Insert an SVG icon as a NATIVE PowerPoint icon (svgBlip + PNG fallback).

    PowerPoint 2016+ shows the vector and lets the user recolour it or "Convert to Shape";
    older readers fall back to the PNG. *png_from_svg(svg_text, size_px)* rasterises.
    """
    try:
        svg = _recolor_svg(svg_path.read_text(encoding="utf-8", errors="replace"), rgb)
    except OSError:
        return None
    png = png_from_svg(svg, 256)
    if png is None:
        return None
    pic = slide.shapes.add_picture(png, int(x), int(y), int(size), int(size))
    try:
        package = slide.part.package
        blob = svg.encode("utf-8")
        cache = package.__dict__.setdefault("_forge_svg_parts", {})
        key = hashlib.sha1(blob).hexdigest()
        svg_part = cache.get(key)
        if svg_part is None:  # one media part per distinct SVG, shared by every slide using it
            partname = package.next_partname("/ppt/media/image%d.svg")
            svg_part = Part(PackURI(str(partname)), "image/svg+xml", package, blob)
            cache[key] = svg_part
        rid = slide.part.relate_to(svg_part, RT.IMAGE)
        blip = pic._element.find(".//" + qn("a:blip"))
        ext_lst = blip.find(qn("a:extLst"))
        if ext_lst is None:
            ext_lst = etree.SubElement(blip, qn("a:extLst"))
        ext = etree.SubElement(ext_lst, qn("a:ext"), uri=_SVG_EXT_URI)
        svg_blip = etree.SubElement(ext, "{%s}svgBlip" % _ASVG_NS, nsmap={"asvg": _ASVG_NS})
        svg_blip.set(qn("r:embed"), rid)
    except Exception:  # noqa: BLE001 — the PNG icon alone is still a correct slide
        pass
    return pic


def picture_in_circle(slide, png_buf: io.BytesIO, cx, cy, d):
    """Picture cropped to a circle (avatar)."""
    pic = slide.shapes.add_picture(png_buf, int(cx - d / 2), int(cy - d / 2), int(d), int(d))
    geom = pic._element.spPr.find(qn("a:prstGeom"))
    if geom is not None:
        geom.set("prst", "ellipse")
    return pic
