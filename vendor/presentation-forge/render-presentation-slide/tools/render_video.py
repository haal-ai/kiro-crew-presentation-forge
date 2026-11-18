"""render_video.py — Convert a narrated presentation deck to an MP4 video.

Pipeline
--------
1. Read deck JSON → extract ``narration`` text per slide (falls back to ``notes``)
2. Render HTML presentation (calls render_html.py internally) if not already done
3. Screenshot each slide using Playwright (headless Chromium) → PNG
4. Synthesise audio for each slide narration via Kokoro TTS (offline) or edge-tts
5. Combine each PNG + audio into a per-slide clip via ffmpeg
6. Concatenate all clips into a single MP4

Requirements
------------
- ffmpeg on PATH  (winget install Gyan.FFmpeg / brew install ffmpeg)
- playwright chromium  (playwright install chromium)
- kokoro-onnx + soundfile  (pip install kokoro-onnx soundfile)
  OR edge-tts  (pip install edge-tts)  — used as fallback
- scipy  (pip install scipy)  — only for WAV silence padding

Usage
-----
    # Fastest: Kokoro TTS (offline), 1920×1080
    python render_video.py examples/decks/my-deck.json -o examples/output/my-deck.mp4

    # Use edge-tts (online, Microsoft Neural) instead of Kokoro
    python render_video.py examples/decks/my-deck.json --tts edge

    # Custom resolution and voice
    python render_video.py examples/decks/my-deck.json \\
        --width 1920 --height 1080 \\
        --voice af_heart \\
        --output examples/output/my-deck.mp4

    # Use an already-rendered HTML (skip re-render), reusing its embedded Edge TTS audio
    python render_video.py examples/decks/my-deck.json \\
        --html examples/output/my-deck.html \\
        --tts html

    # Keep per-slide PNGs and WAVs for inspection
    python render_video.py examples/decks/my-deck.json --keep-tmp

    # Use an already-rendered HTML (skip re-render)
    python render_video.py examples/decks/my-deck.json \\
        --html examples/output/my-deck.html

Flags
-----
    deck            Path to deck JSON (required)
    -o / --output   Output MP4 path (default: same folder as deck, .mp4)
    --html          Pre-rendered HTML path (skip re-render step)
    --tts           TTS engine: kokoro (default) | edge | html (reuse audio already embedded in --html)
    --voice         Kokoro voice (default: am_adam) or edge-tts voice name
    --speed         TTS speed factor — 1.0 = normal (Kokoro only)
    --pause         Silence padding at end of each slide in seconds (default: 0.5)
    --width         Slide screenshot width in px (default: 1920)
    --height        Slide screenshot height in px (default: 1080)
    --fps           Video frame rate (default: 30)
    --keep-tmp      Keep intermediate PNGs and WAVs after build
    --tmp-dir       Override temp directory location
"""
from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
SCRIPT_DIR   = Path(__file__).parent
RENDER_HTML  = SCRIPT_DIR / "render_html.py"

_KOKORO_MODEL_URL  = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx"
_KOKORO_VOICES_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin"
_KOKORO_DIR        = Path.home() / ".cache" / "kokoro-onnx"


# ---------------------------------------------------------------------------
# Guards
# ---------------------------------------------------------------------------

def _check_ffmpeg() -> None:
    if not shutil.which("ffmpeg"):
        print("ERROR: ffmpeg not found on PATH.", file=sys.stderr)
        print("  Windows: winget install Gyan.FFmpeg", file=sys.stderr)
        print("  macOS:   brew install ffmpeg", file=sys.stderr)
        sys.exit(1)


# ---------------------------------------------------------------------------
# TTS helpers
# ---------------------------------------------------------------------------

def _ensure_kokoro() -> tuple[Path, Path]:
    _KOKORO_DIR.mkdir(parents=True, exist_ok=True)
    model_path  = _KOKORO_DIR / "kokoro-v1.0.onnx"
    voices_path = _KOKORO_DIR / "voices-v1.0.bin"
    for path, url in [(model_path, _KOKORO_MODEL_URL), (voices_path, _KOKORO_VOICES_URL)]:
        if not path.exists():
            print(f"[kokoro] Downloading {path.name} …")
            urllib.request.urlretrieve(url, path)
            print(f"[kokoro] Saved → {path}")
        else:
            print(f"[kokoro] Using cached {path.name}")
    return model_path, voices_path


_kokoro_instance: object | None = None


