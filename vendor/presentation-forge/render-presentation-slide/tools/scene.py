"""Editable spatial compositions shared by the HTML and PowerPoint renderers.

A scene describes meaning and geometry, not executable HTML or JavaScript.
Coordinates use a 1280 x 720 authoring stage. Existing layouts are unchanged.
"""
from __future__ import annotations

import html
import base64
import io
import json
import math
import re
from pathlib import Path

W, H = 1280, 720
IDENTIFIER = re.compile(r'^[A-Za-z][A-Za-z0-9_-]{0,63}$')
COLORS = {'bg', 'ink', 'muted', 'accent', 'accent2', 'surface', 'line', 'paper', 'navy', 'signal', 'violet', 'on_accent', 'none'}
KINDS = {'text', 'rect', 'ellipse', 'node', 'edge', 'image'}


def palette(theme: dict, surface: str = 'dark') -> dict:
    def value(*keys, default):
        return '#' + str(next((theme[k] for k in keys if theme.get(k)), default)).lstrip('#')
    p = {'bg': value('bg', 'bg_color', default='000835'),
         'ink': value('text', 'text_color', default='ffffff'),
         'muted': value('subheading', 'subheading_color', default='c5d5f9'),
         'accent': value('accent', default='3a8bff'),
         'accent2': value('accent2', default='c5d5f9'),
         'surface': value('card', 'card_bg', default='101d50'),
         'line': '#64769c', 'paper': '#f3f6fc', 'navy': '#061248',
         'signal': '#16836b', 'violet': '#b650ff', 'on_accent': '#ffffff', 'none': 'none'}
    if surface == 'light':
        p.update(bg='#f3f6fc', ink='#061248', muted='#405174', surface='#e4ebf8',
                 accent='#075ad9', accent2='#183f8a', line='#64769c')
    elif surface == 'accent':
        p.update(bg='#075ad9', ink='#ffffff', muted='#e2edff', surface='#0646a9',
                 accent='#ffffff', accent2='#c5d5f9', line='#c5d5f9')
    return p


def scene_palette(s, theme):
    p = palette(theme, s.get('surface', 'dark'))
    p.update(s.get('palette', {}))
    return p


def image_bytes(e):
    source = e.get('src', '')
    if e.get('icon_file'):
        if not isinstance(e['icon_file'], str) or source or not re.fullmatch(r'brand-[a-z]+', e['icon_file']):
            raise ValueError('scene: choose either an embedded source or a bundled brand icon')
        path=Path(__file__).parent.parent/'icons/brands'/f"{e['icon_file']}.png"
        if not path.is_file():raise ValueError('scene: bundled brand icon not found')
        source='data:image/png;base64,'+base64.b64encode(path.read_bytes()).decode()
    if not isinstance(source, str) or not re.fullmatch(r'data:image/(?:png|jpeg);base64,[A-Za-z0-9+/=]+', source) or len(source) > 8_000_000:
        raise ValueError('scene: image must be an embedded PNG or JPEG under 8 MB')
    try:
        data = base64.b64decode(source.split(',', 1)[1], validate=True)
        from PIL import Image
        with Image.open(io.BytesIO(data)) as image:
            if image.format not in {'PNG', 'JPEG'}:
                raise ValueError('unsupported image format')
            image.verify()
        return data
    except Exception as exc:
        raise ValueError('scene: invalid embedded image') from exc


