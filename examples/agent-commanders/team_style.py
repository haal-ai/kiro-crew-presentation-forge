"""Apply the supplied monthly deck's visual vocabulary, preserving the story.

Reference media stay in the generated output, not in this source repository.
"""
from pathlib import Path
import argparse
import base64
import hashlib
import io
import json
import subprocess
import sys
import zipfile
from PIL import Image, ImageOps

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parents[1]/'vendor/presentation-forge/render-presentation-slide/tools'
p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--reference', type=Path, required=True)
p.add_argument('--output', type=Path, required=True)
p.add_argument('--narration-manifest', type=Path)
p.add_argument('--voice', choices=['heart','michael'], default='heart')
a = p.parse_args()
a.output.mkdir(parents=True, exist_ok=True)
deck = json.loads((HERE/'deck.json').read_text())
manifest = {'source':str(a.reference.resolve()), 'media':[], 'status':'Internal proof of concept. No app installation.'}
with zipfile.ZipFile(a.reference) as archive:
    def asset(entry, size=None):
        raw = archive.read('ppt/media/'+entry)
        manifest['media'].append({'entry':'ppt/media/'+entry,'sha256':hashlib.sha256(raw).hexdigest()})
        image = Image.open(io.BytesIO(raw))
        if size:
            image = ImageOps.fit(image, size, centering=(.55,.5))
        out = io.BytesIO(); image.save(out, format='PNG')
        return 'data:image/png;base64,'+base64.b64encode(out.getvalue()).decode()
    artwork = asset('image18.jpeg', (380,720))
    logos = ['brand-kiro', 'brand-cognition', 'brand-claude', 'brand-cursor']

for index, slide in enumerate(deck['slides']):
    slide['font'] = 'Arial'  # Stable across PowerPoint, browser and LibreOffice.
    light = slide.get('surface') == 'light'
    slide['palette'] = ({'bg':'#FFFFFF','ink':'#000835','muted':'#405174','accent':'#003B8F','accent2':'#59008F','surface':'#EDF2FC','navy':'#000835','violet':'#59008F'} if light else
        {'bg':'#000835','ink':'#FFFFFF','muted':'#C5D5F9','accent':'#3A8BFF','accent2':'#BE8DFF','surface':'#101748','navy':'#000835','violet':'#B650FF'})
    # Blue is reserved for flow; purple marks responsibilities and retained state.
    for element in slide['elements']:
        if element.get('id') in {'knowledge','artifacts','review','approval','audit'}:
            element['stroke'] = 'violet'
    slide['elements'] += [
        {'kind':'text','id':'brand','x':1040,'y':682,'w':175,'h':32,'text':'custom','font_size':22,'color':'ink','align':'right'},
        {'kind':'text','id':'folio','x':64,'y':687,'w':70,'h':22,'text':f'{index+1:02d}','font_size':15,'color':'muted'}]

cover = deck['slides'][0]
next(e for e in cover['elements'] if e['id']=='brand')['color'] = 'paper'
cover['elements'] = [e for e in cover['elements'] if e['id'] not in {'right-label','right-words'}]
cover['elements'].insert(1, {'kind':'image','id':'brand-art','x':900,'y':0,'w':380,'h':720,'src':artwork,'description':'Abstract purple artwork from the team monthly presentation'})
# Keep the close as a decision slide; use small real tool marks as supporting cues.
close = deck['slides'][-1]
for i, source in enumerate(logos):
    close['elements'].append({'kind':'image','id':f'tool-mark-{i}','x':760+i*66,'y':420,'w':36,'h':36,'icon_file':source,'description':['Kiro','Cognition','Anthropic','Cursor'][i]+' logo from the supplied reference'})
# A dark full-bleed statement provides chapter-like contrast without adding filler.
limit = deck['slides'][10]
limit['palette']['surface'] = '#003B8F'
limit['elements'].insert(0, {'kind':'rect','id':'chapter-stripe','x':0,'y':0,'w':20,'h':720,'fill':'violet'})
for slide, narration in zip(deck['slides'], json.loads((HERE/'narration.json').read_text())):
    slide['narration'] = narration
(a.output/'deck.json').write_text(json.dumps(deck, indent=2,ensure_ascii=False)+'\n')
(a.output/'reference-provenance.json').write_text(json.dumps(manifest,indent=2)+'\n')
for kind in ['html','pptx']:
    command = [sys.executable,str(TOOLS/f'render_{kind}.py'),str(a.output/'deck.json'),'-o',str(a.output/f'deck.{kind}'),'--theme','custom']
    if kind == 'html':
        command += ['--audio-manifest',str(a.narration_manifest),'--narration-voice',a.voice] if a.narration_manifest else ['--no-narrate']
    else:
        command += ['--animate','none']
        if a.narration_manifest:command += ['--audio-from',str(a.output/'deck.html')]
    subprocess.run(command,check=True)
print(a.output.resolve())
