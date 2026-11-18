"""Behavior and export checks for authored scenes, not layout-count targets."""
import copy
import importlib.util
import json
from pathlib import Path
import sys
import zipfile

import pytest
from jsonschema import Draft7Validator

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT/'vendor/presentation-forge/render-presentation-slide/tools'
sys.path.insert(0,str(TOOLS))
from scene import render_html, validate_scene


def specimen():
 return {'layout':'scene','title':'Owned execution','elements':[
  {'id':'a','kind':'node','x':80,'y':180,'w':300,'h':120,'text':'Local'},
  {'id':'b','kind':'node','x':800,'y':180,'w':300,'h':120,'text':'Model'},
  {'id':'request','kind':'edge','from':'a','to':'b'}],
  'beats':[{'label':'Complete','focus':[]},{'label':'Inspect request','focus':['request','a','b']}],
  'notes':'Original source qualification.','narration':'Spoken explanation.'}


def test_bundled_assets_resolve_from_versioned_renderer():
 import render_html
 import pptx_visuals
 image=ROOT/'vendor/presentation-forge/assets/images/AI-assitance.svg'
 assert render_html.SHARED_IMAGES_DIR==image.parent
 assert render_html._embed_image(image.name).startswith('data:image/svg+xml;base64,')
 assert pptx_visuals.resolve_image_path(image.name)==image


def test_scene_markup_keeps_text_inert_and_identifiers_unique():
 s=specimen();s['elements'][0]['text']='<script>alert(1)</script>';s['beats'][0]['label']='" onclick="sentinel'
 h=render_html(s,3,{})
 assert '&lt;script&gt;alert(1)&lt;/script&gt;' in h
 assert 'data-object="request"' in h
 assert 'id="scene-arrow-3"' in h
 assert '&quot;' in h and '<script>alert(1)</script>' not in h


@pytest.mark.parametrize('change',[
 lambda s:s['elements'][0].update(x=-1),
 lambda s:s['elements'][0].update(w=1300),
 lambda s:s['elements'][0].update(x=float('nan')),
 lambda s:s['elements'][0].update(h=True),
 lambda s:s['elements'][0].update(padding=80),
 lambda s:s['elements'][0].update(id='b'),
 lambda s:s['elements'][0].update(id='bad" onclick="x'),
 lambda s:s['elements'][0].update(color='url(example)'),
 lambda s:s['elements'][0].update(color='none'),
 lambda s:s['elements'][2].update(to='missing'),
 lambda s:s['elements'][2].update(from_side='unknown'),
 lambda s:s['beats'][0].update(focus=['missing']),
])
def test_invalid_scenes_fail_before_either_export(change):
 s=specimen();change(s)
 with pytest.raises(ValueError): validate_scene(s)


def test_native_powerpoint_retains_editable_diagram_and_notes(tmp_path):
 from render_pptx import build_pptx
 from pptx import Presentation
 model=specimen();model['elements']=[model['elements'][2],*model['elements'][:2]]
 out=tmp_path/'scene.pptx';build_pptx({'slides':[model]},'custom',output_path=out,narrate=False,animate='none')
 prs=Presentation(out);s=prs.slides[0]
 assert len(prs.slides)==1
 assert {'scene:a','scene:b','scene:request'}.issubset({x.name for x in s.shapes})
 assert any(x.has_text_frame and x.text=='Local' for x in s.shapes)
 assert 'Original source qualification.' in s.notes_slide.notes_text_frame.text
 assert 'Spoken explanation.' in s.notes_slide.notes_text_frame.text
 assert 'Inspect request' in s.notes_slide.notes_text_frame.text
 with zipfile.ZipFile(out) as z:
  xml=z.read('ppt/slides/slide1.xml').decode()
  assert '<p:cxnSp>' in xml and '<a:tailEnd type="triangle"' in xml
  assert '<a:stCxn' in xml and '<a:endCxn' in xml
  assert not any(name.startswith('ppt/media/') for name in z.namelist())


def test_all_scene_exports_need_no_third_party_libraries():
 from scene import strip_unused_libraries
 source='<script src="https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.min.js"></script><script>local_code()</script>'
 assert strip_unused_libraries(source,{'slides':[specimen()]})=='<script>local_code()</script>'
 assert strip_unused_libraries(source,{'slides':[{'layout':'diagram'}]})==source


def test_continuity_is_explicit_and_unique():
 s=specimen();s['elements'][0]['continuity']='same-person';s['elements'][1]['continuity']='same-person'
 with pytest.raises(ValueError,match='continuity'):validate_scene(s)




def test_ellipse_connector_anchors_keep_requested_geometry(tmp_path):
 from render_pptx import build_pptx
 from pptx import Presentation
 s=specimen();s['elements'][0]['kind']='ellipse';s['elements'][1]['kind']='ellipse'
 s['elements'][2]['from_side']='bottom';s['elements'][2]['to_side']='left'
 out=tmp_path/'ellipses.pptx'
 build_pptx({'slides':[s]},'custom',output_path=out,narrate=False,animate='none')
 prs=Presentation(out);line=next(x for x in prs.slides[0].shapes if x.name=='scene:request')
 assert abs(line.begin_x-int(230*prs.slide_width/1280))<=1
 assert abs(line.begin_y-int(300*prs.slide_height/720))<=1
 assert abs(line.end_x-int(800*prs.slide_width/1280))<=1
 assert abs(line.end_y-int(240*prs.slide_height/720))<=1
 assert line._element.nvCxnSpPr.cNvCxnSpPr.stCxn.idx==4
 assert line._element.nvCxnSpPr.cNvCxnSpPr.endCxn.idx==2
