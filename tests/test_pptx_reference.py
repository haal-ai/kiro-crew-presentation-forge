"""Approved slide order, exact notes and native source objects must survive import."""
from pathlib import Path
import hashlib
import importlib.util
import json
import sys

from pptx import Presentation
from pptx.util import Inches

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
from import_pptx_reference import extract
from narrate_deck import speech_chunks


def test_import_preserves_notes_order_hidden_state_and_source_bytes(tmp_path):
    path=tmp_path/'approved.pptx'
    pptx=Presentation();pptx.slide_width=Inches(13.3333);pptx.slide_height=Inches(7.5)
    original_notes=['First approved paragraph.\nSecond paragraph, unchanged.', 'Optional evidence and precise wording.']
    for index,note in enumerate(original_notes):
        slide=pptx.slides.add_slide(pptx.slide_layouts[6])
        slide.shapes.add_textbox(0,0,Inches(10),Inches(1)).text=f'Approved slide {index+1}'
        slide.notes_slide.notes_text_frame.text=note
        if index:slide._element.set('show','0')
    pptx.save(path);before=path.read_bytes()
    deck=extract(path)
    assert [s['title'] for s in deck['slides']]==['Approved slide 1','Approved slide 2']
    assert [s['narration'] for s in deck['slides']]==original_notes
    assert [s['source_hidden'] for s in deck['slides']]==[False,True]
    assert deck['reference']['sha256']==hashlib.sha256(before).hexdigest()
    assert path.read_bytes()==before


def test_speech_chunking_preserves_every_word_and_bounds_model_work():
    text=' '.join(f'word{i}' for i in range(223))+'\n\nThe final approved paragraph.'
    chunks=speech_chunks(text)
    assert ' '.join(chunks).split()==text.split()
    assert max(len(c.split()) for c in chunks)<=75


def test_render_copy_includes_hidden_slides_without_touching_source(tmp_path, monkeypatch):
    import zipfile
    from lxml import etree
    import import_pptx_reference as reference
    source=tmp_path/'approved.pptx';pptx=Presentation()
    slide=pptx.slides.add_slide(pptx.slide_layouts[6]);slide._element.set('show','0')
    slide.shapes.add_textbox(0,0,Inches(10),Inches(1)).text='Original words'
    pptx.save(source);original=source.read_bytes()
    def convert(command, **kwargs):
        with zipfile.ZipFile(command[-1]) as archive:
            assert archive.testzip() is None
            xml=etree.fromstring(archive.read('ppt/slides/slide1.xml'))
            assert xml.get('show')=='1'
            assert 'Original words' in ''.join(xml.itertext())
        (Path(command[-1]).parent/'all-slides.pdf').write_bytes(b'rendered')
    monkeypatch.setattr(reference.subprocess,'run',convert)
    assert reference.render_source(source,tmp_path/'output').read_bytes()==b'rendered'
    assert source.read_bytes()==original


def test_audio_follows_logical_order_with_nonstandard_slide_part_names(tmp_path, monkeypatch):
    import zipfile
    from lxml import etree
    tools=ROOT/'vendor/presentation-forge/render-presentation-slide/tools'
    sys.path.insert(0,str(tools))
    import render_pptx as renderer
    path=tmp_path/'custom.pptx';pptx=Presentation()
    for title in ['First','Second']:
        pptx.slides.add_slide(pptx.slide_layouts[6]).shapes.add_textbox(0,0,Inches(10),Inches(1)).text=title
    pptx.save(path)
    with zipfile.ZipFile(path) as archive:parts={n:archive.read(n) for n in archive.namelist()}
    for old,new in [('slide1.xml','zeta.xml'),('slide2.xml','alpha.xml')]:
        parts['ppt/slides/'+new]=parts.pop('ppt/slides/'+old)
        parts['ppt/slides/_rels/'+new+'.rels']=parts.pop('ppt/slides/_rels/'+old+'.rels')
        parts['ppt/_rels/presentation.xml.rels']=parts['ppt/_rels/presentation.xml.rels'].replace(old.encode(),new.encode())
        parts['[Content_Types].xml']=parts['[Content_Types].xml'].replace(old.encode(),new.encode())
    with zipfile.ZipFile(path,'w') as archive:
        for name,data in parts.items():archive.writestr(name,data)
    monkeypatch.setattr(renderer,'_mp3_duration_ms',lambda _:1000)
    info=renderer._inject_audio_into_pptx(path,{0:b'first audio',1:b'second audio'})
    renderer._apply_motion(path,[None,None],info,transition='none',animate='none')
    with zipfile.ZipFile(path) as archive:
        for name,index in [('zeta',1),('alpha',2)]:
            assert f'slide_audio_{index}.mp3' in archive.read(f'ppt/slides/_rels/{name}.xml.rels').decode()
            xml=etree.fromstring(archive.read(f'ppt/slides/{name}.xml'))
            assert xml.find('{http://schemas.openxmlformats.org/presentationml/2006/main}timing') is not None


def test_video_extracts_only_selected_audio_and_adds_observation_pause(tmp_path):
    import base64,io,wave,subprocess
    tools=ROOT/'vendor/presentation-forge/render-presentation-slide/tools'
    sys.path.insert(0,str(tools))
    from render_video import _extract_html_audio_from_file
    data=io.BytesIO()
    with wave.open(data,'wb') as audio:
        audio.setnchannels(1);audio.setsampwidth(2);audio.setframerate(24000)
        audio.writeframes(b'\0\0'*4800)
    uri='data:audio/wav;base64,'+base64.b64encode(data.getvalue()).decode()
    html=tmp_path/'deck.html'
    html.write_text('const narrationAudioSrcs = '+json.dumps([uri])+'; const otherVoice = '+json.dumps([uri])+';')
    tracks=_extract_html_audio_from_file(html,tmp_path,pause=.3)
    assert len(tracks)==1
    with wave.open(str(tracks[0])) as audio:
        assert abs(audio.getnframes()/audio.getframerate()-.5)<.01


def test_reference_playback_locks_appearance_without_disabling_authored_themes(tmp_path):
    from playwright.sync_api import sync_playwright
    from PIL import Image
    import base64,io
    tools=ROOT/'vendor/presentation-forge/render-presentation-slide/tools'
    sys.path.insert(0,str(tools))
    from render_html import build_html,THEMES
    from scene import strip_unused_libraries
    image=Image.new('RGB',(1280,720),(30,60,120));data=io.BytesIO();image.save(data,format='PNG')
    deck={'meta':{'visual_mode':'reference'},'slides':[{'layout':'scene','title':'Approved frame','elements':[{'id':'frame','kind':'image','x':0,'y':0,'w':1280,'h':720,'src':'data:image/png;base64,'+base64.b64encode(data.getvalue()).decode()}]}]}
    path=tmp_path/'reference.html';path.write_text(strip_unused_libraries(build_html(deck,THEMES['custom'],narrate=False),deck))
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel='chrome',headless=True)
        page=browser.new_page(viewport={'width':1280,'height':720},offline=True)
        page.goto(path.as_uri());page.wait_for_selector('body.pf-ready')
        page.wait_for_timeout(500)
        assert not page.locator('#theme-btn').is_visible()
        page.evaluate('cycleTheme()')
        assert page.locator('body.theme-custom').count()==1
        assert not page.locator('#progress').is_visible()
        capture=Image.open(io.BytesIO(page.screenshot())).convert('RGB')
        assert capture.tobytes()==image.tobytes()
        browser.close()
