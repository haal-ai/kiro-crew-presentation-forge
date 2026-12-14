---
name: presentation-forge-toolkit
description: Thin app-facing skill for the Presentation Forge Kiro Crew app. Points the agent at the vendored render toolchain, bootstraps a dedicated virtualenv on first use, and defines the canonical command shapes (HTML, editable PPTX, narrated MP4, YouTube research to an analysis deck, podcast research to an analysis deck, re-voicing a screen recording) plus the ffmpeg presence-check for the video paths. Load when authoring or rendering a Presentation Forge deck, researching a subject on YouTube or a podcast, or replacing the voice in a screen recording.
triggers: presentation forge, render deck, deck.json, render_html, render_pptx, render_video, narrated deck, pptx, slides, youtube research, youtube transcripts, analyse youtube videos, podcast research, podcast transcripts, spotify podcast, analyse a podcast, podcast to deck, re-voice, revoice, replace my voice, screen recording, retime narration
---

# Presentation Forge — app skill

This app is a **thin wrapper** around the Presentation Forge render CLI. The renderers
are standalone Python scripts under the vendored payload and are invoked **as
subprocesses** through a dedicated virtualenv — never imported into the gateway process.

The full authoring contract (deck model, layouts, narration, themes, icons) is the
vendored skill loaded as this agent's prompt:
`~/.kiro/crew/apps/presentation-forge/vendor/presentation-forge/render-presentation-slide/SKILL.md`.
This file only covers the **mechanics**: bootstrap, path resolution, command shapes.

## Concept cards

For a concept card request, follow the bundled `skills/create-concept-card/SKILL.md` before starting any deck workflow. Collect the source location, what the diagram should show, and what the audience should remember. Use the user's output folder or the Presentation Forge workspace. Run the card renderer with system Python 3 and return both the SVG and Mermaid files. This workflow needs no deck environment setup.

```bash
CARD_SKILL="$HOME/.kiro/crew/apps/presentation-forge/skills/create-concept-card"
python3 "$CARD_SKILL/scripts/render_card.py" "$BRIEF_JSON" "$OUTPUT_STEM"
```

## 0. First-use bootstrap (run silently, idempotent)

For exact playback of an approved PowerPoint, read
`vendor/presentation-forge/render-presentation-slide/references/approved-reference.md`.
Use `scripts/render_reference_deck.py` with the source PPTX directly. Keep its
original notes, objects and order. Do not replace it with a generated storyboard.
Use authored scenes and the four themes for new, freely composed presentations.

Before the first render, ensure the venv exists. Skill linking is owned by the app
bridge at enable time (it creates `~/.kiro/crew/skills/presentation-forge-toolkit`), so
this bootstrap only builds the venv and is a no-op once satisfied:

```bash
APP=~/.kiro/crew/apps/presentation-forge
VENV="$APP/data/vendor/presentation-forge/.venv"
[ -x "$VENV/bin/python" ] || bash "$APP/scripts/install.sh"
# Self-heal an older venv (local installs and updates do not re-run install.sh):
"$VENV/bin/python" -c "import yt_dlp, youtube_transcript_api, truststore, numpy" 2>/dev/null || \
  "$VENV/bin/pip" install "yt-dlp>=2026.8.19" "youtube-transcript-api>=1.2.4" "truststore>=0.10.4" "numpy>=1.26"
```

Updating the app replaces the bundled renderer under `vendor/` while preserving
the Python environments and other runtime data under `data/`. An older copy under
`data/vendor/presentation-forge/render-presentation-slide/` is not used or deleted.

## 1. Resolve paths once per session

```bash
APP=~/.kiro/crew/apps/presentation-forge
VENDOR="$APP/vendor/presentation-forge"
VENV="$APP/data/vendor/presentation-forge/.venv"
PY="$VENV/bin/python"                          # Windows: "$VENV/Scripts/python.exe"
TOOLS="$VENDOR/render-presentation-slide/tools"
```

The render scripts resolve their siblings (`icons/`, `references/`, `deck.schema.json`,
`custom_theme.xml`) relative to their own location, so **do not move or rewrite paths**
inside the vendored tree — run the scripts in place via `$PY`.

## 2. Command shapes

```bash
# HTML — the primary authoring / review surface
"$PY" "$TOOLS/render_html.py"  deck.json -o out/deck.html --theme custom

# PPTX — editable PowerPoint (native titles, bullets, tables, shapes, charts)
"$PY" "$TOOLS/render_pptx.py"  deck.json -o out/deck.pptx --theme custom --audio-from out/deck.html

# Narrated HTML -> MP4 (requires ffmpeg on PATH — see §3). Reuse the rendered HTML so
# audio is not regenerated, and pin edge to avoid the optional kokoro model download.
"$PY" "$TOOLS/render_video.py" deck.json --html out/deck.html --tts edge \
  --width 1920 --height 1080 --fps 30 -o out/deck.mp4
```

