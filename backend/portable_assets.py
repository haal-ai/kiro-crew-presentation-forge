"""Optional private deployment assets. Shared source contains no private defaults."""
from pathlib import Path
import json
import os
import re


def settings():
    raw = os.environ.get('KIRO_CREW_PRIVATE_CONFIG')
    path = Path(raw).expanduser() if raw else Path.home() / '.config' / 'kiro-crew' / 'private-integrations.json'
    if not path.exists():
        return {}
    try:
        value = json.loads(path.read_text()).get('presentation_forge', {})
        if not isinstance(value, dict):
            raise ValueError('Expected object')
        return value
    except (OSError, ValueError, AttributeError) as exc:
        raise ValueError('Private presentation configuration could not be read.') from exc


def custom_theme():
    raw = settings().get('theme_file')
    if not raw:
        return {}
    try:
        value = json.loads(Path(raw).expanduser().read_text())
        if not isinstance(value, dict):
            raise ValueError('Expected theme object')
        return value
    except (OSError, ValueError) as exc:
        raise ValueError('The configured private presentation theme could not be read.') from exc


def normalize_theme(value):
    name = str(value or os.environ.get('PRESENTATION_THEME', 'light'))
    aliases = settings().get('theme_aliases', {})
    if not isinstance(aliases, dict):
        raise ValueError('Private theme aliases must be an object.')
    return str(aliases.get(name, name))


def private_voice_entries():
    raw = settings().get('voices_dir')
    if not raw:
        return []
    directory = Path(raw).expanduser()
    try:
        values = json.loads((directory / 'voices.json').read_text())['voices']
        if not isinstance(values, list):
            raise ValueError('Expected a voice list')
        out = []
        for voice in values:
            if not isinstance(voice, dict):
                raise ValueError('Expected a voice object')
            name = str(voice.get('id', ''))
            filename = str(voice.get('file', ''))
            if not re.fullmatch(r'[a-z][a-z0-9_-]{0,79}', name) or Path(filename).name != filename:
                raise ValueError('Invalid private voice reference')
            reference = directory / filename
            if not reference.is_file():
                raise ValueError('Missing private voice reference')
            out.append({**voice, 'ref': str(reference), 'builtin': False})
        return out
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError('The configured private voice catalogue could not be read.') from exc


def voice_reference(builtin, name):
    if not re.fullmatch(r'[a-z][a-z0-9_-]{0,79}', str(name)):
        raise ValueError('Invalid voice reference')
    for voice in private_voice_entries():
        if voice['id'] == name:
            return Path(voice['ref'])
    return Path(builtin) / (name + '.wav')