def validate_scene(s: dict) -> None:
    if s.get('surface', 'dark') not in {'dark', 'light', 'accent'}:
        raise ValueError('scene: surface must be dark, light or accent')
    custom = s.get('palette', {})
    if not isinstance(custom, dict) or any(k not in COLORS - {'none'} or not isinstance(v, str) or not re.fullmatch(r'#[0-9A-Fa-f]{6}', v) for k, v in custom.items()):
        raise ValueError('scene: palette requires semantic tokens and six-digit hex colours')
    if s.get('font', 'Arial') not in {'Arial', 'Aptos'}:
        raise ValueError('scene: unsupported font')
    elements = s.get('elements', [])
    if not isinstance(elements, list) or not 1 <= len(elements) <= 100:
        raise ValueError('scene: expected 1 to 100 elements')
    ids = set()
    continuity_ids = set()
    for e in elements:
        if not isinstance(e, dict):
            raise ValueError('scene: elements must be objects')
        ident = e.get('id', '')
        if not isinstance(ident, str) or not IDENTIFIER.fullmatch(ident) or ident in ids:
            raise ValueError(f'scene: invalid or duplicate element id {ident!r}')
        ids.add(ident)
        if 'continuity' in e:
            key=e['continuity']
            if not isinstance(key,str) or not IDENTIFIER.fullmatch(key) or key in continuity_ids:
                raise ValueError('scene: invalid or duplicate continuity identifier')
            continuity_ids.add(key)
        if not isinstance(e.get('kind'), str) or e.get('kind') not in KINDS:
            raise ValueError(f'scene: unsupported kind for {ident}')
        if e['kind'] == 'image':
            image_bytes(e)
        for key in ('fill', 'color', 'stroke'):
            if key in e and (not isinstance(e[key], str) or e[key] not in COLORS):
                raise ValueError(f'scene: unknown {key} token for {ident}')
        for key in ('font_size', 'stroke_width', 'radius'):
            if key in e and (not isinstance(e[key], (int, float)) or
                             isinstance(e[key], bool) or not math.isfinite(e[key]) or e[key] < 0):
                raise ValueError(f'scene: invalid {key} for {ident}')
        if e.get('color') == 'none':
            raise ValueError(f'scene: text/edge colour cannot be none for {ident}')
        if e.get('align', 'left') not in {'left', 'center', 'right'}:
            raise ValueError(f'scene: invalid alignment for {ident}')
        if e['kind'] != 'edge':
            for key in ('x', 'y', 'w', 'h'):
                v = e.get(key)
                if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
                    raise ValueError(f'scene: invalid {key} for {ident}')
            pad = e.get('padding', 18 if e['kind'] == 'node' else 0)
            if isinstance(pad, bool) or not isinstance(pad, (int, float)) or not math.isfinite(pad) or pad < 0 or 2*pad >= min(e['w'],e['h']):
                raise ValueError(f'scene: invalid padding for {ident}')
            if e['w'] <= 0 or e['h'] <= 0 or e['x'] < 0 or e['y'] < 0 or e['x']+e['w'] > W or e['y']+e['h'] > H:
                raise ValueError(f'scene: element {ident} outside {W}x{H} stage')
    nodes = {e['id']: e for e in elements if e['kind'] != 'edge'}
    for e in elements:
        if e['kind'] == 'edge':
            if not isinstance(e.get('from'), str) or not isinstance(e.get('to'), str) or e.get('from') not in nodes or e.get('to') not in nodes:
                raise ValueError(f'scene: edge {e["id"]} refers to a missing node')
            for side in ('from_side', 'to_side'):
                if e.get(side, 'right' if side == 'from_side' else 'left') not in {'left', 'right', 'top', 'bottom'}:
                    raise ValueError(f'scene: invalid anchor on {e["id"]}')
    beats = s.get('beats', [])
    if not isinstance(beats, list) or len(beats) > 12:
        raise ValueError('scene: expected at most 12 explanation beats')
    for beat in beats:
        if not isinstance(beat, dict) or not isinstance(beat.get('label'), str):
            raise ValueError('scene: each beat needs a label')
        if not isinstance(beat.get('focus', []), list) or any(not isinstance(x, str) or x not in ids for x in beat.get('focus', [])):
            raise ValueError('scene: explanation focus refers to a missing element')


def anchors(e: dict, nodes: dict) -> tuple:
    def point(ident, side):
        n = nodes[ident]
        return {'left': (n['x'], n['y']+n['h']/2),
                'right': (n['x']+n['w'], n['y']+n['h']/2),
                'top': (n['x']+n['w']/2, n['y']),
                'bottom': (n['x']+n['w']/2, n['y']+n['h'])}[side]
    return (*point(e['from'], e.get('from_side', 'right')),
            *point(e['to'], e.get('to_side', 'left')))


