#!/usr/bin/env python3
"""Preserve an approved PowerPoint's order and notes for narrated playback.

Reference playback uses exported slide frames. Authored scenes remain a separate,
editable presentation mode; importing a reference never silently redesigns it.
"""
from pathlib import Path
import argparse
import base64
import hashlib
import json
import re
import subprocess
import zipfile
import posixpath
import copy
import os


def source_theme_font(archive, slide_path):
    """Follow the original part relationships, not assumed sequential names."""
    from lxml import etree
    current = slide_path
    for suffix in ('slideLayout', 'slideMaster', 'theme'):
        relpath = posixpath.join(posixpath.dirname(current), '_rels', posixpath.basename(current)+'.rels')
        if relpath not in archive.namelist():return None
        rels = etree.fromstring(archive.read(relpath))
        rel = next((r for r in rels if r.get('Type', '').endswith('/'+suffix)), None)
        if rel is None:return None
        target = rel.get('Target')
        current = target.lstrip('/') if target.startswith('/') else posixpath.normpath(posixpath.join(posixpath.dirname(current), target))
    theme = etree.fromstring(archive.read(current))
    latin = theme.find('.//{http://schemas.openxmlformats.org/drawingml/2006/main}minorFont/{http://schemas.openxmlformats.org/drawingml/2006/main}latin')
    return latin.get('typeface') if latin is not None else None


def render_source(source, output):
    """Render the PPTX locally, including hidden slides, without changing it."""
    from lxml import etree
    work = Path(output).resolve() / 'source-render'
    work.mkdir(parents=True, exist_ok=True)
    visible = work / 'all-slides.pptx'
    with zipfile.ZipFile(source) as original, zipfile.ZipFile(visible, 'w', zipfile.ZIP_DEFLATED) as target:
        for item in original.infolist():
            data = original.read(item.filename)
            if item.filename.startswith('ppt/slides/') and item.filename.endswith('.xml'):
                root = etree.fromstring(data)
                if root.tag == '{http://schemas.openxmlformats.org/presentationml/2006/main}sld':
                    root.set('show', '1')
                    # Materialize an inherited theme font only in the render copy.
                    # Impress otherwise substitutes serif fonts for these native
                    # PowerPoint text boxes, despite the corporate font being installed.
                    font = source_theme_font(original, item.filename)
                    if font:
                        ns = '{http://schemas.openxmlformats.org/drawingml/2006/main}'
                        for props in root.iter():
                            if props.tag in (ns+'rPr', ns+'defRPr', ns+'endParaRPr') and props.find(ns+'latin') is None:
                                etree.SubElement(props, ns+'latin', typeface=font)
                    data = etree.tostring(root, xml_declaration=True, encoding='UTF-8', standalone=True)
            target.writestr(copy.copy(item), data)
    env = os.environ.copy()
    # Homebrew's configuration includes managed macOS font directories. Without
    # it, a headless Impress process can see only its bundled fallback fonts.
    system_fonts = Path('/opt/homebrew/etc/fonts/fonts.conf')
    if system_fonts.is_file():env.setdefault('FONTCONFIG_FILE', str(system_fonts))
    subprocess.run(['soffice', '-env:UserInstallation=' + (work/'lo-profile').as_uri(),
                    '--headless', '--convert-to', 'pdf', '--outdir', str(work), str(visible)],
                   check=True, timeout=180, env=env)
    pdf = work/'all-slides.pdf'
    if not pdf.is_file():
        raise RuntimeError('The local PowerPoint renderer did not produce slide frames.')
    return pdf


def extract(source):
    from pptx import Presentation
    source = Path(source).resolve()
    presentation = Presentation(source)
    slides = []
    for index, slide in enumerate(presentation.slides):
        text = [shape.text for shape in slide.shapes if shape.has_text_frame]
        title = next((value for value in text if value.strip() and
                      value.strip().upper() != 'CONFIDENTIAL' and not value.strip().isdigit()),
                     f'Slide {index + 1}')
        narration = slide.notes_slide.notes_text_frame.text if slide.has_notes_slide else ''
        slides.append({'layout': 'scene', 'title': title, 'elements': [],
                       'notes': narration, 'narration': narration,
                       'source_slide': index + 1,
                       'source_hidden': slide._element.get('show') == '0',
                       'source_text': text})
    return {'title': source.stem, 'meta': {'theme': 'custom', 'visual_mode': 'reference'},
            'reference': {'file': source.name,
                          'sha256': hashlib.sha256(source.read_bytes()).hexdigest(),
                          'size_emu': [presentation.slide_width, presentation.slide_height],
                          'slide_count': len(slides), 'include_hidden': True},
            'slides': slides}


def attach_pdf(deck, pdf, output):
    """Require one exported PDF page per source slide; never guess hidden mapping."""
    pdf = Path(pdf).resolve()
    info = subprocess.run(['pdfinfo', str(pdf)], capture_output=True, text=True,
                          check=True, timeout=30).stdout
    pages = re.search(r'^Pages:\s+(\d+)', info, re.M)
    if not pages or int(pages.group(1)) != len(deck['slides']):
        raise ValueError('The PDF must include all source slides, including hidden optional slides.')
    frames = Path(output) / 'frames'
    frames.mkdir(parents=True, exist_ok=True)
    subprocess.run(['pdftoppm', '-scale-to', '1920', '-png', str(pdf), str(frames/'slide')],
                   check=True, timeout=180)
    paths = sorted(frames.glob('slide-*.png'))
    if len(paths) != len(deck['slides']):
        raise ValueError('Exported frame count does not match the PowerPoint.')
    for slide, path in zip(deck['slides'], paths):
        from PIL import Image
        with Image.open(path) as image:
            ratio = image.width / image.height
        width, height = deck['reference']['size_emu']
        if abs(ratio - width / height) > .005:
            raise ValueError('PDF pages must be slide exports, not notes pages or handouts.')
        data = path.read_bytes()
        slide['elements'] = [{'kind': 'image', 'id': 'reference-frame',
                              'x': 0, 'y': 0, 'w': 1280, 'h': 720,
                              'description': slide['title'],
                              'src': 'data:image/png;base64,' + base64.b64encode(data).decode()}]
    deck['reference'].update(pdf_sha256=hashlib.sha256(pdf.read_bytes()).hexdigest(),
                             visual_fidelity='Exported source frames; no layout reconstruction')
    return deck


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--pdf', type=Path, help='Native PowerPoint export, including hidden slides')
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    deck = extract(args.source)
    if args.pdf:
        deck = attach_pdf(deck, args.pdf, args.output)
    target = args.output / ('deck.json' if args.pdf else 'prepared-deck.json')
    target.write_text(json.dumps(deck, indent=2, ensure_ascii=False) + '\n')
    print(f'{len(deck["slides"])} slides and original notes saved to {target}')
