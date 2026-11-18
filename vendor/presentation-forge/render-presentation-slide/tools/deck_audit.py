"""Report repeated visual structures before rendering. Advisory, not a score."""
from __future__ import annotations
import argparse
from collections import Counter
import json
from pathlib import Path
import re

FAMILIES = {
 'key_points':'card-grid', 'icon_grid':'card-grid', 'person_grid':'card-grid',
 'two_column':'split', 'comparison':'split', 'image_text':'split', 'explain_split':'split',
 'flow':'linear', 'icon_flow':'linear', 'progression':'linear', 'journey':'linear',
 'bullets':'list', 'checklist':'list', 'step_by_step':'list', 'agenda':'list',
 'diagram':'diagram', 'canvas':'spatial', 'column_flow':'columns',
}

def family(slide):
 if slide.get('layout') != 'scene': return FAMILIES.get(slide.get('layout'),slide.get('layout','unknown'))
 elements=slide.get('elements',[])
 # Geometric signature, not the author's composition label or the layout name.
 nodes=[e for e in elements if e.get('kind') in {'node','ellipse'}]
 large=sum(e.get('kind')=='text' and e.get('font_size',26)>=64 for e in elements)
 edges=sum(e.get('kind')=='edge' for e in elements)
 if nodes:
  xs=[e['x']+e['w']/2 for e in nodes];ys=[e['y']+e['h']/2 for e in nodes]
  axis='horizontal' if max(xs)-min(xs)>1.6*(max(ys)-min(ys)) else 'vertical' if max(ys)-min(ys)>1.6*(max(xs)-min(xs)) else 'spatial'
 else: axis='type'
 return f'scene:{axis}:{"large" if large else "body"}:{"linked" if edges else "unlinked"}'

def analyze_deck(deck):
 slides=deck.get('slides',[]);families=[family(s) for s in slides];issues=[]
 for i in range(2,len(slides)):
  if families[i]==families[i-1]==families[i-2]:
   issues.append({'kind':'repeated-composition','slides':[i-1,i,i+1],'message':'Three consecutive slides share a visual structure. Check whether the same relationship actually repeats.'})
 counts=Counter(families)
 if len(slides)>=6 and counts and counts.most_common(1)[0][1]/len(slides)>.5:
  issues.append({'kind':'dominant-composition','message':'One visual structure occupies more than half the deck. Changing layout names alone will not fix this.'})
 for i,s in enumerate(slides):
  if s.get('layout')=='scene':
   words=sum(len(re.findall(r'\S+',str(e.get('text','')))) for e in s.get('elements',[]))
  else:
   def words_in(v):
    if isinstance(v,str): return len(re.findall(r'\S+',re.sub('<[^>]+>',' ',v)))
    if isinstance(v,list): return sum(words_in(x) for x in v)
    if isinstance(v,dict): return sum(words_in(x) for k,x in v.items() if k not in {'notes','narration','mermaid','tooltips','icon_file','image','description','tooltip'})
    return 0
   words=words_in(s)
  if words>100: issues.append({'kind':'dense-copy','slides':[i+1],'message':f'{words} visible words. Move supporting detail into notes or simplify the visual.'})
 return {'slide_count':len(slides),'layout_counts':dict(Counter(s.get('layout') for s in slides)),
         'visual_structures':families,'issues':issues,
         'interpretation':'Advisory diagnostics. Diversity counts do not measure clarity, factual accuracy or audience impact.'}

if __name__=='__main__':
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('deck');parser.add_argument('-o','--output')
 args=parser.parse_args();report=analyze_deck(json.loads(Path(args.deck).read_text()))
 result=json.dumps(report,indent=2)
 if args.output: Path(args.output).write_text(result+'\n')
 print(result)