def render_html(s: dict, num: int, theme: dict) -> str:
    validate_scene(s)
    authored_palette = scene_palette(s, theme)
    variables = ';'.join(f'--scene-{key}:{value}' for key, value in authored_palette.items())
    p = {key: f'var(--scene-{key})' for key in authored_palette}
    p['none'] = 'none'
    esc = lambda v: html.escape(str(v), quote=True)
    nodes = {e['id']: e for e in s['elements'] if e['kind'] != 'edge'}
    parts = []
    for e in s['elements']:
        ident, kind = esc(e['id']), e['kind']
        color = p[e.get('color', 'ink')]
        fill = p[e.get('fill', 'surface')]
        stroke = p[e.get('stroke', 'none')]
        sw = e.get('stroke_width', 2)
        continuity = f' data-continuity="{esc(e["continuity"])}"' if e.get('continuity') else ''
        common = f'class="scene-object" data-object="{ident}"' + continuity
        tip = f'<title>{esc(e["description"])}</title>' if e.get('description') else ''
        if kind == 'edge':
            x1, y1, x2, y2 = anchors(e, nodes)
            color = p[e.get('color', 'accent')]
            parts.append(f'<g {common}>{tip}<path d="M{x1},{y1} L{x2},{y2}" fill="none" stroke="{color}" stroke-width="{sw}" marker-end="url(#scene-arrow-{num})"/></g>')
            continue
        x, y, w, h = (e[k] for k in ('x', 'y', 'w', 'h'))
        shape = ''
        if kind == 'image':
            shape = f'<image x="{x}" y="{y}" width="{w}" height="{h}" href="{esc(e.get("src") or ("data:image/png;base64,"+base64.b64encode(image_bytes(e)).decode()))}" preserveAspectRatio="xMidYMid meet"/>'
        if kind in {'rect', 'node'}:
            shape = f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{e.get("radius", 10 if kind == "node" else 0)}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>'
        elif kind == 'ellipse':
            shape = f'<ellipse cx="{x+w/2}" cy="{y+h/2}" rx="{w/2}" ry="{h/2}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>'
        text = ''
        if kind == 'text' or e.get('text'):
            pad = e.get('padding', 18 if kind == 'node' else 0)
            size = e.get('font_size', 26)
            weight = 700 if e.get('bold') else 400
            content = esc(e.get('text', '')).replace('\n', '<br/>')
            text = f'<foreignObject x="{x+pad}" y="{y+pad}" width="{w-2*pad}" height="{h-2*pad}"><div xmlns="http://www.w3.org/1999/xhtml" class="scene-text" style="font-size:{size}px;font-weight:{weight};color:{color};text-align:{e.get("align", "left")}">{content}</div></foreignObject>'
        parts.append(f'<g {common}>{tip}{shape}{text}</g>')
    beats = esc(json.dumps(s.get('beats', []), ensure_ascii=False))
    controls = ''
    if s.get('beats'):
        controls = '<div class="scene-controls"><button type="button" data-scene-action="previous" aria-label="Previous explanation step">←</button><span class="scene-step" aria-live="polite"></span><button type="button" data-scene-action="next" aria-label="Next explanation step">→</button><button type="button" data-scene-action="overview">Overview</button></div>'
    css = Path(__file__).with_name('scene.css').read_text()
    js = Path(__file__).with_name('scene_runtime.js').read_text()
    return f'''<style>{css}</style><div class="pf-scene" data-beats="{beats}" style="--scene-font:{s.get('font', 'Arial')};{variables}"><svg class="scene-stage" viewBox="0 0 {W} {H}" role="img" aria-label="{esc(s.get('title', 'Diagram'))}"><title>{esc(s.get('title', 'Diagram'))}</title><defs><marker id="scene-arrow-{num}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0 L10 5 L0 10 Z" fill="context-stroke"/></marker></defs>{''.join(parts)}</svg>{controls}</div><script>{js}</script>'''


