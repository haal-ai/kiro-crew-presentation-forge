"""Reference-style exports remain editable and visible in restricted previews."""
import base64
import io
import zipfile
import pytest
from PIL import Image
from test_scene_exports import specimen
from scene import render_html, validate_scene


def styled_scene():
    s = specimen()
    data = io.BytesIO(); Image.new('RGB',(10,10),'purple').save(data,format='PNG')
    s.update(font='Aptos',palette={'bg':'#000835','accent':'#B650FF'})
    s['elements'].append({'id':'logo','kind':'image','x':20,'y':20,'w':40,'h':40,'src':'data:image/png;base64,'+base64.b64encode(data.getvalue()).decode()})
    return s


def test_brand_style_and_media_survive_both_exports(tmp_path):
    from render_pptx import build_pptx
    from pptx import Presentation
    s = styled_scene(); html = render_html(s,1,{})
    assert 'data:image/png;base64,' in html and '--scene-font:Aptos' in html
    assert '#B650FF' in html
    out=tmp_path/'styled.pptx';build_pptx({'slides':[s]},'custom',output_path=out,narrate=False,animate='none')
    prs=Presentation(out)
    assert any(x.has_text_frame and x.text=='Local' for x in prs.slides[0].shapes)
    with zipfile.ZipFile(out) as z:
        assert any(x.startswith('ppt/media/') for x in z.namelist())
        assert 'Aptos' in z.read('ppt/slides/slide1.xml').decode()


@pytest.mark.parametrize('change',[
    lambda s:s.update(palette={'bg':'url(example)'}),
    lambda s:s.update(palette={'unknown':'#000000'}),
    lambda s:s.update(font='unsupported'),
    lambda s:s['elements'][-1].update(src='https://example.com/image.png'),
    lambda s:s['elements'][-1].update(src='data:image/png;base64,YWJj'),
])
def test_invalid_brand_inputs_fail_before_export(change):
    s=styled_scene();change(s)
    with pytest.raises(ValueError):validate_scene(s)


