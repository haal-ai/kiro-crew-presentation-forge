"""Local audio must match the script, retain both choices and play without TTS fallback."""
import hashlib
import json
import math
from pathlib import Path
import struct
import subprocess
import sys
import wave
import pytest
from test_scene_exports import TOOLS, specimen
from narration_assets import load_manifest


def manifest_fixture(tmp_path):
    slides=[specimen()];slides[0]['narration']='A bounded task has a reviewable result.'
    digest=hashlib.sha256(json.dumps([slides[0]['narration']],ensure_ascii=False).encode()).hexdigest()
    tracks={}
    for voice,freq in [('heart',440),('michael',220)]:
        target=tmp_path/f'{voice}.wav'
        with wave.open(str(target),'wb') as f:
            f.setnchannels(1);f.setsampwidth(2);f.setframerate(16000)
            f.writeframes(b''.join(struct.pack('<h',int(2000*math.sin(i*freq*2*math.pi/16000))) for i in range(48000)))
        tracks[voice]={'label':voice.title(),'clips':[{'file':target.name,'sha256':hashlib.sha256(target.read_bytes()).hexdigest()}]}
    m={'engine':'chatterbox','expression':.8,'cfg_weight':.3,'text_digest':digest,'default_voice':'heart','pause_seconds':2.5,'voices':tracks}
    path=tmp_path/'narration.json';path.write_text(json.dumps(m))
    return slides,path


def test_narration_manifest_rejects_stale_script_or_changed_audio(tmp_path):
    slides,path=manifest_fixture(tmp_path)
    voices,default,pause=load_manifest(path,slides)
    assert set(voices)=={'heart','michael'} and default=='heart' and pause==2.5
    assert voices['heart']['sources'][0].startswith('data:audio/mp3;base64,')
    slides[0]['narration']='Changed script'
    with pytest.raises(ValueError,match='match'):load_manifest(path,slides)
    slides[0]['narration']='A bounded task has a reviewable result.'
    (tmp_path/'heart.wav').write_bytes(b'changed')
    with pytest.raises(ValueError,match='changed'):load_manifest(path,slides)


def test_both_voice_choices_play_offline_and_switch_stops_old_audio(tmp_path):
    from playwright.sync_api import sync_playwright
    slides,manifest=manifest_fixture(tmp_path)
    source=tmp_path/'deck.json';source.write_text(json.dumps({'title':'Local speech','slides':slides}))
    output=tmp_path/'deck.html'
    subprocess.run([sys.executable,str(TOOLS/'render_html.py'),str(source),'-o',str(output),'--audio-manifest',str(manifest)],check=True,capture_output=True)
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel='chrome',headless=True)
        page=browser.new_page(viewport={'width':1280,'height':720},offline=True)
        page.add_init_script('''window.played=[];const play=HTMLMediaElement.prototype.play;
            HTMLMediaElement.prototype.play=function(){window.played.push(this);return play.call(this)};
            speechSynthesis.speak=()=>{throw new Error('Unexpected browser TTS fallback')};''')
        errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
        page.goto(output.as_uri());page.wait_for_selector('body.pf-ready')
        assert page.locator('#voice-picker').is_visible()
        assert page.locator('#voice-picker option').all_text_contents()==['Heart','Michael']
        page.locator('#narrate-btn').click(force=True)
        page.wait_for_function('window.played.length && window.played[0].currentTime>0')
        assert page.locator('#voice-picker').is_visible()
        first=page.evaluate('window.played[0].src')
        page.locator('#voice-picker').select_option('michael',force=True)
        assert page.evaluate('window.played[0].paused')
        page.locator('#narrate-btn').click(force=True)
        page.wait_for_function('window.played.length===2 && window.played[1].currentTime>0')
        assert page.evaluate('window.played[1].src')!=first
        page.locator('#narrate-stop-btn').click(force=True)
        assert page.evaluate('window.played[1].paused')
        assert not errors
        browser.close()


def test_diagram_text_survives_showing_narration_dock(tmp_path):
    import io
    from PIL import Image
    from playwright.sync_api import sync_playwright
    from render_html import build_html, THEMES
    from scene import strip_unused_libraries
    root=TOOLS.parents[3]
    deck=json.loads((root/'examples/agent-commanders/deck.json').read_text())
    sources=['data:audio/mp3;base64,']*len(deck['slides'])
    voices={v:{'label':v.title(),'sources':sources} for v in ['heart','michael']}
    target=tmp_path/'paint.html'
    target.write_text(strip_unused_libraries(build_html(deck,THEMES['custom'],narration_mode='audio',audio_narration_sources=sources,audio_narration_voices=voices,default_audio_voice='heart'),deck))
    def bright_content(data):
        pixels=Image.open(io.BytesIO(data)).convert('RGB').crop((110,30,1170,550)).getdata()
        return sum(r>180 and g>180 and b>180 for r,g,b in pixels)
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel='chrome',headless=True)
        page=browser.new_page(viewport={'width':1280,'height':720},offline=True,reduced_motion='reduce')
        page.goto(target.as_uri());page.wait_for_selector('body.pf-ready')
        page.evaluate('goTo(2)');page.wait_for_timeout(500)
        before=bright_content(page.screenshot())
        page.mouse.move(245,680);page.wait_for_timeout(300)
        after=bright_content(page.screenshot())
        assert before>1000 and after>=before*.98
        assert page.locator('#voice-picker').is_visible()
        browser.close()