def render_pptx(slide, s: dict, num: int, theme: dict, prs):
    """Full diagram exported as native, editable shapes. No browser required."""
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE, MSO_CONNECTOR
    from pptx.enum.text import PP_ALIGN, MSO_AUTO_SIZE
    from pptx.util import Pt
    from pptx.oxml.xmlchemy import OxmlElement

    validate_scene(s)
    p = scene_palette(s, theme)
    rgb = lambda token: RGBColor.from_string(p[token].lstrip('#'))
    sx, sy = prs.slide_width/W, prs.slide_height/H
    slide.background.fill.solid()
    slide.background.fill.fore_color.rgb = rgb('bg')
    title = slide.shapes.title
    if title is not None:
        title._element.getparent().remove(title._element)
    nodes = {e['id']: e for e in s['elements'] if e['kind'] != 'edge'}
    shapes = {}
    connections = []
    for e in s['elements']:
        kind = e['kind']
        if kind == 'edge':
            x1, y1, x2, y2 = anchors(e, nodes)
            shape = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, int(x1*sx), int(y1*sy), int(x2*sx), int(y2*sy))
            shape.line.color.rgb = rgb(e.get('color', 'accent'))
            shape.line.width = Pt(e.get('stroke_width', 2)*0.75)
            arrow = OxmlElement('a:tailEnd')
            arrow.set('type', 'triangle')
            shape.line._get_or_add_ln().append(arrow)
            connections.append((shape, e))
        else:
            x, y, w, h = (int(e[k]*(sx if k in {'x','w'} else sy)) for k in ('x','y','w','h'))
            if kind == 'image':
                shape = slide.shapes.add_picture(io.BytesIO(image_bytes(e)), x, y, w, h)
            elif kind == 'text':
                shape = slide.shapes.add_textbox(x, y, w, h)
            else:
                typ = MSO_SHAPE.OVAL if kind == 'ellipse' else MSO_SHAPE.ROUNDED_RECTANGLE if e.get('radius', 10 if kind == 'node' else 0) else MSO_SHAPE.RECTANGLE
                shape = slide.shapes.add_shape(typ, x, y, w, h)
                if typ == MSO_SHAPE.ROUNDED_RECTANGLE:
                    shape.adjustments[0] = min(.15, e.get('radius', 10)/max(1, min(e['w'], e['h'])))
                if e.get('fill', 'surface') == 'none': shape.fill.background()
                else:
                    shape.fill.solid()
                    shape.fill.fore_color.rgb = rgb(e.get('fill', 'surface'))
                if e.get('stroke', 'none') == 'none': shape.line.fill.background()
                else:
                    shape.line.color.rgb = rgb(e['stroke'])
                    shape.line.width = Pt(e.get('stroke_width', 2)*.75)
            if kind == 'text' or e.get('text'):
                frame = shape.text_frame
                frame.clear()
                frame.word_wrap = True
                frame.auto_size = MSO_AUTO_SIZE.NONE
                pad = e.get('padding', 18 if kind == 'node' else 0)
                frame.margin_left = frame.margin_right = int(pad*sx)
                frame.margin_top = frame.margin_bottom = int(pad*sy)
                for j, line in enumerate(str(e.get('text', '')).split('\n')):
                    paragraph = frame.paragraphs[0] if j == 0 else frame.add_paragraph()
                    paragraph.text = line
                    paragraph.alignment = {'left':PP_ALIGN.LEFT, 'center':PP_ALIGN.CENTER, 'right':PP_ALIGN.RIGHT}[e.get('align', 'left')]
                    paragraph.line_spacing = 1.15
                    paragraph.space_after = Pt(0)
                    paragraph.font.name = s.get('font', 'Arial')
                    paragraph.font.size = Pt(e.get('font_size', 26)*.75)
                    paragraph.font.bold = bool(e.get('bold'))
                    paragraph.font.color.rgb = rgb(e.get('color', 'ink'))
        shape.name = f'scene:{e["id"]}'
        shapes[e['id']] = shape
    sites = {'top': 0, 'left': 1, 'bottom': 2, 'right': 3}
    for connector, edge in connections:
        # Attach endpoints after all objects exist, including forward references.
        for endpoint, key, default in [('begin', 'from', 'right'), ('end', 'to', 'left')]:
            node = nodes[edge[key]]
            if node['kind'] in {'rect', 'node', 'ellipse'}:
                side = edge.get(key + '_side', default)
                getattr(connector, endpoint + '_connect')(shapes[edge[key]], sites[side])
                if node['kind'] == 'ellipse':
                    # python-pptx moves endpoints using rectangle geometry only.
                    # Keep those cardinal coordinates but store the oval's native
                    # eight-site index so Office does not reroute to a different side.
                    props = connector._element.nvCxnSpPr.cNvCxnSpPr
                    ref = props.get_or_add_stCxn() if endpoint == 'begin' else props.get_or_add_endCxn()
                    ref.idx = {'top': 0, 'left': 2, 'bottom': 4, 'right': 6}[side]
    notes = s.get('notes', '')
    narration = s.get('narration', '')
    if narration and narration != notes:
        notes = narration + ('\n\n' + notes if notes else '')
    if s.get('beats'):
        notes += '\n\nHTML explanation steps (PowerPoint shows the complete diagram):\n' + '\n'.join(f'{i+1}. {b["label"]}' for i,b in enumerate(s['beats']))
    slide.notes_slide.notes_text_frame.text = notes


def strip_unused_libraries(document: str, deck: dict) -> str:
    """All-scene decks have no third-party runtime dependencies."""
    if deck.get('slides') and all(s.get('layout') == 'scene' for s in deck['slides']):
        document = re.sub(r'<script src="https://cdn\.jsdelivr\.net/[^\"]+"></script>', '', document)
        document = re.sub(r'<link rel="stylesheet" href="https://cdn\.jsdelivr\.net/[^\"]+">', '', document)
    return document
