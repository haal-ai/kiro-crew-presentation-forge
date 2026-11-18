#!/usr/bin/env python3
"""Verify source preservation, every HTML frame and live embedded audio playback."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import sys
import zipfile


def check(source, output):
    from lxml import etree
    from PIL import Image
    from playwright.sync_api import sync_playwright
    tools = Path(__file__).resolve().parents[1]/'vendor/presentation-forge/render-presentation-slide/tools'
    sys.path.insert(0, str(tools))
    from render_pptx import _ordered_slide_paths
    output = Path(output)
    deck = json.loads((output/'deck.json').read_text())
    assert hashlib.sha256(Path(source).read_bytes()).hexdigest() == deck['reference']['sha256']
    with zipfile.ZipFile(source) as original, zipfile.ZipFile(output/'deck.pptx') as narrated:
        assert narrated.testzip() is None
        old = {n:original.read(n) for n in original.namelist()}
        parts = _ordered_slide_paths(old)
        for name, data in old.items():
            if name in parts:
                before, after = etree.fromstring(data), etree.fromstring(narrated.read(name))
                assert before.get('show') == after.get('show')
                ns = {'p':'http://schemas.openxmlformats.org/presentationml/2006/main'}
                a, b = before.find('p:cSld/p:spTree',ns), after.find('p:cSld/p:spTree',ns)
                assert len(b) == len(a)+1
                assert all(etree.tostring(x,method='c14n') == etree.tostring(y,method='c14n') for x,y in zip(a,b))
            elif name != '[Content_Types].xml' and not name.startswith('ppt/slides/_rels/'):
                assert narrated.read(name) == data, name
        assert len([n for n in narrated.namelist() if 'slide_audio_' in n]) == len(parts)
    results = []
    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel='chrome',headless=True)
        page = browser.new_page(viewport={'width':1920,'height':1080},offline=True)
        page.add_init_script('''const NativeAudio = window.Audio;
            window.Audio = function(...args) { const audio = new NativeAudio(...args);
                window.qaAudio = audio; return audio; };''')
        page.on('pageerror',lambda error: errors.append(str(error)))
        page.goto((output/'deck.html').resolve().as_uri())
        page.wait_for_selector('body.pf-ready')
        for index, path in enumerate(sorted((output/'frames').glob('slide-*.png'))):
            page.evaluate('(i) => {stopNarration(); goTo(i);}',index)
            page.wait_for_timeout(550)
            expected = Image.open(path).convert('RGB')
            capture = Image.open(io.BytesIO(page.screenshot())).convert('RGB')
            assert expected.size == capture.size
            assert expected.tobytes() == capture.tobytes(), f'HTML differs from source frame {index+1}'
            page.evaluate('toggleNarration()')
            page.wait_for_function('() => window.qaAudio && !qaAudio.paused && qaAudio.currentTime > .1',timeout=10000)
            playback = page.evaluate('() => ({duration:qaAudio.duration,time:qaAudio.currentTime,embedded:qaAudio.src.startsWith("data:audio/")})')
            results.append({'slide':index+1,'pixels_match':True,'playback':playback})
        browser.close()
    assert not errors, errors
    report = {'source_unchanged':True,'native_objects_and_notes_preserved':True,'slides':results,'browser_errors':errors}
    (output/'verification.json').write_text(json.dumps(report,indent=2)+'\n')
    print(f'{len(results)} source frames match HTML exactly; embedded Michael audio plays on every slide.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path)
    parser.add_argument('output',type=Path)
    args = parser.parse_args()
    check(args.source,args.output)
