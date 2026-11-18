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


def test_mixed_layout_names_are_still_detected_as_one_structure():
 report=analyze_deck({'slides':[{'layout':x} for x in ['key_points','icon_grid','person_grid']]*2})
 assert any(x['kind']=='repeated-composition' for x in report['issues'])
 assert any(x['kind']=='dominant-composition' for x in report['issues'])


def test_intake_prompt_requires_composition_planning():
 # Read the function through AST: avoid loading a gateway or its credentials.
 import ast
 tree=ast.parse((ROOT/'backend/routes.py').read_text())
 node=next(n for n in tree.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='_DECK_STEP' for t in n.targets))
 step=ast.literal_eval(node.value)
 assert 'storyboard.json' in step and 'deck_audit.py' in step
 assert 'Different layout names' in step

