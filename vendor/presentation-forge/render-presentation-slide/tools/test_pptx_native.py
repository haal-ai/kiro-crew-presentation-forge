"""Tests for the native PPTX pipeline: theme, motion and a no-browser smoke build.

Run: cd .agents/skills/render-presentation-slide/tools && pytest test_pptx_native.py
"""
from __future__ import annotations

import re
import zipfile

from lxml import etree

import pptx_motion as M
import pptx_theme

P_NS = {"p": "http://schemas.openxmlformats.org/presentationml/2006/main"}


def test_theme_xml_carries_the_deck_palette_and_fonts():
    xml = pptx_theme.theme_xml("dark").decode()
    etree.fromstring(xml.encode())  # well-formed
    assert '<a:lt1><a:srgbClr val="0F172A"/></a:lt1>' in xml       # background = deck bg
    assert '<a:dk1><a:srgbClr val="F1F5F9"/></a:dk1>' in xml       # text = deck text
    assert '<a:accent1><a:srgbClr val="38BDF8"/></a:accent1>' in xml
    assert 'typeface="Aptos Display"' in xml and 'typeface="Aptos"' in xml
    assert "4F81BD" not in xml                                       # not the 2007 Office palette


def test_every_html_theme_has_a_palette():
    for name in ("custom", "dark", "light", "high-contrast"):
        pal = pptx_theme.palette(name)
        assert all(len(pal[k]) == 6 for k in ("dk1", "lt1", "dk2", "lt2", "accent1", "accent6"))
    assert pptx_theme.is_dark("dark") and not pptx_theme.is_dark("light")


def _timing(xml: str):
    root = etree.fromstring(xml.encode())
    ids = [int(x) for x in root.xpath("//p:cTn/@id", namespaces=P_NS)]
    return root, ids


def test_auto_timing_reveals_in_order_with_unique_ids():
    xml = M.timing_xml([(10, False), (11, True), (12, False)], mode="auto")
    root, ids = _timing(xml)
    assert len(ids) == len(set(ids)) and ids[0] == 1
    targets = re.findall(r'spTgt spid="(\d+)"', xml)
    assert targets[::2] == ["10", "11", "12"]                       # set + fade per object
    delays = [int(d) for d in re.findall(r'<p:cond delay="(\d+)"/></p:stCondLst><p:childTnLst><p:par>', xml)]
    assert delays == sorted(delays)                                  # one after the other
    assert '<p:bldP spid="11"' in xml and '<p:bldP spid="10"' not in xml  # bldP only for text shapes


def test_click_mode_makes_one_click_group_per_object():
    xml = M.timing_xml([(5, False), (6, False)], mode="click")
    assert xml.count('nodeType="clickEffect"') == 2
    assert 'evt="onBegin"' not in xml


def test_audio_and_animations_share_one_timing_tree():
    xml = M.timing_xml([(20, False), (21, False)], audio=(901, 6000), mode="auto")
    root, ids = _timing(xml)
    assert len(ids) == len(set(ids))
    assert 'cmd="playFrom(0.0)"' in xml and '<p:audio isNarration="1">' in xml
    assert xml.count('presetClass="entr"') == 2
    assert M.timing_xml([], mode="none") == ""
    assert M.timing_xml([(1, False)], mode="none") == ""


def test_transitions():
    assert "<p:fade/>" in M.transition_xml("fade")
    morph = M.transition_xml("morph", adv_ms=4000)
    assert "p159:morph" in morph and "<mc:Fallback>" in morph and morph.count('advTm="4000"') == 2
    assert M.transition_xml("none") == ""
    fixed = M.add_adv_time('<p:transition spd="med"><p:fade/></p:transition>', 3000)
    assert 'advTm="3000"' in fixed


def test_put_timing_replaces_and_keeps_order():
    slide = ('<p:sld><p:cSld/><p:clrMapOvr/><p:transition/><p:timing>old</p:timing>'
             '<p:extLst/></p:sld>')
    out = M.put_timing(slide, "<p:timing>new</p:timing>")
    assert "old" not in out and out.index("<p:timing>new") < out.index("<p:extLst/>")


def test_smoke_build_without_browser(tmp_path):
    """Layouts without icons/Mermaid build with no Playwright and give a valid file."""
    from render_pptx import build_pptx

    deck = {"slides": [
        {"layout": "title", "title": "Smoke", "subtitle": "No browser needed"},
        {"layout": "key_points", "title": "Points", "points": [{"title": "A", "text": "a"}, {"title": "B", "text": "b"}]},
        {"layout": "step_by_step", "title": "Steps", "steps": [{"title": "One"}, {"title": "Two"}, {"title": "Three"}]},
        {"layout": "checklist", "title": "Gates", "items": [{"status": "done", "label": "x"}, {"status": "warn", "label": "y"}]},
        {"layout": "quote", "text": "Plain words win.", "attribution": "Someone"},
    ]}
    out = tmp_path / "smoke.pptx"
    build_pptx(deck, "light", output_path=out)
    with zipfile.ZipFile(out) as z:
        theme = z.read("ppt/theme/theme1.xml").decode()
        assert '<a:lt1><a:srgbClr val="F8FAFC"/></a:lt1>' in theme
        s2 = z.read("ppt/slides/slide2.xml").decode()
        s5 = z.read("ppt/slides/slide5.xml").decode()
    assert 'type="title"' in s2                       # real title placeholder
    assert "<p:fade/>" in s2 and s2.count('presetClass="entr"') == 2
    assert 'type="title"' not in s5                   # quote slide: no empty title box


def test_audio_reused_from_html_deck(tmp_path):
    """--audio-from: the HTML's embedded MP3s land on the matching slides, unchanged."""
    import base64
    import json
    from render_pptx import build_pptx

    # One silent 48 kbps MPEG-2 Layer III frame (24 kHz), repeated: ~1.4 s of audio.
    frame = bytes([0xFF, 0xF3, 0x64, 0xC4]) + bytes(140)
    mp3 = frame * 240
    uri = "data:audio/mp3;base64," + base64.b64encode(mp3).decode()
    html = tmp_path / "deck.html"
    html.write_text("<script>\n  const narrationAudioSrcs = " + json.dumps([uri, "", uri])
                    + ";\n</script>", encoding="utf-8")
    deck = {"slides": [
        {"layout": "title", "title": "One", "narration": "First."},
        {"layout": "title", "title": "Two"},
        {"layout": "title", "title": "Three", "narration": "Third."},
    ]}
    out = tmp_path / "narrated.pptx"
    build_pptx(deck, "dark", output_path=out, audio_from=html)
    with zipfile.ZipFile(out) as z:
        media = sorted(n for n in z.namelist() if n.startswith("ppt/media/") and n.endswith(".mp3"))
        assert media == ["ppt/media/slide_audio_1.mp3", "ppt/media/slide_audio_3.mp3"]
        assert z.read("ppt/media/slide_audio_1.mp3") == mp3          # same bytes, no re-synthesis
        s1, s2 = (z.read(f"ppt/slides/slide{i}.xml").decode() for i in (1, 2))
    assert "<p:audio" in s1 and re.search(r'advTm="\d+"', s1)       # plays, then moves on
    assert "audioFile" not in s2                                       # empty entry = no audio
