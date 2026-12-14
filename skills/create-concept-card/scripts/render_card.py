"""Render a layered concept diagram as standalone SVG and Mermaid."""
import argparse
import json
import re
import textwrap
from pathlib import Path
from xml.etree import ElementTree as ET


def wrapped(value, width):
    return textwrap.wrap(value, width=width) or [""]


def mermaid_label(value):
    # Numeric entity codes are Mermaid's escape syntax.
    return ''.join(f'#{ord(c)};' if c in '#"&<>[]{}|\\' else c
                   for c in value.replace('\n', ' '))


def generate(card):
    title, message = card['title'], card['message']
    rows = card['rows']
    if not rows or any(not 1 <= len(row) <= 3 for row in rows):
        raise ValueError('Provide one to three nodes per row.')
    root = ET.Element('svg', xmlns='http://www.w3.org/2000/svg', role='img',
                      **{'aria-labelledby': 'title desc'})
    ET.SubElement(root, 'title', id='title').text = title
    ET.SubElement(root, 'desc', id='desc').text = message
    marker = ET.SubElement(ET.SubElement(root, 'defs'), 'marker', id='arrow',
                           markerWidth='10', markerHeight='10', refX='9', refY='5',
                           orient='auto', markerUnits='userSpaceOnUse')
    ET.SubElement(marker, 'path', d='M0 0L10 5 0 10Z', fill='#79dfce')
    ET.SubElement(root, 'rect', width='100%', height='100%', fill='#101f33')
    art = ET.SubElement(root, 'g', **{'font-family': 'Arial, sans-serif'})
    edges_layer = ET.SubElement(art, 'g')

    def text(x, y, value, size, color='#f3f7fc', bold=False):
        ET.SubElement(art, 'text', x=str(x), y=str(y), fill=color,
                      **{'font-size': str(size), 'font-weight': '700' if bold else '400'}).text = value

    def lines(x, y, values, size, step, color, bold=False):
        for value in values:
            text(x, y, value, size, color, bold)
            y += step
        return y

    y = 44
    if card.get('status'):
        y = lines(48, y, wrapped(card['status'], 65), 17, 26, '#ffd098', True)
    y = lines(48, y+20, wrapped(title, 35), 43, 53, '#ffffff', True)
    y = lines(48, y, wrapped(message, 82), 23, 31, '#c1d4e4') + 18
    graph = ['---', 'title: ' + json.dumps(title, ensure_ascii=False), '---', 'flowchart TD']
    heading = (card.get('status') or '') + ' · ' + message if card.get('status') else message
    graph.append('    accDescr: ' + ' '.join(heading.splitlines()))
    positions = {}
    for rank, row in enumerate(rows):
        width = min(660, (1184 - 28 * (len(row)-1)) // len(row))
        start = (1280 - len(row)*width - (len(row)-1)*28) // 2
        heights = []
        for index, node in enumerate(row):
            key, label = node['id'], node['label']
            if not re.fullmatch('[A-Za-z][A-Za-z0-9]*', key) or key in positions:
                raise ValueError('Invalid or duplicate node ID: ' + key)
            detail = node.get('detail', '')
            heads = wrapped(label, (width-48)//17)
            body = wrapped(detail, (width-48)//12) if detail else []
            height = 32 + 32*len(heads) + 24*len(body) + 14
            x = start + index*(width+28)
            ET.SubElement(art, 'rect', x=str(x), y=str(y), width=str(width),
                          height=str(height), rx='16', fill='#1c344b', stroke='#57978f')
            by = lines(x+24, y+37, heads, 25, 32, '#ffffff', True)
            lines(x+24, by, body, 19, 24, '#c1d4e4')
            positions[key] = (x+width/2, y, y+height, rank)
            heights.append(height)
            caption = mermaid_label(label)
            if detail:
                caption += ' — ' + mermaid_label(detail)
            graph.append(f'    node{key}["{caption}"]')
        y += max(heights) + 64
    for source, target in card['edges']:
        sx, _, bottom, src_rank = positions[source]
        tx, top, _, dst_rank = positions[target]
        if dst_rank != src_rank + 1:
            raise ValueError('Connect adjacent rows or use a custom diagram.')
        mid = top-32
        path = f'M{sx} {bottom} C{sx} {mid} {tx} {mid} {tx} {top-2}'
        ET.SubElement(edges_layer, 'path', d=path, fill='none', stroke='#79dfce',
                      **{'stroke-width':'3', 'marker-end':'url(#arrow)'})
        graph.append(f'    node{source} --> node{target}')
    if card.get('sources'):
        text(48, y, 'Sources', 17, '#79dfce', True)
        y += 25
        for source in card['sources']:
            y = lines(48, y, wrapped(source, 96), 16, 22, '#c1d4e4')
            graph.append('    %% Source: ' + ' '.join(source.splitlines()))
    root.set('viewBox', f'0 0 1280 {y+30}')
    root.set('width', '1280')
    root.set('height', str(y+30))
    return ET.tostring(root, encoding='unicode'), '\n'.join(graph)+'\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('brief', type=Path)
    parser.add_argument('output_stem', type=Path)
    args = parser.parse_args()
    try:
        svg, mermaid = generate(json.loads(args.brief.read_text(encoding='utf-8')))
    except (ValueError, KeyError, TypeError) as error:
        parser.error(str(error))
    args.output_stem.parent.mkdir(parents=True, exist_ok=True)
    for extension, content in [('.svg', svg), ('.mmd', mermaid)]:
        Path(str(args.output_stem)+extension).write_text(content, encoding='utf-8')


if __name__ == '__main__':
    main()