Themes: `custom` (default), `dark`, `light`, `high-contrast`.

### 2a. YouTube research → analysis deck

Full workflow (filters, how to analyse, deck shape): load
`$VENDOR/render-presentation-slide/references/youtube-research.md`. The packages it needs
(`yt-dlp`, `youtube-transcript-api`, `truststore`) are already in the app venv — ignore
the `pip install -r requirements-research.txt` line in that guide.

```bash
OUT=~/.kiro/crew/workspace/presentation-forge/research/<topic-slug>
"$PY" "$TOOLS/youtube_research.py" --subject "<subject>" --query "<other phrasing>" \
  --days 30 --max-videos 12 --out "$OUT"
# read $OUT/sources.md + $OUT/transcripts/*.txt, write $OUT/deck.json, then:
"$PY" "$TOOLS/render_html.py" "$OUT/deck.json" -o "$OUT/deck.html" --theme custom
```

Exit code 2 = no transcript found: widen `--days`, drop `--must-include`, add queries.

### 2c. Podcast research → analysis deck

Twin of 2a for **podcasts** (Spotify / Apple / RSS). Spotify audio is DRM, so a Spotify
URL is resolved to the show's public RSS feed, then transcripts come (cheapest first) from
an RSS `<podcast:transcript>` tag, a transcript link in the show notes, or local Whisper of
the episode MP3. Full workflow: load
`$VENDOR/render-presentation-slide/references/podcast-research.md`. Needed packages
(`requests`, `truststore`) are in the venv; Whisper (for episodes with no text transcript)
installs on first use like 2b and needs ffmpeg (§3) — pass `--no-whisper` to skip it.

Two modes, decided by episode count:
- **holistic** (`--show`, many episodes): survey a show on a subject across episodes.
- **deep-dive** (`--url`, 1–4 episodes): one source is not a survey — enrich the specialist
  or unclear terms with `web_search` before building the deck.

```bash
OUT=~/.kiro/crew/workspace/presentation-forge/research/<topic-slug>
# one episode (deep-dive)
"$PY" "$TOOLS/podcast_research.py" --url https://open.spotify.com/episode/XXXX \
  --subject "<subject>" --out "$OUT"
# a whole show on a subject (holistic)
"$PY" "$TOOLS/podcast_research.py" --show https://open.spotify.com/show/YYYY \
  --subject "<subject>" --must-include <word> --latest 40 --max-episodes 8 --out "$OUT"
# read $OUT/sources.md + $OUT/transcripts/*.txt, write $OUT/deck.json, then render as in §2.
```

Exit code 2 = no transcript found: widen `--latest`, drop `--must-include`, or allow Whisper.

### 2b. Re-voice a screen recording

Full workflow (rewrite rules, `cut`, QA): load
`$VENDOR/render-presentation-slide/references/retime-narration.md`. Needs ffmpeg (§3).

**Voice:** ask the user "male or female voice?" when you collect the inputs. If they do
not say, use `male` and do not block on the question.
`male` = `en-AU-WilliamMultilingualNeural`, `female` = `en-US-AvaMultilingualNeural`.

**Blocks are paragraphs, not sentences.** `plan` writes one block per screen or topic
(10–40 s) with contiguous headers, and `render` closes gaps between voiced blocks: one
voice clip per sentence leaves a pause after each sentence and gaps inside split
sentences. Keep the headers contiguous and never split a sentence across blocks.

