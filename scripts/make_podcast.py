#!/usr/bin/env python3
"""Turn a podcast script into audio with local Chatterbox voices, checking every sentence.

Commands:
  validate       --request request.json --script podcast-script.json
  render         --request request.json --script podcast-script.json --out OUT
  prepare-voice  --input any-audio-or-video --output reference.wav

For every sentence, render:
  1. speaks it with the speaker's reference voice (Chatterbox Multilingual V3),
  2. trims silence and any babble after the last word,
  3. turns it back into text with Whisper and compares it with the script,
  4. tries again with another seed when words are missing or the clip is too long
     (a stall or a repeat), up to MAX_TRIES times.
Then it joins everything with fixed pauses and does one light master pass
(high-pass and loudness only: no noise filter and no time-stretch, which made
voices sound strange in tests). Heavy work stays out of the gateway process.
"""
from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

TTS_MODEL = "mlx-community/chatterbox-multilingual-v3"
STT_MODEL = "mlx-community/whisper-small-asr-fp16"
WORDS_PER_MINUTE = 140
MAX_TRIES = 6
MIN_MATCH = 0.85
SENTENCE_GAP = 0.32  # seconds between sentences of one turn
TURN_GAP = 0.55      # seconds when the speaker changes
MAX_CHUNK_WORDS = 32
MIN_VOICE_SECONDS = 15
MAX_VOICE_SECONDS = 60

# ---------------------------------------------------------------------------
# Text helpers (no heavy imports: unit-testable with the gateway Python)
# ---------------------------------------------------------------------------

_ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen "
         "fourteen fifteen sixteen seventeen eighteen nineteen").split()
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()


