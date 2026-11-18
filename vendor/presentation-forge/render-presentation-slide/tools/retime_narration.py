"""retime_narration.py — replace the speaker's voice in a screen recording with a clear
neural voice, and re-time the video block by block so every new paragraph plays over
the screen it talks about.

Why not one speed factor?
    A TTS voice does not speak at the recorder's pace. Speeding a whole video (or a
    whole segment) by ONE factor drifts: sentences end before the screen shows what
    they describe, or lag behind it. This tool gives every block its own speed,
    keeps the voice at its natural pace (never stretched or pitched), and speeds up
    still screens (waiting, reading) more than moving screens (typing, scrolling).

Why paragraphs, not sentences?
    One voice clip per sentence leaves a pause after every sentence and a gap in the
    middle of a sentence that Whisper split at a pause. One clip per screen or topic
    (a paragraph, about 10-40 s) reads as natural speech. 'plan' writes paragraph
    blocks with contiguous headers by default (--group sentence for the old way), and
    'render' closes any gap left between voiced blocks (--keep-gaps to opt out).

How it works:
    1. Whisper word timestamps tie each block to its SOURCE time span.
    2. Each block's video is sped up or slowed down to last as long as the new voice.
    3. Inside a block, still screen shrinks first; moving screen stays within
       --min-speed / --max-speed.
    4. One ffmpeg pass renders a piecewise time map; the voice clips are placed on it.

Workflow:
    # 1. Paragraph blocks with exact source times -> demo.retime.txt
    python retime_narration.py plan --input demo.mov --prompt "Kiro, Custom"

    # 2. Rewrite the text under each [start-end] header in simple, clear English.
    #    Keep the headers. Merge / cut / silence blocks as explained in the file.

    # 3. Timing check, no video (voice clips are cached, re-runs are fast)
    python retime_narration.py render --input demo.mov --script demo.retime.txt --dry-run

    # 4. Render (add --range 3:39-10:00 to make one video of a series from one recording)
    python retime_narration.py render --input demo.mov --script demo.retime.txt \\
        --voice male --output demo_retimed.mp4

Voices (edge-tts, needs internet; the script text is sent to Microsoft's TTS service):
    male    en-AU-WilliamMultilingualNeural   (default)
    female  en-US-AvaMultilingualNeural
    or any edge-tts voice name (edge-tts --list-voices)

Requirements: ffmpeg/ffprobe on PATH; pip install -r requirements-retime.txt
(openai-whisper, numpy, edge-tts, truststore). Whisper is only needed for 'plan'.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import re
import subprocess
import sys
import tempfile
import wave
from dataclasses import dataclass, field
from pathlib import Path

RATE = 24000  # all voice audio is normalised to 24 kHz mono 16-bit


# ===========================================================================
# Timing core (pure: no ffmpeg, no TTS — covered by test_retime_narration.py)
# ===========================================================================

_TIME = r"\d+(?::\d{1,2}){0,2}(?:\.\d+)?"


def parse_time(text: str) -> float:
    """Parse ``SS.ss``, ``M:SS.ss`` or ``H:MM:SS.ss`` into seconds."""
    parts = text.strip().split(":")
    if not 1 <= len(parts) <= 3 or not all(parts):
        raise ValueError(f"Cannot parse time: {text!r}")
    total = 0.0
    for part in parts:
        total = total * 60 + float(part)
    return total


def fmt_ts(seconds: float) -> str:
    """Format seconds as ``M:SS.ss`` (or ``H:MM:SS.ss``)."""
    seconds = round(max(0.0, seconds), 2)
    minutes, sec = divmod(seconds, 60)
    hours, minutes = divmod(int(minutes), 60)
    return f"{hours}:{minutes:02d}:{sec:05.2f}" if hours else f"{minutes}:{sec:05.2f}"


@dataclass
class Block:
    """One narration block, tied to a span of the SOURCE video."""

    start: float
    end: float
    text: str = ""
    voice: str | None = None
    wav: str | None = None
    cut: bool = False

    @property
    def silent(self) -> bool:
        """A kept span with no new voice (treated like a pause)."""
        return not self.cut and not self.text.strip() and not self.wav


_HEADER_RE = re.compile(rf"^\[\s*({_TIME})\s*[-\u2013]\s*({_TIME})(\s[^\]]*)?\]\s*$")


def _parse_attrs(raw: str) -> tuple[bool, str | None, str | None]:
    raw = (raw or "").strip()
    wav = None
    match = re.search(r"(?:^|\s)wav=(.+)$", raw)
    if match:  # wav= is last so a path may contain spaces
        wav = match.group(1).strip()
        raw = raw[: match.start()]
    cut, voice = False, None
    for token in raw.split():
        if token == "cut":
            cut = True
        elif token.startswith("voice="):
            voice = token[len("voice="):]
        else:
            raise ValueError(f"Unknown header attribute {token!r}")
    return cut, voice, wav


def parse_script(text: str, overlap_tolerance: float = 0.05) -> list[Block]:
    """Parse a retime script.

    Format::

        # comment lines start with '#'
        [0:03.20-0:07.85]
        New sentence for what was said between 3.2 s and 7.85 s.

        [0:07.85-0:12.40 voice=female]
        Another block, with its own voice.

        [0:12.40-0:18.90 cut]
        (retake: this source span is removed from the video)

        [0:18.90-0:25.00]
        (empty body: span kept, no new voice, sped up like a pause)
    """
    blocks: list[Block] = []
    body: list[str] = []

    def close() -> None:
        if blocks:
            blocks[-1].text = " ".join(line.strip() for line in body if line.strip())
        body.clear()

    for lineno, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        header = _HEADER_RE.match(stripped)
        if header:
            close()
            start, end = parse_time(header.group(1)), parse_time(header.group(2))
            if end <= start:
                raise ValueError(f"line {lineno}: end must be after start: {stripped}")
            cut, voice, wav = _parse_attrs(header.group(3))
            blocks.append(Block(start, end, voice=voice, wav=wav, cut=cut))
        elif stripped:
            if not blocks:
                raise ValueError(f"line {lineno}: text before the first [start-end] header")
            body.append(stripped)
    close()

    if not blocks:
        raise ValueError("No [start-end] block headers found in script")
    blocks.sort(key=lambda b: b.start)
    for prev, cur in zip(blocks, blocks[1:]):
        overlap = prev.end - cur.start
        if overlap > overlap_tolerance:
            raise ValueError(
                f"Blocks overlap: [{fmt_ts(prev.start)}-{fmt_ts(prev.end)}] and "
                f"[{fmt_ts(cur.start)}-{fmt_ts(cur.end)}]"
            )
        if overlap > 0:
            cur.start = prev.end
    return blocks


def words_to_beats(
    words: list[dict],
    pause_split: float = 0.6,
    sentence_min: float = 2.0,
    max_beat: float = 14.0,
) -> list[Block]:
    """Group Whisper words (``{"word", "start", "end"}``) into sentence-sized blocks.

    A new block starts after a pause >= *pause_split*, after a sentence end once the
    block is >= *sentence_min* long, or at a comma / small pause once >= *max_beat*.
    """
    beats: list[Block] = []
    current: list[dict] = []

    def flush() -> None:
        if current:
            text = "".join(w["word"] for w in current).strip()
            beats.append(Block(current[0]["start"], max(current[-1]["end"], current[0]["start"] + 0.05), text))
            current.clear()

    for word in words:
        if current:
            gap = word["start"] - current[-1]["end"]
            dur = current[-1]["end"] - current[0]["start"]
            last = current[-1]["word"].strip()[-1:]
            if (
                gap >= pause_split
                or (last in ".?!" and dur >= sentence_min)
                or (dur >= max_beat and (gap >= 0.15 or last in ",;:"))
                or dur >= 1.5 * max_beat
            ):
                flush()
        current.append(word)
    flush()
    return beats


def segments_to_beats(segments: list[dict]) -> list[Block]:
    """Fallback when only segment-level timestamps exist."""
    return [Block(s["start"], s["end"], s["text"].strip()) for s in segments if s["end"] > s["start"]]


def _ends_sentence(text: str) -> bool:
    return text.rstrip().endswith((".", "?", "!"))


def beats_to_paragraphs(
    beats: list[Block],
    target: float = 20.0,
    max_len: float = 40.0,
    long_pause: float = 1.5,
) -> list[Block]:
    """Group sentence beats into paragraph blocks, one per screen or topic.

    One voice clip per paragraph flows naturally; one clip per sentence leaves a
    pause after every sentence, and a sentence split across two blocks gets a gap
    in its middle. A paragraph closes at a sentence end once it is >= *target* s,
    at a long pause (>= *long_pause* s, the speaker is usually moving to a new
    screen) once it is >= target/2, or past *max_len* s. A sentence is not split
    unless the pause inside it is very long (>= 2 x long_pause) or the paragraph
    reaches 1.5 x max_len. The headers are made CONTIGUOUS (each block ends where
    the next starts, the first starts at 0) so no silent gap is left between blocks.
    """
    if not beats:
        return []
    groups: list[list[Block]] = [[beats[0]]]
    for prev, beat in zip(beats, beats[1:]):
        cur = groups[-1]
        dur = prev.end - cur[0].start
        gap = beat.start - prev.end
        boundary = _ends_sentence(prev.text) or gap >= 2 * long_pause
        if (
            dur >= 1.5 * max_len
            or (boundary and dur >= max_len)
            or (boundary and dur >= target and _ends_sentence(prev.text))
            or (boundary and dur >= target / 2 and gap >= long_pause)
        ):
            groups.append([beat])
        else:
            cur.append(beat)
    paras = [Block(g[0].start, g[-1].end, " ".join(b.text.strip() for b in g if b.text.strip()))
             for g in groups]
    paras[0].start = 0.0
    for prev, nxt in zip(paras, paras[1:]):
        prev.end = nxt.start
    return paras


def close_gaps(blocks: list[Block]) -> list[Block]:
    """Extend every voiced block to the start of the next block.

    A span no header covers is played as a silent gap; between two voiced blocks
    it breaks the narration. Absorbing it into the block before keeps the voice
    flowing (the screen of that span is simply sped up with the block). Cut and
    empty (silent) blocks are left as they are.
    """
    for blk, nxt in zip(blocks, blocks[1:]):
        if not blk.cut and not blk.silent and nxt.start > blk.end:
            blk.end = nxt.start
    return blocks


def apply_range(blocks: list[Block], start: float, end: float, total: float) -> list[Block]:
    """Keep only ``[start, end]`` of the source: one video from part of a recording.

    Blocks outside the range are dropped, blocks across a boundary are clipped, and
    the rest of the source becomes cut blocks.
    """
    if not 0 <= start < end:
        raise ValueError(f"Bad range {fmt_ts(start)}-{fmt_ts(end)}")
    end = min(end, total)
    kept: list[Block] = []
    for blk in blocks:
        a, b = max(blk.start, start), min(blk.end, end)
        if b - a > 1e-3:
            kept.append(Block(a, b, blk.text, blk.voice, blk.wav, blk.cut))
    if start > 1e-3:
        kept.insert(0, Block(0.0, start, cut=True))
    if total - end > 1e-3:
        kept.append(Block(end, total, cut=True))
    return kept


def render_template(beats: list[Block], video_name: str, grouping: str = "paragraph") -> str:
    unit = ("One block per screen or topic (a paragraph of the ORIGINAL speech)" if grouping == "paragraph"
            else "One block per sentence of the ORIGINAL speech")
    lines = [
        f"# Retime script for {video_name}",
        f"# {unit}. Rewrite the text under each header",
        "# in correct, natural English that stays simple: fix grammar and strange sentences,",
        "# short sentences, common words, no slang, idioms or fillers (anyway, and so on).",
        "# Keep each block about what was said in it, and never split a sentence across blocks.",
        "# Keep the headers contiguous (each block ends where the next starts): a gap between",
        "#   two blocks is a silence in the narration.",
        "# Merge blocks: delete the header between them and set the end time of the kept",
        "#   header to the end of the merged one.",
        "# Retake / unwanted part: add 'cut' to the header, e.g. [0:12.40-0:18.90 cut]",
        "# Keep a part without voice: leave the block body empty.",
        "",
    ]
    for beat in beats:
        lines += [f"[{fmt_ts(beat.start)}-{fmt_ts(beat.end)}]", beat.text, ""]
    return "\n".join(lines)


def still_spans(change_px: list[int], fps: float, min_px: int, min_dur: float) -> list[tuple[float, float]]:
    """Turn per-step changed-pixel counts into still-screen spans.

    ``change_px[i]`` is the number of pixels that changed between analysis frame
    ``i`` (time ``i/fps``) and frame ``i+1``. A still span is a run of steps with
    fewer than *min_px* changed pixels that lasts at least *min_dur* seconds.
    """
    spans: list[tuple[float, float]] = []
    run_start: int | None = None
    for i, count in enumerate(list(change_px) + [min_px]):  # sentinel closes the last run
        if count < min_px:
            if run_start is None:
                run_start = i
        elif run_start is not None:
            start, end = run_start / fps, i / fps
            if end - start >= min_dur:
                spans.append((start, end))
            run_start = None
    return spans


def split_span(start: float, end: float, stills: list[tuple[float, float]],
               min_piece: float = 1e-3) -> list[tuple[float, float, bool]]:
    """Split ``[start, end]`` into ``(a, b, is_still)`` pieces."""
    pieces: list[tuple[float, float, bool]] = []
    cursor = start
    for s, e in stills:
        if e <= cursor or s >= end:
            continue
        s, e = max(s, cursor), min(e, end)
        if s - cursor > min_piece:
            pieces.append((cursor, s, False))
        if e - s > min_piece:
            pieces.append((s, e, True))
        cursor = e
    if end - cursor > min_piece:
        pieces.append((cursor, end, False))
    return pieces


@dataclass
class RetimeConfig:
    min_speed: float = 0.85        # slowest playback of a moving screen while the voice speaks
    max_speed: float = 2.0         # fastest playback of a moving screen while the voice speaks
    still_bias: float = 2.0        # still screen speed = moving speed ** still_bias
    max_still_speed: float = 20.0  # hard cap for a still screen while the voice speaks
    gap_speed: float = 1.5         # moving screen, nobody speaks
    gap_still_speed: float = 8.0   # still screen, nobody speaks
    lead: float = 0.10             # silence before each voice block
    tail: float = 0.35             # silence after each voice block
    words_per_second: float = 2.6  # only used for "add/remove ~N words" hints


@dataclass
class Piece:
    """A source span played back over ``out_dur`` seconds of output.

    ``src_start == src_end`` is a hold: the previous frame stays on screen.
    """

    src_start: float
    src_end: float
    out_dur: float
    kind: str                  # "speech" | "gap" | "hold" | "cut"
    still: bool = False
    block: int | None = None

    @property
    def src_dur(self) -> float:
        return self.src_end - self.src_start

    @property
    def speed(self) -> float:
        return self.src_dur / self.out_dur if self.out_dur > 0 else float("inf")


@dataclass
class BlockPlan:
    index: int
    src_start: float
    src_end: float
    kind: str                  # "speech" | "silent" | "cut"
    voice_dur: float = 0.0
    target: float = 0.0
    out_start: float = 0.0
    out_dur: float = 0.0
    moving_speed: float | None = None
    still_speed: float | None = None
    hold: float = 0.0
    overflow: float = 0.0
    warning: str | None = None


@dataclass
class Timeline:
    pieces: list[Piece] = field(default_factory=list)
    blocks: list[BlockPlan] = field(default_factory=list)

    @property
    def total_out(self) -> float:
        return sum(p.out_dur for p in self.pieces)


def solve_speech(moving: float, still: float, target: float, cfg: RetimeConfig) -> tuple[float, float, float]:
    """Return ``(moving_out, still_out, hold)`` for one voice block.

    Moving and still screen share one factor ``r``: moving plays at ``r``, still at
    ``r ** still_bias`` — so when no change is needed both play at 1x, and when the
    block must shrink the still parts shrink first. ``r`` stays within
    ``[min_speed, max_speed]``; past those bounds the still parts absorb the rest,
    then a hold (voice too long) or overflow (voice too short) is left.
    """
    def total(r: float) -> float:
        return moving / r + (still / r ** cfg.still_bias if still else 0.0)

    if total(cfg.max_speed) > target:
        moving_out = moving / cfg.max_speed
        still_out = max(target - moving_out, still / cfg.max_still_speed) if still else 0.0
        return moving_out, still_out, 0.0
    if total(cfg.min_speed) < target:
        moving_out = moving / cfg.min_speed
        if still:
            return moving_out, target - moving_out, 0.0
        return moving_out, 0.0, target - moving_out
    lo, hi = cfg.min_speed, cfg.max_speed
    for _ in range(60):  # total(r) decreases with r: bisection
        mid = (lo + hi) / 2
        if total(mid) > target:
            lo = mid
        else:
            hi = mid
    r = (lo + hi) / 2
    return moving / r, (still / r ** cfg.still_bias if still else 0.0), 0.0


def build_timeline(blocks: list[Block], voice_durs: list[float | None], stills: list[tuple[float, float]],
                   total: float, cfg: RetimeConfig | None = None) -> Timeline:
    """Plan the whole output: one or more pieces per block and per gap."""
    cfg = cfg or RetimeConfig()
    if len(blocks) != len(voice_durs):
        raise ValueError("blocks and voice_durs must have the same length")
    tl = Timeline()

    def words(seconds: float) -> int:
        return max(1, round(seconds * cfg.words_per_second))

    def out_now() -> float:
        return sum(p.out_dur for p in tl.pieces)

    def add_gap(a: float, b: float, block: int | None = None) -> None:
        for s, e, is_still in split_span(a, b, stills):
            speed = cfg.gap_still_speed if is_still else cfg.gap_speed
            tl.pieces.append(Piece(s, e, (e - s) / speed, "gap", is_still, block))

    cursor = 0.0
    for i, (blk, vdur) in enumerate(zip(blocks, voice_durs)):
        a, b = max(blk.start, cursor), min(blk.end, total)
        if b - a < 1e-3:
            continue
        if a > cursor:
            add_gap(cursor, a)
        plan = BlockPlan(i, a, b, "speech", out_start=out_now())
        if blk.cut:
            plan.kind = "cut"
            tl.pieces.append(Piece(a, b, 0.0, "cut", block=i))
        elif vdur is None:
            plan.kind = "silent"
            add_gap(a, b, i)
        else:
            subs = split_span(a, b, stills)
            moving = sum(e - s for s, e, st in subs if not st)
            still = sum(e - s for s, e, st in subs if st)
            target = cfg.lead + vdur + cfg.tail
            moving_out, still_out, hold = solve_speech(moving, still, target, cfg)
            for s, e, st in subs:
                out = still_out * (e - s) / still if st else moving_out * (e - s) / moving
                tl.pieces.append(Piece(s, e, out, "speech", st, i))
            if hold > 0:
                tl.pieces.append(Piece(b, b, hold, "hold", block=i))
            plan.voice_dur, plan.target, plan.hold = vdur, target, hold
            plan.moving_speed = moving / moving_out if moving_out > 0 else None
            plan.still_speed = still / still_out if still_out > 0 else None
            plan.overflow = max(0.0, moving_out + still_out + hold - target)
            if plan.overflow > 0.5:
                plan.warning = (
                    f"voice is {plan.overflow:.1f}s shorter than the screen at max speed: "
                    f"add ~{words(plan.overflow)} words, cut part of the span, or raise --max-speed"
                )
            elif hold > 0.75:
                plan.warning = (
                    f"voice is {hold:.1f}s longer than the screen action: the last frame holds; "
                    f"remove ~{words(hold)} words or widen the span"
                )
        plan.out_dur = out_now() - plan.out_start
        tl.blocks.append(plan)
        cursor = b
    if total - cursor > 1e-3:
        add_gap(cursor, total)
    return tl


def balanced_sum(terms: list[str]) -> str:
    """Join *terms* with '+' as a balanced tree: ``((a+b)+(c+d))``.

    ffmpeg's expression parser rejects a flat sum of about 100 terms or more
    ("Error while parsing expression" / "Cannot allocate memory"), which any
    recording longer than a couple of minutes reaches. A balanced tree has the same
    value and a depth of log2(n), so thousands of pieces parse fine.
    """
    if not terms:
        return "0"
    if len(terms) == 1:
        return terms[0]
    mid = len(terms) // 2
    return f"({balanced_sum(terms[:mid])}+{balanced_sum(terms[mid:])})"


def setpts_expr(pieces: list[Piece], var: str = "T") -> str:
    """Monotone piecewise-linear map source time -> output time, as an ffmpeg expression.

    Use as ``setpts='(<expr>)/TB'`` after ``setpts=PTS-STARTPTS``, then ``fps=N``:
    frames of fast pieces are dropped, a hold duplicates the frame before it.
    """
    terms: list[str] = []
    for p in pieces:
        if p.kind == "cut" or p.out_dur <= 0:
            continue
        if p.src_dur <= 1e-9:
            terms.append(f"gte({var},{p.src_start:.4f})*{p.out_dur:.4f}")
        else:
            terms.append(f"clip({var}-{p.src_start:.4f},0,{p.src_dur:.4f})*{p.out_dur / p.src_dur:.6f}")
    return balanced_sum(terms)


def cut_select_expr(pieces: list[Piece], var: str = "t") -> str | None:
    """``select`` expression that drops cut spans, or None when nothing is cut."""
    cuts = [p for p in pieces if p.kind == "cut"]
    if not cuts:
        return None
    inside = balanced_sum([f"between({var},{p.src_start:.4f},{p.src_end:.4f})" for p in cuts])
    return f"not({inside})"


def warp(pieces: list[Piece], t: float) -> float:
    """Python twin of :func:`setpts_expr` (source time -> output time)."""
    out = 0.0
    for p in pieces:
        if p.kind == "cut" or p.out_dur <= 0:
            continue
        if p.src_dur <= 1e-9:
            out += p.out_dur if t >= p.src_start else 0.0
        else:
            out += min(max(t - p.src_start, 0.0), p.src_dur) * p.out_dur / p.src_dur
    return out


def trim_silence(samples, rate: int, threshold: float = 0.003, keep: float = 0.03):
    """Drop leading/trailing silence (TTS engines add some) so clip timing is exact."""
    import numpy as np

    data = np.asarray(samples, dtype=np.float32)
    loud = np.flatnonzero(np.abs(data) > threshold)
    if loud.size == 0:
        return data[:0]
    margin = int(keep * rate)
    return data[max(0, loud[0] - margin): min(len(data), loud[-1] + margin + 1)]


def mix_clips(clips: list[tuple[float, object]], total: float, rate: int):
    """Place mono float sample arrays at output times; return one float32 track."""
    import numpy as np

    track = np.zeros(int(round(total * rate)) + 1, dtype=np.float32)
    for start, samples in clips:
        i = int(round(start * rate))
        if i >= len(track):
            continue
        chunk = np.asarray(samples, dtype=np.float32)[: len(track) - i]
        track[i: i + len(chunk)] += chunk
    return np.clip(track, -1.0, 1.0)


# ===========================================================================
# ffmpeg / audio helpers
# ===========================================================================

def _use_os_trust_store() -> None:
    """Verify TLS against the OS trust store (corporate proxies such as Netskope add
    their root CA there; Python's bundled certifi list does not have it)."""
    try:
        import truststore  # type: ignore

        truststore.inject_into_ssl()
    except ImportError:
        pass


def _run(cmd: list[str], what: str) -> subprocess.CompletedProcess:
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        print(f"ERROR: {what} failed:\n{result.stderr[-3000:]}", file=sys.stderr)
        sys.exit(1)
    return result


def _check_ffmpeg() -> None:
    try:
        subprocess.run(["ffmpeg", "-version"], capture_output=True, check=True)
        subprocess.run(["ffprobe", "-version"], capture_output=True, check=True)
    except (FileNotFoundError, subprocess.CalledProcessError):
        print("ERROR: ffmpeg/ffprobe not found on PATH "
              "(Windows: winget install Gyan.FFmpeg | macOS: brew install ffmpeg)", file=sys.stderr)
        sys.exit(1)


def _ffmpeg_major() -> int | None:
    out = subprocess.run(["ffmpeg", "-version"], capture_output=True, text=True).stdout
    match = re.search(r"ffmpeg version n?(\d+)\.", out)
    return int(match.group(1)) if match else None


def _probe(video: Path) -> dict:
    out = _run([
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height,avg_frame_rate,r_frame_rate:format=duration",
        "-of", "json", str(video),
    ], "ffprobe").stdout
    data = json.loads(out)
    stream = data["streams"][0]

    def rate(text: str) -> float:
        num, _, den = text.partition("/")
        return float(num) / float(den or 1) if float(den or 1) else 0.0

    fps = rate(stream.get("avg_frame_rate", "0/1")) or rate(stream.get("r_frame_rate", "0/1"))
    return {"width": int(stream["width"]), "height": int(stream["height"]), "fps": fps,
            "duration": float(data["format"]["duration"])}


def _to_wav(src: Path, dst: Path) -> None:
    """Normalise any audio file to 24 kHz mono 16-bit WAV."""
    _run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-ac", "1", "-ar", str(RATE),
          "-c:a", "pcm_s16le", str(dst)], f"audio convert {src.name}")


