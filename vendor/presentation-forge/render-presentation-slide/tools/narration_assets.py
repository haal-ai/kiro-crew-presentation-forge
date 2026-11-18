"""Read verified local speech tracks; no TTS or network work in the renderer."""
import base64
import hashlib
import json
from pathlib import Path
import wave
import shutil
import subprocess


def load_manifest(path, slides):
    path=Path(path).resolve();manifest=json.loads(path.read_text())
    digest=hashlib.sha256(json.dumps([str(s.get('narration') or s.get('notes') or '').strip() for s in slides],ensure_ascii=False).encode()).hexdigest()
    if manifest.get('engine')!='chatterbox' or manifest.get('text_digest')!=digest:
        raise ValueError('Narration manifest does not match this deck or engine. Regenerate narration.')
    if not .8 <= manifest.get('expression',0) <= 1 or manifest.get('cfg_weight')!=.3:
        raise ValueError('Invalid Chatterbox expression or guidance setting.')
    voices={}
    for name,track in manifest.get('voices',{}).items():
        if name not in {'heart','michael'} or len(track['clips'])!=len(slides):
            raise ValueError('Invalid voice or narration clip count.')
        clips=[]
        for slide,clip in zip(slides,track['clips']):
            spoken=bool(str(slide.get('narration') or slide.get('notes') or '').strip())
            if clip is None:
                if spoken:raise ValueError('A narrated slide has no audio clip.')
                clips.append('');continue
            file=(path.parent/clip['file']).resolve()
            if not file.is_relative_to(path.parent) or file.suffix!='.wav':
                raise ValueError('Narration clips must be local WAV files below the manifest.')
            data=file.read_bytes()
            if len(data)>20_000_000 or hashlib.sha256(data).hexdigest()!=clip['sha256']:
                raise ValueError('Narration clip changed or is too large.')
            with wave.open(str(file)) as wav:
                if wav.getnframes()==0:raise ValueError('Empty narration audio.')
            ffmpeg=shutil.which('ffmpeg')
            if not ffmpeg:raise ValueError('FFmpeg is required to package local narration for HTML and PowerPoint.')
            # Codec conversion only. No speed, pitch, filtering or voice effects.
            encoded=subprocess.run([ffmpeg,'-v','error','-i',str(file),'-vn','-codec:a','libmp3lame','-b:a','128k','-f','mp3','pipe:1'],capture_output=True,check=True,timeout=60).stdout
            clips.append('data:audio/mp3;base64,'+base64.b64encode(encoded).decode())
        voices[name]={'label':name.title(),'sources':clips}
    default=manifest.get('default_voice')
    if default not in voices:raise ValueError('Default voice is not available.')
    pause=manifest.get('pause_seconds',2.5)
    if not isinstance(pause,(int,float)) or not .5 <= pause <= 8:raise ValueError('Invalid observation pause.')
    return voices,default,pause
