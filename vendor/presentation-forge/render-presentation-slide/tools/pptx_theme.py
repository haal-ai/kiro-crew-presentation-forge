"""pptx_theme.py — a real PowerPoint theme (colours + fonts) built from the deck theme.

Every renderer colour is a THEME SLOT (accent1, tx2, bg1 …), never a fixed RGB, so a
deck stays re-colourable from PowerPoint's Design tab. The slots only look right when
the file's theme carries the deck palette; the python-pptx default template ships the
2007 "Office" palette (white background, 4F81BD blue), which is why ``--theme dark``
used to produce white slides. This module generates ``ppt/theme/theme1.xml`` from the
palette below, using the standard python-pptx template (format scheme and effects).
An explicitly configured private template can replace it for custom output.

Theme slot convention:

    dk1 (Text 1)        = body text        lt1 (Background 1) = slide background
    dk2 (Text 2)        = muted text       lt2 (Background 2) = card / surface fill
    accent1             = primary accent   accent2 … accent6  = series colours
    hlink / folHlink    = link colours

So on a dark deck "Text 1" is light and "Background 1" is dark — PowerPoint's names
are only slot names.
"""
from __future__ import annotations

import re
from pathlib import Path
from portable_assets import custom_theme, normalize_theme

TOOLS_DIR = Path(__file__).resolve().parent
TEMPLATE = None

# Keys: dk1 lt1 dk2 lt2 accent1..6 hlink folHlink, plus "line" (card border, not a slot).
# Values mirror render_html.py THEMES / CSS so HTML and PPTX look like the same deck.
PALETTES = {'dark': {'dk1': 'F1F5F9',
          'lt1': '0F172A',
          'dk2': '94A3B8',
          'lt2': '1E293B',
          'accent1': '38BDF8',
          'accent2': '818CF8',
          'accent3': '34D399',
          'accent4': 'FBBF24',
          'accent5': 'F472B6',
          'accent6': '2DD4BF',
          'hlink': '38BDF8',
          'folHlink': '818CF8',
          'line': '334155'},
 'light': {'dk1': '0F172A',
           'lt1': 'F8FAFC',
           'dk2': '475569',
           'lt2': 'FFFFFF',
           'accent1': '1D4ED8',
           'accent2': '7C3AED',
           'accent3': '059669',
           'accent4': 'D97706',
           'accent5': 'DB2777',
           'accent6': '0D9488',
           'hlink': '1D4ED8',
           'folHlink': '7C3AED',
           'line': 'CBD5E1'},
 'high-contrast': {'dk1': 'FFFFFF',
                   'lt1': '000000',
                   'dk2': 'FFFFFF',
                   'lt2': '111111',
                   'accent1': 'FFFF00',
                   'accent2': '00FFFF',
                   'accent3': '00FF00',
                   'accent4': 'FF9900',
                   'accent5': 'FF66FF',
                   'accent6': '66CCFF',
                   'hlink': 'FFFF00',
                   'folHlink': '00FFFF',
                   'line': 'FFFF00'},
 'default': {'dk1': '1A1A2E',
             'lt1': 'FFFFFF',
             'dk2': '475569',
             'lt2': 'F0F6FF',
             'accent1': '0078D4',
             'accent2': '00B4D8',
             'accent3': '16A34A',
             'accent4': 'F59E0B',
             'accent5': 'DB2777',
             'accent6': '7C3AED',
             'hlink': '0078D4',
             'folHlink': '7C3AED',
             'line': 'D6E4F5'},
 'warm': {'dk1': '2D2D2D',
          'lt1': 'FFFBF0',
          'dk2': '4E342E',
          'lt2': 'FFF3E0',
          'accent1': 'E65100',
          'accent2': 'FF8F00',
          'accent3': '6D8B3D',
          'accent4': 'B23A48',
          'accent5': '8D6E63',
          'accent6': '00838F',
          'hlink': 'E65100',
          'folHlink': '8D6E63',
          'line': 'F3D9B1'},
 'corporate': {'dk1': '212121',
               'lt1': 'F5F5F5',
               'dk2': '37474F',
               'lt2': 'FFFFFF',
               'accent1': '1565C0',
               'accent2': '0277BD',
               'accent3': '2E7D32',
               'accent4': 'EF6C00',
               'accent5': '6A1B9A',
               'accent6': '00838F',
               'hlink': '1565C0',
               'folHlink': '6A1B9A',
               'line': 'CFD8DC'}}
PALETTES["custom"] = dict(PALETTES["light"])
PALETTES["custom"].update(custom_theme().get('slots', {}))

_SLOTS = ("dk1", "lt1", "dk2", "lt2", "accent1", "accent2", "accent3",
          "accent4", "accent5", "accent6", "hlink", "folHlink")
FONT_MAJOR = "Aptos Display"
FONT_MINOR = "Aptos"


def palette(name: str) -> dict[str, str]:
    return PALETTES.get(name, PALETTES["dark"])


def is_dark(name: str) -> bool:
    bg = palette(name)["lt1"]
    r, g, b = (int(bg[i:i + 2], 16) for i in (0, 2, 4))
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) < 140


def color_scheme_xml(name: str) -> str:
    pal = palette(name)
    label = "Presentation Forge " + name.replace("-", " ").title()
    body = "".join(f"<a:{slot}><a:srgbClr val=\"{pal[slot]}\"/></a:{slot}>" for slot in _SLOTS)
    return f'<a:clrScheme name="{label}">{body}</a:clrScheme>'


def theme_xml(name: str, template: Path | None = None) -> bytes:
    """theme1.xml for *name*: the template's structure with the palette and Aptos fonts."""
    supplied = custom_theme().get("xml") if name == "custom" and template is None else None
    if supplied:
        xml = str(supplied)
    elif template is not None:
        xml = Path(template).read_text(encoding="utf-8")
    else:
        from pptx import Presentation
        part = next(p for p in Presentation().part.package.iter_parts() if str(p.partname).startswith("/ppt/theme/"))
        xml = part.blob.decode("utf-8")
    xml, n = re.subn(r"<a:clrScheme\b[^>]*>.*?</a:clrScheme>", color_scheme_xml(name), xml,
                     count=1, flags=re.S)
    if n != 1:
        raise ValueError(f"no <a:clrScheme> in {template}")
    xml = re.sub(r'(<a:theme\b[^>]*\bname=")[^"]*(")',
                 lambda m: m.group(1) + "Presentation Forge " + name + m.group(2), xml, count=1)
    xml = re.sub(r'(<a:majorFont><a:latin typeface=")[^"]*(")',
                 lambda m: m.group(1) + FONT_MAJOR + m.group(2), xml, count=1)
    xml = re.sub(r'(<a:minorFont><a:latin typeface=")[^"]*(")',
                 lambda m: m.group(1) + FONT_MINOR + m.group(2), xml, count=1)
    return xml.encode("utf-8")