**The rewrite (step 2 below):** rewrite, do not transcribe. The speaker is often not a
native English speaker. Make the text correct, natural English — fix grammar, word
order, tenses, articles, prepositions and wrong word choices, and rebuild sentences that
sound strange — but keep it simple: short sentences, common international words, no
slang, no idioms. Drop fillers and spoken glue ("uh", "anyway", "and so on", "as you can
see"). Keep the speaker's topics and their order. Fix misheard names from frames of the
video and from the product docs; spell out acronyms ("AI-DLC" = AI-Driven Development
Life Cycle). Full rules and an example: `references/retime-narration.md`.

**Long recordings:** more than ~6 minutes or several topics → propose a series (topic,
source range, length), then render each part from the ORIGINAL recording with
`--range START-END`, named `revoiced-1-<slug>.mp4`, `revoiced-2-<slug>.mp4`, ...

**Whisper is installed on first use only** (about 2 GB with torch, a few minutes). Tell
the user before you start it, then:

```bash
"$PY" -c "import whisper" 2>/dev/null || "$VENV/bin/pip" install "openai-whisper>=20250625"
```

```bash
# 1. paragraph blocks with exact source times -> <video>.retime.txt
"$PY" "$TOOLS/retime_narration.py" plan --input "<video>" --prompt "<product names>"
# 2. rewrite the text under each header (correct, natural, simple English — see above)
# 3. timing check, then render
"$PY" "$TOOLS/retime_narration.py" render --input "<video>" --script "<video>.retime.txt" --voice male --dry-run
"$PY" "$TOOLS/retime_narration.py" render --input "<video>" --script "<video>.retime.txt" \
  --voice male --output "<video-stem>_retimed.mp4"
# 4. QA: no silence over 0.7 s, and frames match the voice
ffmpeg -hide_banner -i "<video-stem>_retimed.mp4" -vn -af silencedetect=noise=-40dB:d=0.7 -f null - 2>&1 | grep -c silence_duration
```

Both tools check TLS with the operating system's trust store (`truststore`), so they work
behind a TLS-inspecting company proxy — unlike the edge-tts call inside `render_html.py`
/ `render_pptx.py` (see the network caveat at the end).

## 3. ffmpeg presence-check (MP4 and re-voice only)

HTML, PPTX and YouTube research do **not** need ffmpeg. The MP4 path and
`retime_narration.py` do. Check before invoking them and give a clear remediation
instead of a cryptic subprocess failure:

```bash
if ! command -v ffmpeg >/dev/null 2>&1; then
  echo "ffmpeg not found — MP4 export needs it. Install: brew install ffmpeg (macOS) / winget install Gyan.FFmpeg (Windows) / apt install ffmpeg (Linux). HTML and PPTX do not need ffmpeg."
  # do NOT run render_video.py; offer HTML/PPTX instead
fi
```

## 4. Assets

Bundled assets live under `$VENDOR/assets/` (`logos/`, `images/`) and bundled icons under
`$TOOLS/../icons/`. Decks reference `assets/` **relative to the rendered HTML's output
location** — place `out/` so those relative paths resolve, or use absolute paths into
`$VENDOR/assets/`.

## Notes

- The `custom` theme and third-party logos in `assets/` are proprietary — fine for local
  use, but a public App-Store listing needs a branding/licensing review first.
- `--tts kokoro` (offline) is out of scope for v0.1.0; use `--tts edge`.

## 5. Rendering from a UI BRIEF (the /presentation-forge page)

The page has three tabs, and the BRIEF carries `kind`:

- `deck` (tab "Presentation", also the default for older briefs) — the flow below.
- `research` (tab "YouTube research") — `research.{subject, queries[], mustInclude[], days,
  minViews, maxVideos}` drive `youtube_research.py` (§2a); the rest of the brief is a normal
  deck brief. Copy `research/sources.md` into the output dir.
- `revoice` (tab "Re-voice a video") — `recording.{path, prompt, review}` + `voice` drive
  `retime_narration.py` (§2b); output `revoiced.mp4` + `script.retime.txt`. With
  `review: true`, PATCH `status=review` after the rewrite and wait for the user in chat.

The seed prompt spells out the steps for each kind; follow it.

When a session is seeded by the dashboard page, the first message embeds a BRIEF
JSON and names an output dir. Render into that dir and, if reachable, PATCH job
status back (`queued -> rendering -> done|failed`) at
`/api/apps/presentation-forge/job/<jobId>` with the app secret — the page also
detects outputs by scanning the out/ dir, so rendering the files is what matters.

Translate the app-level BRIEF fields into the deck model:

**`audience` -> top-level `narrator` block + narration DEPTH** (there is no
`audience` field in the deck schema):

| audience | narrator.persona | narrator.tone | depth (words/slide) | default style |
|---|---|---|---|---|
| `executive` | "a senior advisor briefing leadership on what matters and why" | "crisp, confident, plain-spoken, no jargon" | 40–60 | descriptive |
| `engineers` | "a calm senior engineer walking a peer through the design and its tradeoffs" | "precise, unhurried, generous with concrete examples" | 100–180 | technical |
| `mixed` / general | "an experienced presenter explaining the topic to a broad audience" | "clear, warm, story-led, defines terms as it goes" | 40–60 | storytelling |
| `customers` | "a product specialist showing customers what this does for them" | "friendly, benefit-led, concrete, never hype" | 40–60 | descriptive |

Free-text audience: infer persona/tone and pick technical depth if the topic
reads technical or the deck is ≥18 slides, else standard.

**`narrationStyle` -> narration MODE:** `storytelling`/`descriptive` = standard
mode (`references/narration.md`, 40–60 words); `technical` = technical mode
(`references/technical-narration.md`, 100–180 words, analogy + concrete example
per slide, spell out acronyms on first use). It composes with audience:
engineers + technical = technical mode with the engineer persona.

**Local deck voices:** `chatterbox:heart` and `chatterbox:michael` use
`references/local-narration.md`: synthesize both local tracks at expression 0.8,
then pass `--audio-manifest` and `--narration-voice` to the HTML renderer.
Do not pass these names to edge-tts. Reuse HTML audio for PPTX and video.

**Legacy online `voice` -> `narrator.voice` AND `--voice <name>`** (an Azure name).
**`slides.count` -> author exactly N slides.**

**`theme` -> `--theme <name>`, but the two renderers accept DIFFERENT theme
sets** (verified against the argparse):

- `render_html.py` / `render_video.py`: `custom | dark | light | high-contrast`.
- `render_pptx.py`: `custom | dark | light | high-contrast | default | warm | corporate`.
  Pass the SAME theme as the HTML (default `custom`): it builds a real PowerPoint
  theme with the HTML theme's colours. Do NOT map custom to corporate any more.
  PPTX motion: `--transition fade|morph|none` (default fade), `--animate auto|click|none`
  (default auto — cards/steps build up, spread over the narration with `--narrate`).

**`outputs[]` + `video.enabled` -> which CLI runs**, with the constraints below:

```bash
# html requested — custom is valid here
"$PY" "$TOOLS/render_html.py"  deck.json -o out/deck.html --theme <t> --voice <v>
# pptx requested — same theme as the HTML. Render the HTML FIRST, then reuse its
# narration audio with --audio-from (same voice, no network). Without an HTML deck,
# use --narrate --voice <v> instead.
"$PY" "$TOOLS/render_pptx.py"  deck.json -o out/deck.pptx --theme <t> --audio-from out/deck.html
# video.enabled — ffmpeg-gated. DEFAULT to --tts html: it REUSES the audio already
# embedded in out/deck.html, so it needs no network and is the fast path. Use
# --tts edge only to REGENERATE narration (needs outbound TLS to the edge-tts
# endpoint; it fails behind a TLS-inspecting proxy).
if command -v ffmpeg >/dev/null 2>&1; then
  "$PY" "$TOOLS/render_video.py" deck.json --html out/deck.html --tts html \
    --width <w> --height <h> --fps <fps> -o out/deck.mp4
else
  echo "ffmpeg missing — skipping MP4; HTML/PPTX still produced"
fi
```

Voice-off is asymmetric: omit `--narrate` for pptx, add `--no-narrate` for html.

**Python 3.14 narration (fixed):** `render_pptx.py --narrate` used to crash on
3.14 with "asyncio.run() cannot be called from a running event loop" — the
narration path called a bare `asyncio.run()` while the shared
`sync_playwright().start()` driver leaves an event loop running on the thread,
which 3.14 forbids. This is now fixed: `_run_coro()` uses `asyncio.run()` when no
loop is running and otherwise dispatches the coroutine onto a dedicated worker
thread with its own loop. `--narrate` works on 3.10–3.14; render PPTX with
`--narrate` normally.

**Legacy online network caveat:** edge-tts narration reaches `speech.platform.bing.com`. Behind a TLS-inspecting proxy the network call can
fail with an SSL certificate error — that is an environment limitation, not the
(now-fixed) asyncio bug. If edge-tts network calls fail for that reason, the base
(un-narrated) PPTX still renders fully and is valid, and the HTML/MP4 surfaces
carry the narration audio.

## 6. Explain a demo

A `kind: demo` brief is handled by the app's background demo worker, not the
legacy deck chat slot. Use scripts/demo_application.py from this app repository:
`probe --request request.json --out OUT`, then author demo-plan.json from real
controls and optional read-only source evidence; `render --request request.json
--plan demo-plan.json --out OUT --expression 0.8`. The app UI launches this
workflow automatically. Prepare the isolated runtime with
scripts/setup_demo_runtime.py. Heart and Michael are bundled synthetic reference
clips; expression must be 0.8–1.0. Never use Serena or a personal voice clone.

Capture actual application actions with Playwright. Never substitute drawn or
invented product screens. Keep narration synchronized with the visible action,
using normal voice speed and observation pauses. Do not narrate production
methods. Keep home-built apps labelled as proofs of concept. Kiro Crew and the
demonstrated source folder remain read only. If login is required, use the
dedicated demo sign-in browser; never extract personal browser credentials.

## Visual storyboarding

For deck authoring, read the vendored `references/visual-storytelling.md` before choosing layouts. Write a storyboard, use the open `scene` layout for custom compositions and editable diagrams where useful, and run `tools/deck_audit.py deck.json -o design-audit.json`. Inspect the full sequence and both requested outputs. Changing layout names is not proof of diversity. HTML explanation steps are interactive; PowerPoint shows the complete editable composition.
