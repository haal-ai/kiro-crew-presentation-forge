#!/usr/bin/env python3
"""Render an approved PowerPoint without redesigning its slides.

HTML/video reuse exported source frames. The narrated PPTX preserves the original
native slide objects. A separate authored-scene workflow remains fully editable.
"""
from pathlib import Path
import argparse
import base64
import json
import shutil
import subprocess
import sys

from import_pptx_reference import extract, attach_pdf, render_source

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT/'vendor/presentation-forge/render-presentation-slide/tools'


def narrate_native_source(source, deck, audio_manifest, voice, output):
    """Keep the original slide objects and notes; only add audio/timing parts."""
    source, output = Path(source).resolve(), Path(output).resolve()
    if source == output/'deck.pptx':raise ValueError('Do not overwrite the approved source.')
    output.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(TOOLS))
    from narration_assets import load_manifest
    from render_pptx import _inject_audio_into_pptx, _apply_motion
    voices, _, _ = load_manifest(audio_manifest, deck['slides'])
    if voice not in voices:raise ValueError('The requested voice is not in the narration manifest.')
    audio = {i: base64.b64decode(src.split('base64,',1)[1])
             for i, src in enumerate(voices[voice]['sources']) if src}
    shutil.copy2(source, output/'deck.pptx')
    audio_info = _inject_audio_into_pptx(output/'deck.pptx', audio)
    _apply_motion(output/'deck.pptx', [None] * len(deck['slides']), audio_info,
                  transition='none', animate='none')
    return output/'deck.pptx'


def render(source, pdf, output, audio_manifest, voice='michael', video=False, tmp_dir=None):
    source, output = Path(source).resolve(), Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    if source == output/'deck.pptx':
        raise ValueError('Use a separate output folder; never overwrite the approved source.')
    local_render = pdf is None
    deck = attach_pdf(extract(source), pdf or render_source(source, output), output)
    if local_render:
        deck['reference']['visual_fidelity'] = 'LibreOffice source rendering; native PowerPoint rendering may differ'
    model = output/'deck.json'
    model.write_text(json.dumps(deck, indent=2, ensure_ascii=False)+'\n')
    html = output/'deck.html'
    subprocess.run([sys.executable, str(TOOLS/'render_html.py'), str(model), '-o', str(html),
                    '--theme', 'custom', '--audio-manifest', str(audio_manifest),
                    '--narration-voice', voice], check=True)
    narrate_native_source(source, deck, audio_manifest, voice, output)
    transcript = '\n\n'.join(f'## {i+1}. {s["title"]}\n\n{s["narration"]}'
                              for i, s in enumerate(deck['slides']))
    (output/'narration.md').write_text('# Original speaker-note narration\n\n'+transcript+'\n')
    if video:
        if not tmp_dir:
            raise ValueError('Pass a session scratch directory for video intermediates.')
        subprocess.run([sys.executable, str(TOOLS/'render_video.py'), str(model),
                        '--html', str(html), '--tts', 'html', '--pause', '2.5',
                        '--width', '1920', '--height', '1080', '--fps', '30',
                        '--tmp-dir', str(tmp_dir), '-o', str(output/'deck.mp4')], check=True)
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('--pdf', type=Path)
    parser.add_argument('--audio-manifest', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--voice', choices=['heart', 'michael'], default='michael')
    parser.add_argument('--video', action='store_true')
    parser.add_argument('--audio-only', action='store_true', help='Add narration to the native PPTX only')
    parser.add_argument('--tmp-dir', type=Path)
    args = parser.parse_args()
    if args.audio_only:
        print(narrate_native_source(args.source, extract(args.source), args.audio_manifest,
                                    args.voice, args.output))
    else:
        print(render(args.source, args.pdf, args.output, args.audio_manifest,
                     args.voice, args.video, args.tmp_dir))
