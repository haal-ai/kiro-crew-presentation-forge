"""HTML must remain readable when a host blocks JavaScript."""
from test_scene_exports import specimen

def test_html_visible_in_dashboard_script_free_sandbox(tmp_path):
    from playwright.sync_api import sync_playwright
    # build_html's signature is exercised through the CLI, matching real use.
    import subprocess,sys
    from test_scene_exports import TOOLS
    import json
    source=tmp_path/'deck.json';source.write_text(json.dumps({'title':'Preview','slides':[specimen(),specimen()]}))
    output=tmp_path/'deck.html'
    subprocess.run([sys.executable,str(TOOLS/'render_html.py'),str(source),'-o',str(output),'--no-narrate'],check=True,capture_output=True)
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel='chrome',headless=True)
        page=browser.new_page(viewport={'width':1280,'height':720})
        page.set_content('<iframe sandbox="" style="width:100%;height:700px;border:0"></iframe>')
        page.locator('iframe').evaluate('(el,html)=>el.srcdoc=html',output.read_text())
        frame=page.frames[1];frame.wait_for_selector('.slide')
        assert frame.locator('.slide').count()==2
        for slide in frame.locator('.slide').all():
            assert slide.evaluate('(e)=>getComputedStyle(e).opacity')=='1'
            assert slide.bounding_box()['height']>350
        assert frame.locator('.scene-controls:visible').count()==0
        assert frame.locator('body').evaluate('(e)=>e.scrollHeight')>1000
        page.goto(output.as_uri())
        assert page.locator('body.pf-ready').count()==1
        page.keyboard.press('ArrowRight')
        assert page.locator('.slide.active').get_attribute('id')=='slide-1' # first explanation step
        browser.close()
