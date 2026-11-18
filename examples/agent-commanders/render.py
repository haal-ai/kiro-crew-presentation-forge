"""Rebuild the HTML and editable PowerPoint example with this branch's renderers."""
from pathlib import Path
import argparse
import json
import subprocess
import sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
TOOLS=ROOT/'vendor/presentation-forge/render-presentation-slide/tools'
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--output',type=Path,default=ROOT/'build/visual-storytelling')
args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
subprocess.run([sys.executable,str(HERE/'compose.py')],check=True)
for kind in ['html','pptx']:
 cmd=[sys.executable,str(TOOLS/f'render_{kind}.py'),str(HERE/'deck.json'),'-o',str(args.output/f'deck.{kind}'),'--theme','custom']
 cmd+=['--no-narrate'] if kind=='html' else ['--animate','none']
 subprocess.run(cmd,check=True)
for stem in ['before','deck']:
 subprocess.run([sys.executable,str(TOOLS/'deck_audit.py'),str(HERE/f'{stem}.json'),'-o',str(args.output/f'{stem}-audit.json')],check=True,stdout=subprocess.DEVNULL)
print(args.output.resolve())
