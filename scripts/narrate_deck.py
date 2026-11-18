#!/usr/bin/env python3
"""Synthesize cached local Heart/Michael narration for an authored deck.

Run with the optional MLX runtime, not inside the gateway event loop.
No model or dependency download is attempted. Expression is not speed or pitch.
"""
from pathlib import Path
import argparse
import hashlib
import json
import math
import os
import re

ROOT=Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(ROOT))
from backend.portable_assets import voice_reference
MODEL='mlx-community/chatterbox-multilingual-v3'

def text_for(slide):
    return str(slide.get('narration') or slide.get('notes') or '').strip()

def text_digest(slides):
    return hashlib.sha256(json.dumps([text_for(s) for s in slides],ensure_ascii=False).encode()).hexdigest()


def speech_chunks(text, limit=75):
    """Keep original words in order while bounding autoregressive speech work."""
    result=[]
    for paragraph in re.split(r'\n\s*\n|\n', text):
        current=[]
        for sentence in re.split(r'(?<=[.!?])\s+', paragraph.strip()):
            words=sentence.split()
            if current and len(current)+len(words)>limit:
                result.append(' '.join(current));current=[]
            while len(words)>limit:
                if current:result.append(' '.join(current));current=[]
                result.append(' '.join(words[:limit]));words=words[limit:]
            current.extend(words)
        if current:result.append(' '.join(current))
    return result

def synthesize(deck, output, voices=('heart','michael'), expression=.8):
    if not math.isfinite(expression) or not .8 <= expression <= 1:
        raise ValueError('Expression must be between 0.8 and 1.')
    if not voices or any(v not in {'heart','michael'} for v in voices):
        raise ValueError('Choose Heart or Michael.')
    slides=deck.get('slides',[])
    if not slides or any(len(text_for(s).split())>300 for s in slides):
        raise ValueError('Use at most 300 narration words per slide, or leave a slide silent.')
    os.environ['HF_HUB_OFFLINE']='1'
    os.environ['TRANSFORMERS_OFFLINE']='1'
    import numpy as np
    import mlx.core as mx
    from scipy.io import wavfile
    from mlx_audio.tts.utils import load_model
    output=Path(output);output.mkdir(parents=True,exist_ok=True)
    manifest={'engine':'chatterbox','model':MODEL,'expression':expression,'cfg_weight':.3,
              'synthesis':'bounded-paragraphs-v1',
              'pause_seconds':2.5,'text_digest':text_digest(slides),'default_voice':voices[0],'voices':{}}
    model=None
    for voice in voices:
        reference=voice_reference(ROOT/'assets/demo-voices', voice)
        ref_hash=hashlib.sha256(reference.read_bytes()).hexdigest()
        rate, raw=wavfile.read(reference)
        ref=mx.array(raw.astype(np.float32)/32768)
        clips=[]
        for index,slide in enumerate(slides):
            text=text_for(slide)
            if not text:
                clips.append(None);continue
            key=hashlib.sha256(json.dumps([text,voice,ref_hash,expression,.3,MODEL,'bounded-paragraphs-v1']).encode()).hexdigest()
            name=f'{voice}-{index+1:02d}-{key[:12]}.wav';dest=output/name
            if not dest.is_file():
                if model is None:model=load_model(MODEL)
                pieces=[];sample_rate=None
                for part,chunk in enumerate(speech_chunks(text)):
                    part_key=hashlib.sha256(json.dumps([chunk,voice,ref_hash,expression,.3,MODEL]).encode()).hexdigest()
                    part_file=output/f'part-{part_key[:20]}.wav'
                    if part_file.is_file():
                        sr,pcm=wavfile.read(part_file);audio=pcm.astype(np.float32)/32768
                    else:
                        mx.random.seed(42+index+part*100)
                        results=list(model.generate(text=chunk,audio_prompt=ref,audio_prompt_sr=rate,
                            lang_code='en',exaggeration=expression,cfg_weight=.3,max_new_tokens=2400,verbose=False))
                        audio=np.concatenate([np.array(r.audio).reshape(-1) for r in results])
                        sr=results[0].sample_rate
                        if not len(audio) or not np.isfinite(audio).all():raise ValueError('Invalid paragraph audio.')
                        audio*=min(1.,.97/max(float(np.max(np.abs(audio))),1e-8))
                        wavfile.write(part_file,sr,(audio*32767).astype(np.int16))
                        del results
                        mx.clear_cache()
                    if sample_rate is not None and sr!=sample_rate:raise ValueError('Inconsistent paragraph sample rate.')
                    sample_rate=sr
                    if pieces:pieces.append(np.zeros(int(sr*.3),dtype=np.float32))
                    pieces.append(audio)
                    print(f'{voice}: slide {index+1}, paragraph {part+1} complete',flush=True)
                audio=np.concatenate(pieces)
                if not len(audio) or not np.isfinite(audio).all() or np.max(np.abs(audio))<1e-5:
                    raise ValueError('Chatterbox returned invalid or silent audio.')
                audio*=min(1.,.97/max(float(np.max(np.abs(audio))),1e-8))
                wavfile.write(dest,sample_rate,(audio*32767).astype(np.int16))
            sr,samples=wavfile.read(dest)
            duration=len(samples)/sr
            if not .5 <= duration <= 180:raise ValueError('Unexpected narration duration.')
            clips.append({'file':name,'duration':duration,'sha256':hashlib.sha256(dest.read_bytes()).hexdigest()})
            print(f'{voice}: slide {index+1}/{len(slides)}, {duration:.1f}s',flush=True)
        manifest['voices'][voice]={'label':voice.title(),'reference_sha256':ref_hash,'clips':clips}
        (output/'narration.json').write_text(json.dumps(manifest,indent=2)+'\n')
    return output/'narration.json'

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('deck',type=Path);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--voice',choices=['heart','michael','both'],default='both')
    p.add_argument('--expression',type=float,default=.8)
    a=p.parse_args()
    print(synthesize(json.loads(a.deck.read_text()),a.output,('heart','michael') if a.voice=='both' else (a.voice,),a.expression))
