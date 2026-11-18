"""Exercise the real theme button against authored palettes, SVG and text."""
import json
import subprocess
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright
from test_scene_exports import TOOLS, specimen


def test_scene_theme_button_changes_paints_and_restores_identity(tmp_path, monkeypatch):
    theme_file=tmp_path/"theme.json"
    theme_file.write_text(json.dumps({"html":{"bg_color":"#243447"}}))
    config=tmp_path/"private.json"
    config.write_text(json.dumps({"presentation_forge":{"theme_file":str(theme_file)}}))
    monkeypatch.setenv("KIRO_CREW_PRIVATE_CONFIG",str(config))
    scene=specimen();scene['palette']={'bg':'#234567','accent':'#8653AA'}
    scene['elements'].append({'id':'number','kind':'text','x':90,'y':190,'w':60,'h':50,'text':'01','color':'on_accent'})
    source=tmp_path/'deck.json';source.write_text(json.dumps({'title':'Theme regression','slides':[scene]}))
    target=tmp_path/'deck.html'
    subprocess.run([sys.executable,str(TOOLS/'render_html.py'),str(source),'-o',str(target),'--theme','custom','--no-narrate'],check=True,capture_output=True)
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel='chrome',headless=True)
        page=browser.new_page(viewport={'width':1280,'height':720},offline=True)
        page.goto(target.as_uri());page.wait_for_selector('body.pf-ready')
        def paints():
            return page.locator('.pf-scene').evaluate('''s=>({
                background:getComputedStyle(s).backgroundColor,
                text:getComputedStyle(s.querySelector('[data-object="a"] .scene-text')).color,
                edge:getComputedStyle(s.querySelector('[data-object="request"] path')).stroke,
                node:getComputedStyle(s.querySelector('[data-object="a"] rect')).fill,
                label:getComputedStyle(s.querySelector('[data-object="number"] .scene-text')).color
            })''')
        original=paints();states=[original]
        for theme in ['dark','light','hc','custom']:
            page.locator('#theme-btn').click(force=True)
            assert page.locator('body').evaluate('(e)=>e.classList.contains("theme-'+theme+'")')
            states.append(paints())
        assert states[-1]==original
        for key in ['background','edge','node']:
            assert len({s[key] for s in states[:4]})==4
        assert states[2]['text']=='rgb(23, 36, 58)'
        assert states[3]['edge']=='rgb(255, 255, 0)'
        assert states[3]['label']=='rgb(0, 0, 0)'
        browser.close()
