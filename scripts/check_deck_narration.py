#!/usr/bin/env python3
"""Check cached local deck speech without sending audio to a service."""
from pathlib import Path
import argparse
import difflib
import json
import os
import re


def check(deck_path,manifest_path,output):
    os.environ['HF_HUB_OFFLINE']='1';os.environ['TRANSFORMERS_OFFLINE']='1'
    import numpy as np
    from scipy.io import wavfile
    from scipy.signal import resample_poly
    from mlx_audio.stt.utils import load_model
    deck=json.loads(Path(deck_path).read_text());manifest_path=Path(manifest_path)
    manifest=json.loads(manifest_path.read_text());output=Path(output);output.mkdir(parents=True,exist_ok=True)
    model=load_model('mlx-community/whisper-small-asr-fp16')
    report=[]
    def words(text):return re.findall(r'[a-z0-9]+',text.lower())
    for voice,track in manifest['voices'].items():
        for i,clip in enumerate(track['clips']):
            if clip is None:continue
            rate,a=wavfile.read(manifest_path.parent/clip['file']);duration=len(a)/rate
            a=resample_poly(a.astype(np.float32)/32768,16000,rate)
            dest=output/f'{voice}-{i+1:02d}.wav';wavfile.write(dest,16000,(a*32767).astype(np.int16))
            expected=deck['slides'][i].get('narration') or deck['slides'][i].get('notes','')
            attempts=[]
            # The first pass is deterministic. Retry a poor recognition once with
            # Whisper's standard repetition recovery; retain both transcripts.
            for temperature in [0.,(0.,.2,.4,.6,.8,1.)]:
                result=model.generate(str(dest),language='en',temperature=temperature,condition_on_previous_text=False,word_timestamps=True)
                heard=' '.join(w['word'].strip() for seg in result.segments for w in seg.get('words',[]) if w['start']<duration-.05)
                score=difflib.SequenceMatcher(None,words(expected),words(heard),autojunk=False).ratio()
                attempts.append({'decoder':'greedy' if isinstance(temperature,float) else 'repetition-recovery','word_similarity':round(score,3),'heard':heard})
                if score>=.9:break
            best=max(attempts,key=lambda x:x['word_similarity'])
            report.append({'voice':voice,'slide':i+1,'word_similarity':best['word_similarity'],'duration':duration,'heard':best['heard'],'passed':best['word_similarity']>=.9,'attempts':attempts})
            print(voice,i+1,round(score,3),flush=True)
            (output/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    return all(r['passed'] for r in report)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('deck',type=Path);p.add_argument('manifest',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    raise SystemExit(0 if check(a.deck,a.manifest,a.output) else 1)