def _get_kokoro() -> object:
    """Load Kokoro ONNX model once and cache it for the process lifetime."""
    global _kokoro_instance
    if _kokoro_instance is None:
        try:
            from kokoro_onnx import Kokoro  # type: ignore
        except ImportError:
            print("ERROR: kokoro-onnx not installed. Run: pip install kokoro-onnx soundfile", file=sys.stderr)
            sys.exit(1)
        model_path, voices_path = _ensure_kokoro()
        print("[kokoro] Loading model …")
        _kokoro_instance = Kokoro(str(model_path), str(voices_path))
        print("[kokoro] Model ready")
    return _kokoro_instance


def _synthesise_kokoro(text: str, wav_out: Path, voice: str, speed: float) -> None:
    try:
        import soundfile as sf  # type: ignore
    except ImportError:
        print("ERROR: soundfile not installed. Run: pip install soundfile", file=sys.stderr)
        sys.exit(1)

    kokoro = _get_kokoro()
    samples, sample_rate = kokoro.create(text, voice=voice, speed=speed, lang="en-us")  # type: ignore[union-attr]
    sf.write(str(wav_out), samples, sample_rate)


async def _synthesise_edge_async(text: str, mp3_out: Path, voice: str) -> None:
    try:
        import edge_tts  # type: ignore
    except ImportError:
        print("ERROR: edge-tts not installed. Run: pip install edge-tts", file=sys.stderr)
        sys.exit(1)
    comm = edge_tts.Communicate(text, voice=voice)
    await comm.save(str(mp3_out))


def _synthesise_edge(text: str, mp3_out: Path, voice: str) -> None:
    asyncio.run(_synthesise_edge_async(text, mp3_out, voice))


def _add_silence(wav_path: Path, silence_sec: float) -> None:
    """Append silence_sec of silence to a WAV file in-place."""
    if silence_sec <= 0:
        return
    try:
        import soundfile as sf  # type: ignore
        import numpy as np      # type: ignore
    except ImportError:
        return  # silence padding is best-effort

    data, rate = sf.read(str(wav_path))
    silence = np.zeros(int(rate * silence_sec), dtype=data.dtype) if data.ndim == 1 else \
              np.zeros((int(rate * silence_sec), data.shape[1]), dtype=data.dtype)
    padded = np.concatenate([data, silence])
    sf.write(str(wav_path), padded, rate)


# ---------------------------------------------------------------------------
# Slide screenshotter
# ---------------------------------------------------------------------------