def int_words(n: int) -> list[str]:
    """English words for a non-negative integer (up to the billions)."""
    if n < 20:
        return [_ONES[n]]
    if n < 100:
        return [_TENS[n // 10]] + (int_words(n % 10) if n % 10 else [])
    for size, name in ((10**9, "billion"), (10**6, "million"), (1000, "thousand"), (100, "hundred")):
        if n >= size:
            rest = n % size
            return int_words(n // size) + [name] + (int_words(rest) if rest else [])
    return []


def number_words(token: str) -> list[str]:
    """'2.3' -> two point three, '1,000' -> one thousand, '80' -> eighty."""
    if re.fullmatch(r"\d{1,3}(,\d{3})+", token):
        token = token.replace(",", "")
    if "." in token:
        whole, _, frac = token.partition(".")
        return int_words(int(whole or 0)) + ["point"] + [_ONES[int(d)] for d in frac if d.isdigit()]
    return int_words(int(token)) if token.isdigit() and len(token) < 13 else [token]


def norm_words(text: str) -> list[str]:
    """Lower-case words with numbers spelled out, so the script and Whisper compare fairly."""
    t = text.lower().replace("%", " percent ").replace("$", " ").replace("-", " ")
    out: list[str] = []
    for tok in re.findall(r"[a-z']+|\d+(?:[.,]\d+)*", t):
        out.extend(number_words(tok) if tok[0].isdigit() else [tok.strip("'")])
    return [w for w in out if w]


def score(expected: str, heard: str) -> float:
    """Share of the script's letters heard, in order. Tolerates name spellings
    (Olamah for Ollama) and ignores extra words after the end, which Whisper
    often invents in the silence."""
    e, h = "".join(norm_words(expected)), "".join(norm_words(heard))
    sm = difflib.SequenceMatcher(None, e, h, autojunk=False)
    return sum(b.size for b in sm.get_matching_blocks()) / max(len(e), 1)


def max_duration(n_words: int) -> float:
    """Longest believable clip for this many words; longer means a stall, a repeat or babble."""
    return 0.45 * n_words + 0.6


def split_sentences(text: str) -> list[str]:
    """Speakable chunks: sentences, very short ones joined to the next, long ones cut at commas.

    A one- or two-word sentence on its own ("Partly.") makes Chatterbox add filler
    like "um, yeah", so it is spoken together with the next sentence.
    """
    sents = [s.strip() for s in re.split(r"(?<=[.?!])\s+", text.strip()) if s.strip()]
    joined: list[str] = []
    carry = ""
    for s in sents:
        s = (carry + " " + s).strip() if carry else s
        carry = ""
        if len(s.split()) <= 2:
            carry = s
            continue
        joined.append(s)
    if carry:
        if joined:
            joined[-1] = joined[-1] + " " + carry
        else:
            joined.append(carry)
    chunks: list[str] = []
    for s in joined:
        if len(s.split()) <= MAX_CHUNK_WORDS + 8:
            chunks.append(s)
            continue
        cur: list[str] = []
        for part in re.split(r"(?<=[,;:])\s+", s):
            if cur and len(" ".join(cur + [part]).split()) > MAX_CHUNK_WORDS:
                chunks.append(" ".join(cur))
                cur = []
            cur.append(part)
        if cur:
            chunks.append(" ".join(cur))
    return chunks


# ---------------------------------------------------------------------------
# Request / script validation
# ---------------------------------------------------------------------------

def validate_script(script: dict, request: dict) -> dict:
    speakers = {s["id"] for s in request.get("speakers", [])}
    turns = script.get("turns")
    if not isinstance(turns, list) or not 1 <= len(turns) <= 400:
        raise ValueError("The script needs between 1 and 400 turns.")
    used = set()
    total = 0
    for i, t in enumerate(turns):
        if not isinstance(t, dict) or t.get("speaker") not in speakers:
            raise ValueError(f"Turn {i + 1} names an unknown speaker; use one of {sorted(speakers)}.")
        text = t.get("text")
        words = len(text.split()) if isinstance(text, str) else 0
        if not 1 <= words <= 120:
            raise ValueError(f"Turn {i + 1} must have 1 to 120 words (it has {words}).")
        used.add(t["speaker"])
        total += words
    missing = speakers - used
    if missing:
        raise ValueError(f"These speakers never speak: {sorted(missing)}.")
    target = request.get("minutes", 5) * WORDS_PER_MINUTE
    if not 0.5 * target <= total <= 1.6 * target:
        raise ValueError(f"The script has {total} words; about {target} are needed for "
                         f"{request.get('minutes', 5)} minutes.")
    return script


# ---------------------------------------------------------------------------
# Audio helpers
# ---------------------------------------------------------------------------

def trim(a, sr):
    """Keep from the first to the last speech, using 20 ms frame energy.
    Drops a short burst that follows a long gap at the end (trailing babble)."""
    import numpy as np
    f = int(0.02 * sr)
    n = len(a) // f
    if n == 0:
        return a
    rms = np.sqrt(np.mean(a[: n * f].reshape(n, f) ** 2, axis=1) + 1e-12)
    db = 20 * np.log10(rms)
    voiced = np.where(db > db.max() - 35)[0]
    if not len(voiced):
        return a
    end = voiced[-1]
    for k in range(len(voiced) - 1, 0, -1):
        if voiced[k] - voiced[k - 1] > 20:      # gap over 0.4 s before the last burst
            if voiced[-1] - voiced[k] < 25:     # and that burst is short
                end = voiced[k - 1]
            break
    s = max(voiced[0] * f - int(0.04 * sr), 0)
    e = min((end + 1) * f + int(0.10 * sr), len(a))
    out = a[s:e].copy()
    fade = min(int(0.01 * sr), len(out) // 2)
    if fade:
        out[:fade] *= np.linspace(0, 1, fade)
        out[-fade:] *= np.linspace(1, 0, fade)
    return out


def transcribe(stt, a, sr) -> str:
    """Greedy Whisper with word times. Only words that start inside the clip are kept:
    Whisper invents text in the padding after short clips."""
    import numpy as np
    from scipy.io import wavfile
    from scipy.signal import resample_poly
    dur = len(a) / sr
    a16 = resample_poly(a, 16000, sr).astype(np.float32)
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
        path = Path(tf.name)
    try:
        wavfile.write(path, 16000, (np.clip(a16, -1, 1) * 32767).astype(np.int16))
        r = stt.generate(str(path), language="en", temperature=0.0,
                         condition_on_previous_text=False, word_timestamps=True)
    finally:
        path.unlink(missing_ok=True)
    return " ".join(w["word"].strip() for seg in r.segments for w in seg.get("words", [])
                    if w["start"] < dur - 0.05)


def write_json(path: Path, data) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    tmp.replace(path)


def stamp(t: float, comma: bool = False) -> str:
    ms = round(t * 1000)
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02}{',' if comma else '.'}{ms % 1000:03}"


# ---------------------------------------------------------------------------
# Render
# ---------------------------------------------------------------------------

def render(request_path: Path, script_path: Path, out: Path) -> None:
    import numpy as np
    import mlx.core as mx
    from scipy.io import wavfile
    from mlx_audio.tts.utils import load_model as load_tts
    from mlx_audio.stt.utils import load_model as load_stt

    if not shutil.which("ffmpeg"):
        raise SystemExit("FFmpeg is required to export the podcast.")
    req = json.loads(request_path.read_text())
    script = validate_script(json.loads(script_path.read_text()), req)
    speakers = {s["id"]: s for s in req["speakers"]}
    cache = out / "sentences"
    cache.mkdir(parents=True, exist_ok=True)
    plan = [(ti, t["speaker"], chunk) for ti, t in enumerate(script["turns"]) for chunk in split_sentences(t["text"])]
    progress = out / "progress.json"
    write_json(progress, {"phase": "Loading voices", "done": 0, "total": len(plan)})

    print("Loading models", flush=True)
    tts = load_tts(TTS_MODEL)
    stt = load_stt(STT_MODEL)
    refs = {}
    for sid, sp in speakers.items():
        sr, a = wavfile.read(sp["ref"])
        a = a[:, 0] if a.ndim > 1 else a
        refs[sid] = (mx.array(a.astype(np.float32) / 32768), sr)

    report, sr_out = [], 24000
    pieces = []  # (turn index, speaker id, chunk text, audio)
    for n, (ti, sid, chunk) in enumerate(plan):
        sp = speakers[sid]
        key = hashlib.sha256(json.dumps([sp["ref"], sp["expression"], sp["cfg"], chunk, TTS_MODEL]).encode()).hexdigest()[:16]
        wav, meta = cache / f"{key}.wav", cache / f"{key}.json"
        if wav.is_file() and meta.is_file():
            sr_out, ai = wavfile.read(wav)
            audio, entry = ai.astype(np.float32) / 32768, json.loads(meta.read_text())
        else:
            ref, ref_sr = refs[sid]
            n_words = len(norm_words(chunk))
            best = None
            for attempt in range(MAX_TRIES):
                mx.random.seed(1000 * n + attempt)
                res = list(tts.generate(text=chunk, audio_prompt=ref, audio_prompt_sr=ref_sr, lang_code="en",
                                        exaggeration=sp["expression"], cfg_weight=sp["cfg"],
                                        max_new_tokens=min(1200, 600 + 20 * n_words), verbose=False))
                if not res:
                    continue
                sr_out = res[0].sample_rate
                a = np.concatenate([np.array(r.audio).reshape(-1) for r in res]).astype(np.float32)
                if not len(a) or not np.isfinite(a).all():
                    continue
                a = trim(a, sr_out)
                heard = transcribe(stt, a, sr_out)
                m = score(chunk, heard)
                ok = m >= MIN_MATCH and len(a) / sr_out <= max_duration(n_words)
                cand = {"audio": a, "heard": heard, "match": round(m, 3), "seconds": round(len(a) / sr_out, 2),
                        "attempts": attempt + 1, "ok": ok}
                if best is None or (cand["ok"], cand["match"]) > (best["ok"], best["match"]):
                    best = cand
                if ok:
                    break
            if best is None:
                raise RuntimeError(f"No audio could be made for: {chunk[:80]}")
            audio = best.pop("audio")
            audio *= 0.1 / max(float(np.sqrt(np.mean(audio * audio))), 1e-8)
            entry = best
            wavfile.write(wav, sr_out, (np.clip(audio, -1, 1) * 32767).astype(np.int16))
            write_json(meta, entry)
        report.append({"turn": ti, "speaker": sp["name"], "text": chunk, **entry})
        pieces.append((ti, sid, chunk, audio))
        flag = "OK " if entry["ok"] else "BAD"
        print(f"{flag} {n + 1}/{len(plan)} {sp['name']}: match={entry['match']} | {chunk[:60]}", flush=True)
        write_json(progress, {"phase": "Speaking", "done": n + 1, "total": len(plan)})

    write_json(progress, {"phase": "Mixing", "done": len(plan), "total": len(plan)})
    timeline, cues, turn_starts, t = [], [], {}, 0.0
    prev = None
    for ti, sid, chunk, audio in pieces:
        if prev is not None:
            gap = SENTENCE_GAP if prev == ti else TURN_GAP
            timeline.append(np.zeros(int(gap * sr_out), np.float32))
            t += gap
        turn_starts.setdefault(ti, t)
        cues.append((t, t + len(audio) / sr_out, speakers[sid]["name"], chunk))
        timeline.append(audio)
        t += len(audio) / sr_out
        prev = ti
    full = np.concatenate(timeline)
    full *= 0.9 / max(float(np.max(np.abs(full))), 1e-8)
    raw = out / "podcast-raw.wav"
    wavfile.write(raw, sr_out, (full * 32767).astype(np.int16))
    pending = out / "podcast.pending.mp3"
    subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-y", "-i", str(raw),
                    "-af", "highpass=f=70,loudnorm=I=-16:TP=-1.5:LRA=11", "-ar", "24000", "-ac", "1",
                    "-c:a", "libmp3lame", "-b:a", "128k", "-f", "mp3", str(pending)],
                   check=True, capture_output=True, timeout=600)
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(pending), "-f", "null", "-"],
                   check=True, capture_output=True, timeout=300)
    raw.unlink(missing_ok=True)

    (out / "captions.vtt").write_text("WEBVTT\n\n" + "\n\n".join(
        f"{i + 1}\n{stamp(s)} --> {stamp(e)}\n{name}: {text}" for i, (s, e, name, text) in enumerate(cues)) + "\n")
    lines = []
    for ti, turn in enumerate(script["turns"]):
        start = turn_starts.get(ti, 0.0)
        lines.append(f"[{int(start // 60):02}:{int(start % 60):02}] {speakers[turn['speaker']]['name']}: {turn['text']}")
    (out / "transcript.txt").write_text((script.get("title") or req.get("title") or "Podcast") + "\n\n" + "\n\n".join(lines) + "\n")
    bad = [r for r in report if not r["ok"]]
    write_json(out / "qa-report.json", {"seconds": round(t, 1), "sentences": len(report), "not_ok": len(bad),
                                         "items": report})
    pending.replace(out / "podcast.mp3")
    write_json(progress, {"phase": "Ready", "done": len(plan), "total": len(plan), "notOk": len(bad)})
    print(f"DONE {out / 'podcast.mp3'} {t:.1f}s sentences={len(report)} not_ok={len(bad)}", flush=True)


