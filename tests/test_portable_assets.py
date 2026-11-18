"""Private deployment assets stay outside source and preserve configured behavior."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend import portable_assets as assets


def configure(tmp_path, monkeypatch, value):
    config = tmp_path / 'private.json'
    config.write_text(json.dumps({'presentation_forge': value}))
    monkeypatch.setenv('KIRO_CREW_PRIVATE_CONFIG', str(config))
    return config


def test_missing_configuration_uses_portable_defaults(tmp_path, monkeypatch):
    monkeypatch.setenv('KIRO_CREW_PRIVATE_CONFIG', str(tmp_path / 'absent.json'))
    monkeypatch.delenv('PRESENTATION_THEME', raising=False)
    assert assets.settings() == {}
    assert assets.custom_theme() == {}
    assert assets.private_voice_entries() == []
    assert assets.normalize_theme(None) == 'light'
    monkeypatch.setenv('PRESENTATION_THEME', 'dark')
    assert assets.normalize_theme(None) == 'dark'


def test_private_theme_alias_palette_and_native_template(tmp_path, monkeypatch):
    theme = tmp_path / 'theme.json'
    theme.write_text(json.dumps({'html': {'bg_color': '#243447'},
                                'slots': {'accent1': '8653AA'}}))
    configure(tmp_path, monkeypatch, {'theme_file': str(theme), 'theme_aliases': {'legacy-brand': 'custom'}})
    assert assets.normalize_theme('legacy-brand') == 'custom'
    assert assets.custom_theme()['html']['bg_color'] == '#243447'
    # Load a fresh tool module so the configured palette is resolved for this deployment.
    tools = ROOT / 'vendor/presentation-forge/render-presentation-slide/tools'
    sys.path.insert(0, str(tools))
    spec = importlib.util.spec_from_file_location('private_pptx_theme', tools / 'pptx_theme.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    xml = module.theme_xml('custom')
    assert b'8653AA' in xml and b'Presentation Forge custom' in xml


def test_private_voice_lookup_and_reference_validation(tmp_path, monkeypatch):
    voice = tmp_path / 'example.wav'
    voice.write_bytes(b'synthetic test fixture')
    catalog = tmp_path / 'voices.json'
    catalog.write_text(json.dumps({'voices': [{'id': 'example-voice', 'file': voice.name}]}))
    configure(tmp_path, monkeypatch, {'voices_dir': str(tmp_path)})
    assert assets.voice_reference(tmp_path / 'builtin', 'example-voice') == voice
    assert not assets.private_voice_entries()[0]['builtin']
    catalog.write_text(json.dumps({'voices': [{'id': 'example-voice', 'file': '../outside.wav'}]}))
    with pytest.raises(ValueError, match='private voice catalogue'):
        assets.private_voice_entries()
    with pytest.raises(ValueError, match='Invalid voice reference'):
        assets.voice_reference(tmp_path, '../outside')


def test_invalid_config_does_not_silently_replace_private_assets(tmp_path, monkeypatch):
    config = configure(tmp_path, monkeypatch, {'theme_file': str(tmp_path / 'missing')})
    with pytest.raises(ValueError, match='private presentation theme'):
        assets.custom_theme()
    config.write_text('not json')
    with pytest.raises(ValueError, match='Private presentation configuration'):
        assets.settings()


def test_source_contains_only_synthetic_bundled_voices():
    catalog = json.loads((ROOT / 'assets/demo-voices/voices.json').read_text())
    assert len(catalog['voices']) == 6
    assert all(v['kind'] == 'synthetic' for v in catalog['voices'])
    assert (ROOT / 'backend/portable_assets.py').read_bytes() == (ROOT / 'vendor/presentation-forge/render-presentation-slide/tools/portable_assets.py').read_bytes()


@pytest.mark.parametrize('renderer,suffix', [('render_html.py', 'html'), ('render_pptx.py', 'pptx')])
def test_renderer_cli_accepts_private_theme_alias(tmp_path, monkeypatch, renderer, suffix):
    import subprocess
    configure(tmp_path, monkeypatch, {'theme_aliases': {'legacy-brand': 'custom'}})
    source = tmp_path / 'deck.json'
    source.write_text(json.dumps({'title': 'Portable example', 'slides': [
        {'layout': 'title', 'title': 'Portable example', 'subtitle': 'Synthetic fixture'}]}))
    target = tmp_path / ('deck.' + suffix)
    command = [sys.executable, str(ROOT / 'vendor/presentation-forge/render-presentation-slide/tools' / renderer),
               str(source), '-o', str(target), '--theme', 'legacy-brand']
    if suffix == 'html':
        command.append('--no-narrate')
    subprocess.run(command, check=True, capture_output=True)
    assert target.is_file() and target.stat().st_size > 0