def _screenshot_slides(
    html_path: Path,
    tmp_dir: Path,
    width: int,
    height: int,
    settle_ms: int,
) -> list[Path]:
    """Use Playwright to screenshot every slide → list of PNG paths."""
    try:
        from playwright.sync_api import sync_playwright  # type: ignore
    except ImportError:
        print("ERROR: playwright not installed. Run: pip install playwright && playwright install chromium", file=sys.stderr)
        sys.exit(1)

    url = html_path.as_uri()
    png_paths: list[Path] = []

    with sync_playwright() as pw:
        launch = {} if Path(pw.chromium.executable_path).is_file() else {'channel': 'chrome'}
        browser = pw.chromium.launch(headless=True, **launch)
        page = browser.new_page(viewport={"width": width, "height": height})

        print(f"[screenshot] Loading {html_path.name} …")
        page.goto(url, wait_until="networkidle", timeout=60_000)

        # Wait for fonts + initial JS work so text metrics are stable.
        try:
            page.wait_for_function(
                "() => (document.fonts ? document.fonts.status === 'loaded' : true)",
                timeout=15_000,
            )
        except Exception:
            pass
        page.wait_for_timeout(max(500, settle_ms))

        # Get total slide count from the JS runtime
        total: int = page.evaluate("() => document.querySelectorAll('.slide').length")
        if total == 0:
            # fallback: try data-slide attribute containers
            total = page.evaluate("() => window._totalSlides || 1")
        print(f"[screenshot] {total} slide(s) found")

        for i in range(total):
            # Navigate to slide i using the deck's goTo() function
            page.evaluate(f"() => {{ if (typeof goTo === 'function') goTo({i}); }}")

            # Confirm the target slide acquired the 'active' class before screenshotting
            try:
                page.wait_for_function(
                    f"() => !!document.querySelectorAll('.slide')[{i}]"
                    f"?.classList.contains('active')",
                    timeout=3000,
                )
            except Exception:
                # Fallback: force the active class directly if goTo() did not apply it
                page.evaluate(
                    f"() => document.querySelectorAll('.slide').forEach("
                    f"(s, idx) => s.classList.toggle('active', idx === {i}))"
                )
                page.wait_for_timeout(300)

            # Freeze transitions/animations and force visibility on the active slide.
            page.evaluate(
                """
                () => {
                    const active = document.querySelector('.slide.active');
                    if (!active) return;

                    const styleId = '__render_video_freeze_css';
                    if (!document.getElementById(styleId)) {
                        const style = document.createElement('style');
                        style.id = styleId;
                        style.textContent = `
                            .slide, .slide * {
                                animation: none !important;
                                transition: none !important;
                                caret-color: transparent !important;
                            }
                        `;
                        document.head.appendChild(style);
                    }

                    active.querySelectorAll('*').forEach((el) => {
                        if (!(el instanceof HTMLElement)) return;
                        const cs = window.getComputedStyle(el);
                        if (cs.opacity !== '1') el.style.opacity = '1';
                        if (cs.visibility === 'hidden') el.style.visibility = 'visible';
                        if (cs.display === 'none') el.style.display = '';
                    });
                }
                """
            )

            # Two-frame settle helps after class toggles and forced style updates.
            page.wait_for_timeout(max(250, settle_ms // 3))
            page.evaluate(
                """
                () => new Promise((resolve) => {
                    requestAnimationFrame(() => requestAnimationFrame(resolve));
                })
                """
            )

            png = tmp_dir / f"slide_{i:03d}.png"
            page.screenshot(path=str(png), full_page=False)
            png_paths.append(png)
            print(f"[screenshot] Slide {i + 1}/{total} → {png.name}")

        browser.close()

    return png_paths


# ---------------------------------------------------------------------------
# Per-slide audio
# ---------------------------------------------------------------------------

def _extract_html_audio_from_file(html_path: Path, tmp_dir: Path, pause: float = 0) -> list[Path]:
    """Extract per-slide audio from base64 narrationAudioSrcs embedded in the HTML.

    Each non-empty entry is decoded from its data URI and written as an MP3 file.
    Empty entries (slides without audio) produce a short silence WAV.
    Returns an empty list if the array is not found in the HTML.
    """
    import base64
    import re

    print("[audio] Parsing HTML for embedded narrationAudioSrcs …")
    html_text = html_path.read_text(encoding="utf-8")

    match = re.search(r"const narrationAudioSrcs\s*=\s*\[", html_text)
    if not match:
        print("WARNING: narrationAudioSrcs not found in HTML.", file=sys.stderr)
        return []

    import json
    data_uris, _ = json.JSONDecoder().raw_decode(html_text[match.end()-1:])
    if not data_uris:
        print("WARNING: No audio entries found in narrationAudioSrcs.", file=sys.stderr)
        return []

    print(f"[audio] Found {len(data_uris)} embedded audio track(s)")
    audio_paths: list[Path] = []
    for i, data_uri in enumerate(data_uris):
        if "base64," in data_uri:
            b64_data = data_uri.split("base64,", 1)[1]
            audio_bytes = base64.b64decode(b64_data)
            mp3 = tmp_dir / f"audio_{i:03d}.mp3"
            mp3.write_bytes(audio_bytes)
            print(f"[audio] Slide {i + 1}/{len(data_uris)} → {mp3.name} ({len(audio_bytes) // 1024} KB)")
            if pause > 0:
                padded = tmp_dir / f'audio_{i:03d}_paused.wav'
                subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', str(mp3),
                                '-af', f'apad=pad_dur={pause}', str(padded)],
                               check=True, timeout=30)
                audio_paths.append(padded)
            else:
                audio_paths.append(mp3)
        else:
            wav = tmp_dir / f"audio_{i:03d}.wav"
            _write_silence(wav, duration=0.8)
            print(f"[audio] Slide {i + 1}/{len(data_uris)} — empty entry, using silence")
            audio_paths.append(wav)

    return audio_paths


def _generate_audio(
    narrations: list[str],
    tmp_dir: Path,
    engine: str,
    voice: str,
    speed: float,
    pause: float,
) -> list[Path]:
    """Synthesise one audio file per slide. Returns list of audio paths."""
    audio_paths: list[Path] = []

    for i, text in enumerate(narrations):
        label = f"slide {i + 1}/{len(narrations)}"
        if not text.strip():
            # Silent slide: generate a short silence file (0.8s)
            wav = tmp_dir / f"audio_{i:03d}.wav"
            _write_silence(wav, duration=0.8)
            audio_paths.append(wav)
            print(f"[audio] {label} — no narration, using silence")
            continue

        if engine == "kokoro":
            wav = tmp_dir / f"audio_{i:03d}.wav"
            print(f"[audio] {label} — Kokoro TTS …")
            _synthesise_kokoro(text, wav, voice=voice, speed=speed)
            _add_silence(wav, pause)
            audio_paths.append(wav)
        else:  # edge
            mp3 = tmp_dir / f"audio_{i:03d}.mp3"
            print(f"[audio] {label} — edge-tts …")
            _synthesise_edge(text, mp3, voice=voice)
            audio_paths.append(mp3)

    return audio_paths