def _read_wav(path: Path):
    import numpy as np

    with wave.open(str(path), "rb") as fh:
        if fh.getframerate() != RATE or fh.getnchannels() != 1 or fh.getsampwidth() != 2:
            raise ValueError(f"{path} is not 24 kHz mono 16-bit")
        data = np.frombuffer(fh.readframes(fh.getnframes()), dtype=np.int16)
    return data.astype(np.float32) / 32768.0


def _write_wav(path: Path, samples) -> None:
    import numpy as np

    pcm = (np.clip(samples, -1.0, 1.0) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as fh:
        fh.setnchannels(1)
        fh.setsampwidth(2)
        fh.setframerate(RATE)
        fh.writeframes(pcm.tobytes())


# ===========================================================================
# Transcription (Whisper word timestamps)
# ===========================================================================

def _load_words(video: Path, model: str, language: str, prompt: str) -> list[dict]:
    """Return Whisper words ``{"word", "start", "end"}``. Cached in <video>.words.json."""
    cache = video.with_suffix(".words.json")
    if cache.exists():
        print(f"[transcribe] Using cached word timestamps: {cache.name}")
        data = json.loads(cache.read_text(encoding="utf-8"))
        if "words" in data:
            return data["words"]
        return [w for seg in data.get("segments", []) for w in seg.get("words", [])]
    try:
        import whisper  # type: ignore
    except ImportError:
        print("ERROR: openai-whisper not installed. pip install -r requirements-retime.txt", file=sys.stderr)
        sys.exit(1)
    _use_os_trust_store()  # first run downloads the model
    print(f"[transcribe] Whisper ({model}) with word timestamps on {video.name} ...")
    with tempfile.TemporaryDirectory(prefix="retime_audio_") as tmp:
        audio = Path(tmp) / "audio.wav"
        _run(["ffmpeg", "-y", "-v", "error", "-i", str(video), "-vn", "-ac", "1", "-ar", "16000",
              str(audio)], "audio extract")
        result = whisper.load_model(model).transcribe(
            str(audio), language=language, word_timestamps=True, fp16=False,
            initial_prompt=prompt or None, verbose=None,
        )
    words = [
        {"word": w["word"], "start": float(w["start"]), "end": float(w["end"])}
        for seg in result["segments"] for w in seg.get("words", [])
    ]
    cache.write_text(json.dumps({"words": words}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[transcribe] {len(words)} words cached -> {cache.name}")
    return words


# ===========================================================================
# Screen activity (still vs moving)
# ===========================================================================

def _detect_stills(video: Path, info: dict, args) -> list[tuple[float, float]]:
    """Find spans where the screen does not change. Cached in <video>.stills.json."""
    import numpy as np

    params = {"fps": args.activity_fps, "width": 640, "delta": args.pixel_delta,
              "min_px": args.min_changed_px, "min_dur": args.min_still}
    cache = video.with_suffix(".stills.json")
    if cache.exists():
        data = json.loads(cache.read_text(encoding="utf-8"))
        if data.get("params") == params:
            print(f"[activity] Using cached still-screen map: {cache.name}")
            return [tuple(s) for s in data["stills"]]

    width = 640
    height = max(2, int(round(width * info["height"] / info["width"] / 2)) * 2)
    frame_bytes = width * height
    print(f"[activity] Scanning screen changes at {args.activity_fps} fps ...")
    proc = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-i", str(video), "-map", "0:v:0",
         "-vf", f"fps={args.activity_fps},scale={width}:{height}:flags=area,format=gray",
         "-f", "rawvideo", "-"],
        stdout=subprocess.PIPE,
    )
    counts: list[int] = []
    prev = None
    assert proc.stdout is not None
    while True:
        buf = proc.stdout.read(frame_bytes)
        if len(buf) < frame_bytes:
            break
        cur = np.frombuffer(buf, dtype=np.uint8).astype(np.int16)
        if prev is not None:
            counts.append(int(np.count_nonzero(np.abs(cur - prev) > args.pixel_delta)))
        prev = cur
    proc.wait()
    if proc.returncode != 0:
        print("ERROR: activity scan failed", file=sys.stderr)
        sys.exit(1)

    stills = still_spans(counts, args.activity_fps, args.min_changed_px, args.min_still)
    cache.write_text(json.dumps({"params": params, "stills": stills}), encoding="utf-8")
    print(f"[activity] {len(stills)} still span(s), {sum(e - s for s, e in stills):.1f}s "
          f"of {info['duration']:.1f}s")
    return stills


# ===========================================================================
# Voice (edge-tts)
# ===========================================================================

# "male" is the default when the user does not choose.
VOICES = {
    "male": "en-AU-WilliamMultilingualNeural",
    "female": "en-US-AvaMultilingualNeural",
}
_EDGE_VOICE = re.compile(r"^[a-z]{2,3}-[A-Z]{2,}-\w+Neural$")


def resolve_voice(name: str) -> str | None:
    """'male' / 'female' -> edge-tts voice name; a full edge-tts name passes through.
    Returns None for an unknown name."""
    voice = VOICES.get(name.strip().lower(), name.strip())
    return voice if _EDGE_VOICE.match(voice) else None


def _voice_or_exit(name: str) -> str:
    voice = resolve_voice(name)
    if voice is None:
        print(f"ERROR: unknown voice {name!r}. Use 'male', 'female' or an edge-tts name "
              "such as en-GB-SoniaNeural (list them: edge-tts --list-voices)", file=sys.stderr)
        sys.exit(1)
    return voice


def _tts_edge(text: str, voice: str, speed: float, mp3: Path) -> None:
    try:
        import edge_tts  # type: ignore
    except ImportError:
        print("ERROR: edge-tts not installed. pip install -r requirements-retime.txt", file=sys.stderr)
        sys.exit(1)
    _use_os_trust_store()
    rate = f"{round((speed - 1.0) * 100):+d}%"
    asyncio.run(edge_tts.Communicate(text, voice=voice, rate=rate).save(str(mp3)))


def _voice_clip(block: Block, args, cache_dir: Path) -> Path:
    """Return a 24 kHz mono WAV for *block* (cached by content)."""
    if block.wav:
        src = Path(block.wav).expanduser()
        if not src.exists():
            print(f"ERROR: wav file not found: {src}", file=sys.stderr)
            sys.exit(1)
        key = f"wav|{src.resolve()}|{src.stat().st_mtime_ns}"
    else:
        voice = _voice_or_exit(block.voice or args.voice)
        key = f"edge|{voice}|{args.voice_speed}|{block.text}"
    out = cache_dir / f"{hashlib.sha1(key.encode('utf-8')).hexdigest()[:16]}.wav"
    if out.exists():
        return out
    if block.wav:
        _to_wav(src, out)
    else:
        mp3 = out.with_suffix(".mp3")
        _tts_edge(block.text, voice, args.voice_speed, mp3)
        _to_wav(mp3, out)
        mp3.unlink(missing_ok=True)
    return out


# ===========================================================================
# Commands
# ===========================================================================

def cmd_plan(args) -> None:
    video = Path(args.input).expanduser().resolve()
    words = _load_words(video, args.model, args.language, args.prompt)
    beats = words_to_beats(words, pause_split=args.pause_split)
    if args.group == "paragraph":
        beats = beats_to_paragraphs(beats, target=args.paragraph_target, max_len=args.paragraph_max)
    out = Path(args.out).expanduser() if args.out else video.with_suffix(".retime.txt")
    out.write_text(render_template(beats, video.name, args.group), encoding="utf-8")
    print(f"[plan] {len(beats)} {args.group} block(s) -> {out}")
    print("[plan] Rewrite the text under each header, keep the headers, then run 'render'.")


def _report(tl: Timeline, blocks: list[Block], source_dur: float) -> int:
    print("\n  #  source span              voice   screen    output  moving  still  note")
    warnings = 0
    for plan in tl.blocks:
        span = f"{fmt_ts(plan.src_start)}-{fmt_ts(plan.src_end)}"
        screen = plan.src_end - plan.src_start
        if plan.kind != "speech":
            print(f"{plan.index + 1:>3}  {span:<23} {'-':>6} {screen:>7.2f}s {plan.out_dur:>8.2f}s"
                  f"  {'':>6} {'':>6}  {plan.kind}")
            continue
        move = f"{plan.moving_speed:.2f}x" if plan.moving_speed else "-"
        still = f"{plan.still_speed:.1f}x" if plan.still_speed else "-"
        note = ""
        if plan.warning:
            warnings += 1
            note = "WARN " + plan.warning
        print(f"{plan.index + 1:>3}  {span:<23} {plan.voice_dur:>5.2f}s {screen:>7.2f}s {plan.out_dur:>8.2f}s"
              f"  {move:>6} {still:>6}  {note}")
    print(f"\n[plan] Source {fmt_ts(source_dur)} -> output {fmt_ts(tl.total_out)} | "
          f"{len(blocks)} block(s) | {warnings} warning(s)")
    return warnings


def cmd_render(args) -> None:
    video = Path(args.input).expanduser().resolve()
    script = Path(args.script).expanduser().resolve()
    output = (Path(args.output).expanduser() if args.output
              else video.with_name(f"{video.stem}_retimed.mp4")).resolve()
    work = Path(args.workdir).expanduser() if args.workdir else output.with_name(f"{output.stem}.retime-work")
    tts_dir = work / "tts"
    tts_dir.mkdir(parents=True, exist_ok=True)

    info = _probe(video)
    blocks = parse_script(script.read_text(encoding="utf-8"))
    if args.range:
        start, _, end = args.range.partition("-")
        r_start, r_end = parse_time(start), parse_time(end)
        for blk in blocks:
            if not blk.cut and not blk.silent and any(blk.start < t < blk.end for t in (r_start, r_end)):
                print(f"[range] WARN block [{fmt_ts(blk.start)}-{fmt_ts(blk.end)}] crosses the range edge: "
                      "it is clipped, so its text may describe screens that are no longer in the video. "
                      "Split the block at the edge.")
        blocks = apply_range(blocks, r_start, r_end, info["duration"])
    if not args.keep_gaps:
        blocks = close_gaps(blocks)
    print(f"[tts] Default voice: {_voice_or_exit(args.voice)} (edge-tts)")
    stills = [] if args.no_activity else _detect_stills(video, info, args)

    clips: list = []
    durations: list[float | None] = []
    speaking = [b for b in blocks if not b.cut and not b.silent]
    print(f"[tts] {len(speaking)} voice block(s) (cached in {tts_dir})")
    for blk in blocks:
        if blk.cut or blk.silent:
            clips.append(None)
            durations.append(None)
            continue
        samples = trim_silence(_read_wav(_voice_clip(blk, args, tts_dir)), RATE)
        clips.append(samples)
        durations.append(len(samples) / RATE)

    cfg = RetimeConfig(
        min_speed=args.min_speed, max_speed=args.max_speed, still_bias=args.still_bias,
        gap_speed=args.gap_speed, gap_still_speed=args.gap_still_speed,
        lead=args.lead, tail=args.tail,
    )
    tl = build_timeline(blocks, durations, stills, info["duration"], cfg)
    _report(tl, blocks, info["duration"])

    timeline_json = output.with_suffix(".timeline.json")
    timeline_json.write_text(json.dumps({
        "source": str(video), "script": str(script), "config": cfg.__dict__,
        "total_out": tl.total_out,
        "blocks": [p.__dict__ for p in tl.blocks],
        "pieces": [p.__dict__ for p in tl.pieces],
    }, indent=1), encoding="utf-8")
    print(f"[plan] Timeline -> {timeline_json}")
    if args.dry_run:
        print("[dry-run] No video rendered.")
        return

    # Voice track: each clip starts at its block's output start + lead
    placed = [(plan.out_start + cfg.lead, clips[plan.index]) for plan in tl.blocks if plan.kind == "speech"]
    voice_wav = work / "voice.wav"
    _write_wav(voice_wav, mix_clips(placed, tl.total_out, RATE))

    # Video: one pass, piecewise time map + constant frame rate.
    # Screen recordings are often variable frame rate (macOS: avg ~50 fps), so snap to 30/60.
    fps = args.fps or (60.0 if info["fps"] > 40 else 30.0)
    end_hold = sum(p.out_dur for p in tl.pieces if p.kind == "hold") + 1.0
    chain = ["setpts=PTS-STARTPTS"]
    select = cut_select_expr(tl.pieces)
    if select:
        chain.append(f"select='{select}'")
    chain += [
        f"setpts='({setpts_expr(tl.pieces)})/TB'",
        f"tpad=stop_mode=clone:stop_duration={end_hold:.3f}",
        f"fps={fps:g}",
        "scale=trunc(iw/2)*2:trunc(ih/2)*2",
        "format=yuv420p",
    ]
    graph = work / "filter.txt"
    graph.write_text(f"[0:v]{','.join(chain)}[v]", encoding="utf-8")
    major = _ffmpeg_major()
    graph_opt = (["-filter_complex_script", str(graph)] if major is not None and major < 7
                 else ["-/filter_complex", str(graph)])

    print(f"[render] Encoding {fmt_ts(tl.total_out)} at {fps:g} fps ...")
    output.parent.mkdir(parents=True, exist_ok=True)
    _run([
        "ffmpeg", "-y", "-v", "error", "-i", str(video), "-i", str(voice_wav),
        *graph_opt, "-map", "[v]", "-map", "1:a",
        "-c:v", "libx264", "-preset", args.preset, "-crf", str(args.crf),
        "-c:a", "aac", "-b:a", "160k", "-t", f"{tl.total_out:.3f}",
        "-movflags", "+faststart", str(output),
    ], "render")
    got = _probe(output)["duration"]
    print(f"[render] Done -> {output} ({fmt_ts(got)}, planned {fmt_ts(tl.total_out)})")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("plan", help="Transcribe with word timestamps and write a retime script template")
    p.add_argument("--input", required=True, help="Source video (.mov / .mp4 / .mkv)")
    p.add_argument("--out", help="Script path (default: <video>.retime.txt)")
    p.add_argument("--model", default="small", help="Whisper model (default: small)")
    p.add_argument("--language", default="en")
    p.add_argument("--prompt", default="", help="Whisper initial prompt (product names, jargon)")
    p.add_argument("--pause-split", type=float, default=0.6, help="Start a new block after a pause this long (s)")
    p.add_argument("--group", choices=("paragraph", "sentence"), default="paragraph",
                   help="paragraph (default): one block per screen/topic, contiguous, so the voice "
                        "flows; sentence: one block per sentence (finer sync, a pause after each)")
    p.add_argument("--paragraph-target", type=float, default=20.0,
                   help="Close a paragraph at the first sentence end after this many seconds")
    p.add_argument("--paragraph-max", type=float, default=40.0, help="Longest paragraph block (s)")
    p.set_defaults(func=cmd_plan)

    r = sub.add_parser("render", help="Synthesise the new voice and render the re-timed video")
    r.add_argument("--input", required=True, help="Source video")
    r.add_argument("--script", required=True, help="Retime script (from 'plan', rewritten)")
    r.add_argument("--output", help="Output video (default: <video>_retimed.mp4)")
    r.add_argument("--workdir", help="Cache dir for voice clips (default: next to output)")
    r.add_argument("--voice", default="male",
                   help=f"'male' (default, {VOICES['male']}), 'female' ({VOICES['female']}) "
                        "or any edge-tts voice name")
    r.add_argument("--voice-speed", type=float, default=1.0, help="Speaking rate (0.9 = slower, calmer)")
    r.add_argument("--min-speed", type=float, default=0.85, help="Slowest moving-screen speed")
    r.add_argument("--max-speed", type=float, default=2.0, help="Fastest moving-screen speed while speaking")
    r.add_argument("--still-bias", type=float, default=2.0, help="Still screen speed = moving speed ** bias")
    r.add_argument("--gap-speed", type=float, default=1.5, help="Moving-screen speed when nobody speaks")
    r.add_argument("--gap-still-speed", type=float, default=8.0, help="Still-screen speed when nobody speaks")
    r.add_argument("--lead", type=float, default=0.10, help="Silence before each block (s)")
    r.add_argument("--tail", type=float, default=0.35, help="Silence after each block (s)")
    r.add_argument("--no-activity", action="store_true", help="Skip still-screen detection")
    r.add_argument("--activity-fps", type=float, default=10.0)
    r.add_argument("--pixel-delta", type=int, default=12, help="Grey-level change that counts as a changed pixel")
    r.add_argument("--min-changed-px", type=int, default=12, help="Changed pixels (at 640 px width) for 'moving'")
    r.add_argument("--min-still", type=float, default=0.4, help="Shortest still span (s)")
    r.add_argument("--fps", type=float, default=0.0,
                   help="Output fps (default: 60 if the source is above 40 fps, else 30)")
    r.add_argument("--crf", type=int, default=20)
    r.add_argument("--preset", default="medium")
    r.add_argument("--dry-run", action="store_true", help="Plan and report only, no video")
    r.add_argument("--range", metavar="START-END",
                   help="Render only this part of the source, e.g. 3:39-10:00 (one video of a "
                        "series); blocks outside it are ignored")
    r.add_argument("--keep-gaps", action="store_true",
                   help="Keep spans no header covers as silent gaps (default: each voiced block "
                        "extends to the next block, so the narration has no gaps)")
    r.set_defaults(func=cmd_render)

    args = parser.parse_args()
    _check_ffmpeg()
    args.func(args)


if __name__ == "__main__":
    main()