# ---------------------------------------------------------------------------
# Personal voice preparation
# ---------------------------------------------------------------------------

def _mean_volume(path: Path) -> float:
    p = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-i", str(path), "-vn", "-af", "volumedetect",
                        "-f", "null", "-"], capture_output=True, text=True, timeout=120)
    m = re.search(r"mean_volume:\s*(-?[\d.]+) dB", p.stderr)
    if not m:
        raise ValueError("No sound was found in this file.")
    return float(m.group(1))


def prepare_voice(src: Path, dest: Path) -> dict:
    """Convert a recording into a reference clip: mono, 24 kHz, at most 60 s.

    Light clean only (high-pass, gentle compression, loudness), the recipe that gave
    the most natural clone. Noise reduction is deliberately not used: it made the
    cloned voice sound robotic.
    """
    if not shutil.which("ffmpeg"):
        raise ValueError("FFmpeg is required to prepare a voice.")
    mean = _mean_volume(src)
    if mean < -55:
        raise ValueError("The recording is almost silent. Check the microphone and record again.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".tmp.wav")
    subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-y", "-i", str(src), "-vn", "-ac", "1", "-ar", "24000",
                    "-t", str(MAX_VOICE_SECONDS), "-af",
                    "highpass=f=90,compand=attacks=0.02:decays=0.3:points=-70/-70|-40/-16|-20/-9|0/-5,"
                    "loudnorm=I=-16:TP=-1.5:LRA=9", "-sample_fmt", "s16", str(tmp)],
                   check=True, capture_output=True, timeout=180)
    p = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(tmp)],
                       capture_output=True, text=True, timeout=60)
    seconds = float(p.stdout.strip() or 0)
    if seconds < MIN_VOICE_SECONDS:
        tmp.unlink(missing_ok=True)
        raise ValueError(f"The recording is {seconds:.0f} seconds long. Read for at least 20 seconds.")
    tmp.replace(dest)
    warning = "The recording is quiet. For a clearer voice, speak closer to the microphone and record again." \
        if mean < -35 else ""
    return {"seconds": round(seconds, 1), "meanVolume": mean, "warning": warning}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["validate", "render", "prepare-voice"])
    ap.add_argument("--request", type=Path)
    ap.add_argument("--script", type=Path)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--input", type=Path)
    ap.add_argument("--output", type=Path)
    args = ap.parse_args()
    if args.command == "validate":
        validate_script(json.loads(args.script.read_text()), json.loads(args.request.read_text()))
        print("Script valid")
    elif args.command == "render":
        args.out.mkdir(parents=True, exist_ok=True)
        render(args.request, args.script, args.out)
    else:
        try:
            print(json.dumps(prepare_voice(args.input, args.output)))
        except (ValueError, subprocess.CalledProcessError) as exc:
            msg = str(exc) if isinstance(exc, ValueError) else "This file could not be read as audio."
            print(json.dumps({"error": msg}))
            raise SystemExit(2)


if __name__ == "__main__":
    main()
