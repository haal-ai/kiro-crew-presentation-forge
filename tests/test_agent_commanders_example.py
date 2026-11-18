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
from deck_audit import analyze_deck


def test_complete_example_and_storyboard_validate():
 deck=json.loads((ROOT/'examples/agent-commanders/deck.json').read_text())
 schema=json.loads((TOOLS.parent/'deck.schema.json').read_text())
 assert list(Draft7Validator(schema).iter_errors(deck))==[]
 assert len(deck['slides'])==12
 assert len(json.loads((ROOT/'examples/agent-commanders/storyboard.json').read_text()))==12
 for s in deck['slides']: validate_scene(s)
 assert not any(x['kind']=='dense-copy' for x in analyze_deck(deck)['issues'])