def _write_silence(wav_path: Path, duration: float = 0.8, sample_rate: int = 24_000) -> None:
    """Write a short silence WAV using soundfile if available, else raw PCM header."""
    try:
        import numpy as np  # type: ignore
        import soundfile as sf  # type: ignore
        samples = np.zeros(int(sample_rate * duration), dtype="float32")
        sf.write(str(wav_path), samples, sample_rate)
    except ImportError:
        # Minimal PCM WAV header — 24 kHz mono 16-bit silence
        import struct
        n_samples = int(sample_rate * duration)
        data_size = n_samples * 2
        with open(wav_path, "wb") as f:
            f.write(b"RIFF")
            f.write(struct.pack("<I", 36 + data_size))
            f.write(b"WAVEfmt ")
            f.write(struct.pack("<IHHIIHH", 16, 1, 1, sample_rate, sample_rate * 2, 2, 16))
            f.write(b"data")
            f.write(struct.pack("<I", data_size))
            f.write(b"\x00" * data_size)


# ---------------------------------------------------------------------------
# ffmpeg assembly
# ---------------------------------------------------------------------------

def _build_slide_clips(
    png_paths: list[Path],
    audio_paths: list[Path],
    tmp_dir: Path,
    fps: int,
) -> list[Path]:
    """Combine each PNG + audio into a per-slide MP4 clip. Returns clip paths."""
    assert len(png_paths) == len(audio_paths), "PNG and audio count mismatch"
    clip_paths: list[Path] = []

    for i, (png, audio) in enumerate(zip(png_paths, audio_paths)):
        clip = tmp_dir / f"clip_{i:03d}.mp4"
        # Probe audio duration explicitly — avoids ffmpeg -shortest cutting MP3/AAC
        # early due to encoder-delay miscalculation with Edge TTS files.
        probe = subprocess.run(
            ["ffprobe", "-v", "quiet", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", str(audio)],
            capture_output=True, text=True,
        )
        try:
            duration = float(probe.stdout.strip())
        except ValueError:
            duration = None  # fallback: use -shortest

        cmd = [
            "ffmpeg", "-y",
            "-loop", "1",
            "-framerate", str(fps),
            "-i", str(png),
            "-i", str(audio),
            "-c:v", "libx264",
            "-preset", "fast",
            "-crf", "18",
            "-tune", "stillimage",
            "-c:a", "aac",
            "-b:a", "192k",
            "-pix_fmt", "yuv420p",
            "-vf", f"scale=trunc(iw/2)*2:trunc(ih/2)*2",  # ensure even dimensions
        ]
        if duration is not None:
            cmd += ["-t", str(duration)]
        else:
            cmd += ["-shortest"]
        cmd.append(str(clip))
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            print(f"ERROR building clip {i}: {result.stderr[-500:]}", file=sys.stderr)
            sys.exit(1)
        clip_paths.append(clip)
        print(f"[ffmpeg] Clip {i + 1}/{len(png_paths)} → {clip.name}")

    return clip_paths


def _concatenate_clips(clip_paths: list[Path], output: Path, tmp_dir: Path) -> None:
    """Concatenate all per-slide clips into the final MP4."""
    concat_list = tmp_dir / "concat.txt"
    concat_list.write_text(
        "\n".join(f"file '{clip.as_posix()}'" for clip in clip_paths),
        encoding="utf-8",
    )
    cmd = [
        "ffmpeg", "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", str(concat_list),
        "-c", "copy",
        str(output),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        print(f"ERROR concatenating clips: {result.stderr[-1000:]}", file=sys.stderr)
        sys.exit(1)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Render a narrated JSON presentation deck to MP4 video.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("deck",            help="Path to deck JSON file")
    parser.add_argument("-o", "--output",  help="Output MP4 path (default: alongside deck)")
    parser.add_argument("--html",          help="Pre-rendered HTML path (skip re-render)")
    parser.add_argument("--tts",           default="kokoro", choices=["kokoro", "edge", "html"],
                        help="TTS engine: kokoro (default) | edge | html (reuse audio from --html)")
    parser.add_argument("--voice",         default="am_adam",
                        help="Kokoro voice (default: am_adam) or edge-tts voice name")
    parser.add_argument("--speed",         type=float, default=1.0,
                        help="TTS speed factor (Kokoro only, default: 1.0)")
    parser.add_argument("--pause",         type=float, default=0.5,
                        help="Silence appended after each slide audio in seconds (default: 0.5)")
    parser.add_argument("--width",         type=int, default=1920,
                        help="Screenshot width in px (default: 1920)")
    parser.add_argument("--height",        type=int, default=1080,
                        help="Screenshot height in px (default: 1080)")
    parser.add_argument("--fps",           type=int, default=30,
                        help="Video frame rate (default: 30)")
    parser.add_argument("--settle-ms",     type=int, default=1200,
                        help="Wait time in ms before screenshot capture (default: 1200)")
    parser.add_argument("--keep-tmp",      action="store_true",
                        help="Keep intermediate PNGs and WAVs")
    parser.add_argument("--tmp-dir",       help="Override temp directory location")
    args = parser.parse_args()

    _check_ffmpeg()

    deck_path = Path(args.deck).resolve()
    if not deck_path.exists():
        print(f"ERROR: deck not found: {deck_path}", file=sys.stderr)
        sys.exit(1)

    deck = json.loads(deck_path.read_text(encoding="utf-8"))
    slides = deck.get("slides", [])
    if not slides:
        print("ERROR: deck has no slides.", file=sys.stderr)
        sys.exit(1)

    narrations = [
        (s.get("narration") or s.get("notes") or "").strip()
        for s in slides
    ]

    # Output path
    if args.output:
        output_path = Path(args.output).resolve()
    else:
        output_path = deck_path.parent.parent / "output" / (deck_path.stem + ".mp4")
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # HTML path
    if args.html:
        html_path = Path(args.html).resolve()
        if not html_path.exists():
            print(f"ERROR: HTML not found: {html_path}", file=sys.stderr)
            sys.exit(1)
        print(f"[render_video] Using existing HTML: {html_path}")
    else:
        html_path = output_path.with_suffix(".html")
        print(f"[render_video] Rendering HTML → {html_path} …")
        result = subprocess.run(
            [sys.executable, str(RENDER_HTML), str(deck_path),
             "-o", str(html_path), "--theme", "light"],
            capture_output=False,
        )
        if result.returncode != 0:
            print("ERROR: HTML render failed.", file=sys.stderr)
            sys.exit(1)

    # Temp directory
    if args.tmp_dir:
        tmp_root = Path(args.tmp_dir)
        tmp_root.mkdir(parents=True, exist_ok=True)
        tmp_dir = tmp_root
        _cleanup = False
    else:
        _tmp = tempfile.mkdtemp(prefix="render_video_")
        tmp_dir = Path(_tmp)
        _cleanup = not args.keep_tmp

    tts_label = args.tts if args.tts == "html" else f"{args.tts} (voice={args.voice})"
    print(f"\n[render_video] Deck   : {deck_path.name}")
    print(f"[render_video] Slides : {len(slides)}")
    print(f"[render_video] TTS    : {tts_label}")
    print(f"[render_video] Output : {output_path}\n")

    try:
        # Step 1 — Screenshot slides
        png_paths = _screenshot_slides(
            html_path, tmp_dir, args.width, args.height, args.settle_ms
        )

        if len(png_paths) != len(slides):
            print(
                f"WARNING: {len(png_paths)} screenshots vs {len(slides)} slides in JSON — "
                "using screenshot count.", file=sys.stderr
            )
            narrations = narrations[:len(png_paths)]

        # Step 2 — Generate audio
        if args.tts == "html":
            audio_paths = _extract_html_audio_from_file(html_path, tmp_dir, args.pause)
            if not audio_paths:
                raise ValueError('The requested embedded narration is missing; refusing to substitute another voice.')
            if len(audio_paths) != len(png_paths):
                raise ValueError('Embedded narration count does not match the slides.')
        else:
            audio_paths = _generate_audio(
                narrations, tmp_dir,
                engine=args.tts, voice=args.voice, speed=args.speed, pause=args.pause,
            )

        # Step 3 — Build per-slide clips
        clip_paths = _build_slide_clips(png_paths, audio_paths, tmp_dir, args.fps)

        # Step 4 — Concatenate
        print(f"\n[ffmpeg] Concatenating {len(clip_paths)} clips …")
        _concatenate_clips(clip_paths, output_path, tmp_dir)

    finally:
        if _cleanup:
            shutil.rmtree(tmp_dir, ignore_errors=True)
        elif not args.tmp_dir:
            print(f"[render_video] Temp files kept at: {tmp_dir}")

    size_mb = output_path.stat().st_size / 1_048_576
    print(f"\n[render_video] Done: {output_path}")
    print(f"[render_video] Size: {size_mb:.1f} MB")
    print(f"[render_video] Open: start {output_path}")


if __name__ == "__main__":
    main()
