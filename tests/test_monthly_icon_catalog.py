"""Brand marks resolve in both exporters without modifying existing glyphs."""
import json
from pathlib import Path
import pytest
from test_scene_exports import TOOLS, specimen
from scene import render_html, validate_scene
from pptx_visuals import resolve_icon_path


def test_extracted_brand_catalog_resolves_and_tracks_source():
    from render_html import _load_brand_icons
    catalog=json.loads((TOOLS.parent/'icons/brands/catalog.json').read_text())
    assert len(catalog['assets'])==7
    icons=_load_brand_icons()
    for name,entry in catalog['assets'].items():
        assert entry['source_sha256'] and entry['tint'] is False
        assert name in icons and resolve_icon_path(name).is_file()
    scene=specimen();scene['elements'].append({'kind':'image','id':'mark','x':20,'y':20,'w':48,'h':48,'icon_file':'brand-kiro'})
    assert 'data:image/png;base64,' in render_html(scene,1,{})
    scene['elements'][-1]['icon_file']='brand-missing'
    with pytest.raises(ValueError):validate_scene(scene)
