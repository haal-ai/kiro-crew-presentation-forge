# Presentation Forge — Kiro Crew App

## Portable configuration (0.5.3)

Use [Configuration, credentials, and private assets](docs/configuration.md) before installing on another machine. The shared default is light; dark and high contrast remain available. Private themes, company marks, personal voice references, and account data stay outside Git. The application license remains Proprietary.


<!-- kirocrew-install-block -->
> **This is a Kiro Crew app.** It is not a standalone program — it installs into a Kiro Crew instance and is driven from the dashboard/chat.

> **Status: v0.1.x-level proof of concept — not production-ready.** It works for personal/local use but needs more hardening before it can be deployed and maintained.

## Install (Kiro Crew)

```bash
# 1. Clone this repo, then cd into it
git clone <this repo URL> && cd <repo>

# 2. Install the app from the cloned directory
kirocrew app install .

# 3. Enable it
kirocrew app enable presentation-forge

# 4. Trust it (third-party apps are disabled by default)
#    Dashboard: Settings > Security > trust "presentation-forge"
#    OR add "presentation-forge" to agent.apps_trusted in ~/.kiro/crew/config.json
#    (edit config.json from a normal editor, NOT inside Kiro Crew), then restart the gateway.
```

The narrated-video path also needs `ffmpeg` and a one-time vendored virtualenv (see the toolkit skill). Verify install with `kirocrew app list` (should show `presentation-forge`). After enable + trust + gateway restart the app is live.

---

Author structured presentations from **one JSON deck model** and render the same deck to:

- a **browser-first HTML** review deck (30+ layouts, Mermaid, ECharts, themes),
- **editable PowerPoint** (native titles, bullets, tables, shapes, charts — not screenshots),
- a **narrated MP4** (edge-tts neural voice + Playwright frames, muxed with ffmpeg).

It also supports these workflows:

- **Concept cards.** In the Presentation Forge authoring chat, ask for a concept card. Supply the source, the relationship to show, and the message for the audience. The bundled skill creates a standalone SVG and editable Mermaid file with local Python 3.

- **Explain a demo.** Give an application address and a demonstration brief, with an
  optional source folder. Playwright records a real journey through Kiro Crew, a
  Crew app or another accessible web application. Local Chatterbox narration uses
  Heart and Michael at expression 0.8 or higher, with observation pauses. The job
  produces MP4, captions, a script and the executed plan. Source access is read only.

- **YouTube research → analysis deck.** Give a subject; the agent finds matching videos
  (recent, popular, title words), collects their transcripts (captions only, no
  download), analyses them, and renders a deck with the themes and the source videos.
- **Podcast research → analysis deck.** Give a podcast show or episode (Spotify / Apple /
  RSS); the agent resolves it to the public RSS feed, collects the transcripts (an RSS
  `<podcast:transcript>` tag, a transcript link in the show notes, or local Whisper of the
  episode audio), analyses them, and renders a deck with the themes and the source
  episodes cited.
- **Re-voice a screen recording.** Record your screen while you talk; the agent rewrites
  your words in simple English and a neural voice reads them — male (William, default) or
  female (Ava). Each paragraph keeps the screen it belongs to: the video is sped up or
  slowed down screen by screen, still screens more than moving ones, and the voice flows
  with no gaps. A long recording can be cut into a series of short videos.

This app is a **thin wrapper** around the Presentation Forge render toolchain. The
renderers are standalone Python CLI scripts and are invoked **as subprocesses** through a
dedicated virtualenv — nothing heavy runs in the gateway process (app privilege boundary).

## Layout

```
kiro-crew-presentation-forge/
├── app.json                       # manifest
├── agents/presentation-forge.json # single authoring agent (drives the CLI via execute_bash)
├── skills/presentation-forge-toolkit/  # thin app skill: bootstrap + command shapes + ffmpeg check
├── scripts/install.sh             # builds the .venv + playwright chromium
├── scripts/uninstall.sh           # removes the .venv
├── vendor/presentation-forge/
    ├── render-presentation-slide/ # vendored skill package (SKILL.md, tools/, references/, icons/, decks/, schema)
    ├── assets/                    # logos/ + images/
    ├── examples/decks/            # example deck JSONs
└── data/vendor/presentation-forge/.venv/ # runtime environment (NOT committed)
```

The versioned render toolchain under `vendor/presentation-forge/render-presentation-slide/tools/`
holds `render_html.py`, `render_pptx.py` (+ `pptx_layouts.py`, `pptx_motion.py`,
`pptx_shapes.py`, `pptx_theme.py`, `pptx_visuals.py`), `render_video.py`, `render_page.py`,
`md_to_pdf.py`, `youtube_research.py`, `podcast_research.py` and `retime_narration.py`,
with their references in `references/` and tests alongside.
Unlike the old copy under `data/vendor/`, the versioned toolchain is replaced
by an app update. Existing installations keep their `data/` directory and
Python environments; the old renderer remains there but is no longer used.

## Install

```bash
kirocrew app install ${PRESENTATION_FORGE_SOURCE}
# then restart the gateway (see the gateway-restart skill)
```

`scripts/install.sh` (run by `setup.onInstall`, and self-healed on first agent use):

1. Builds `data/vendor/presentation-forge/.venv` and installs
   `python-pptx`, `Pillow`, `lxml`, `playwright`, `edge-tts`, `markdown`, plus the
   YouTube research / re-voice packages `yt-dlp`, `youtube-transcript-api`,
   `truststore`, `numpy` (podcast research reuses `yt-dlp` + the Python standard
   library, so it needs no extra package).
2. Runs `playwright install chromium`.
3. Creates the workspace state dir.

(The app-facing skill is linked into the flat `~/.kiro/crew/skills/` namespace by the
Kiro Crew app bridge at enable time, not by `install.sh`.)

**Requires** system `python3` ≥ 3.10. **Optional:** `ffmpeg` on PATH for MP4 export and
screen-recording re-voice (`brew install ffmpeg` / `winget install Gyan.FFmpeg` /
`apt install ffmpeg`). HTML, PPTX, YouTube research and text-transcript podcast research
work without it.
**On demand:** re-voicing (and transcribing a podcast episode with no text transcript)
needs Whisper (~2 GB with torch); the agent installs it into the app venv the first time,
after telling you.

## Usage

Open the **Presentation Forge** page. The tabs share one settings card (title, voice,
and for decks: slide count, audience, narration style, theme, outputs):

- **Presentation** — topic / documents / repos / URLs → deck.
- **YouTube research** — subject, extra searches, title words, last N days, minimum views,
  number of videos → analysis deck with cited sources.
- **Podcast research** — a Spotify / Apple / RSS show or episode URL, subject, title words,
  how many latest episodes → analysis deck with the episodes cited.
- **Re-voice a video** — pick a recent screen recording (Desktop, Movies, Downloads) or
  paste its path → the same video with a clear voice (male William by default, or
  female Ava); optionally check the rewritten text before the video is made.

### Dictation and Improve wording

Every prose brief field has a **🎤 Dictate / ⏹ Stop dictation** control and an adjacent
**Improve wording** action, usable after dictating or typing. Improve wording uses this
app's own tool-free copy editor (not the dashboard task-prompt optimizer): it keeps the
complete field including text longer than 250 words, never adds scope or facts, and keeps
every code span, path, ID, number and URL unchanged — refusing the edit rather than
altering one. Empty input is not sent; on failure the text is left untouched. Stopping
dictation or improving wording never submits, generates or publishes. Proof of concept.

Each button starts a job in its own chat slot; the Jobs list shows the result (deck
preview, video player, files).

Or select the **Presentation Forge** agent, then describe the deck (a topic, an outline, or a
URL). The agent builds a `deck.json`, renders HTML for review, and can export PPTX or a
narrated MP4. The canonical command shapes (resolved through the app `.venv`):

```bash
APP=~/.kiro/crew/apps/presentation-forge
VENDOR="$APP/vendor/presentation-forge"
PY="$APP/data/vendor/presentation-forge/.venv/bin/python"
TOOLS="$VENDOR/render-presentation-slide/tools"

"$PY" "$TOOLS/render_html.py"  deck.json -o out/deck.html --theme custom
"$PY" "$TOOLS/render_pptx.py"  deck.json -o out/deck.pptx --theme custom --audio-from out/deck.html
"$PY" "$TOOLS/render_video.py" deck.json --html out/deck.html --tts edge -o out/deck.mp4

# YouTube research -> transcripts + sources.md (the agent then writes the analysis deck)
"$PY" "$TOOLS/youtube_research.py" --subject "Kiro AI IDE" --days 30 --max-videos 12 --out research/kiro

# Podcast research -> transcripts + sources.md (one episode, or a whole show on a subject)
"$PY" "$TOOLS/podcast_research.py" --url https://open.spotify.com/episode/XXXX --subject "Kiro" --out research/kiro-pod
"$PY" "$TOOLS/podcast_research.py" --show https://open.spotify.com/show/YYYY --subject "Kiro" --latest 40 --max-episodes 8 --out research/kiro-pod

# Re-voice a screen recording (Whisper is installed on first use)
"$PY" "$TOOLS/retime_narration.py" plan   --input demo.mov
"$PY" "$TOOLS/retime_narration.py" render --input demo.mov --script demo.retime.txt --voice male
```

Example decks to start from live under `vendor/presentation-forge/examples/decks/`
(e.g. `minimal-starter.json`, `layout-gallery.json`).

## Licensing note

The source is proprietary (Custom). The bundled `custom` theme and third-party logos in
`assets/` are licensed assets — fine for local/personal use, but a **public App-Store
listing needs a branding/licensing review first** (`license: "Proprietary"` reflects this).
Do not publish to the public registry without that review.

## Explain a demo (proof of concept)

The **Explain a demo** tab records an actual application journey with Playwright and
adds local Chatterbox narration. Heart explains; Michael asks questions. Expression
defaults to **0.8** and can be raised to 1.0. Speech stays natural, with observation
pauses between steps. Output includes an MP4, captions, a readable script and the
executed demo plan.

Enter the application URL (Kiro Crew, a Crew app, another accessible web app, or a
local exported HTML file), dictate what to demonstrate, and optionally provide
the application's source folder. Source files provide read-only evidence; the
recording must still show real working behavior. The source code of Kiro Crew is
never modified. Demo jobs use an app background worker and show progress in the
page; they do not open a normal chat session.

Choose **Prepare local voice and browser** once. This optional runtime currently
requires an Apple Silicon Mac, FFmpeg, and available disk space for Chatterbox
weights. It reuses the Hugging Face model cache and installed Chrome when present.
It lives separately under app data; the existing deck runtime is unchanged.

For an authenticated application, choose **Sign in to the demo application**.
A dedicated app-owned browser opens. Sign in normally, then close that browser
window before starting the demo. Its browser profile is reused locally. The
feature does not extract cookies from personal Chrome or bypass login.

The source owns all code under scripts/, assets/demo-voices/ and vendor/.
These files update through ordinary app install.
The standalone scripts/demo_application.py supports probe, validate and render;
its optional requirements are scripts/requirements-demo.txt. Other repositories
are not required on the destination machine.

## Create a podcast (proof of concept)

The **Create a podcast** tab turns sources into an audio podcast with one to four
people. Give a topic (speak it or type it) and, if you want, documents, web pages
or project folders. Choose the format:

- **Interview**: the first person is the host and asks the guests questions.
- **Discussion**: the first person moderates lightly and people exchange views.
- With **one person**, the podcast is a short talk.

Give each person a voice, a name and an optional specialty (for example *security
architect at a bank*). Heart and Michael are the defaults, at expression **0.8**.
Four more synthetic voices add variety: Emma, Bella, George and Eric. Approved
private voice references can be configured outside Git; see [configuration](docs/configuration.md).

**Your own voice.** Open *Add your own voice*, read the text shown for 20 to 40
seconds (or upload a recording), and confirm that it is your voice or that you have
the speaker's permission. The app cleans the recording lightly and keeps it on your
computer under `~/.kiro/crew/workspace/presentation-forge/voices/`. Personal voices
use expression 0.6 and cfg 0.65, the settings that sounded most natural in tests.

**How it works.** A background author (`presentation-forge-podcast`) reads the
sources and writes `podcast-script.json`: short turns in simple international
English, numbers written as words, facts only from the sources. A checker validates
it and asks for one correction if needed. Then `scripts/make_podcast.py render`
speaks the script sentence by sentence and turns each sentence back into text with
Whisper. A sentence with missing words, a stall or a repeat is spoken again, up to
six times. Outputs: `podcast.mp3`, `transcript.txt` (with times), `captions.vtt`,
`podcast-script.json` and `qa-report.json`. Retrying a job reuses the sentences that
were already made.

It uses the same local runtime as Explain a demo (Apple Silicon Mac and FFmpeg).
The first podcast downloads the Whisper speech checker (about 0.5 GB, once).
Limits: English only; one podcast at a time; the script cannot yet be edited in the
page before the audio is made.

## Portable installation

The authoring worker resolves its prompt and references from the current user home. Demo voices are bundled under assets/demo-voices; the optional demo runtime is provisioned on the user machine and currently needs an Apple Silicon Mac.

### Visual storytelling

Presentation Forge includes composition planning and an open
`scene` format shared by HTML and editable PowerPoint. It supports subject-specific
arrangements, architecture boundaries and connected objects instead of requiring
more variations of the same card grid. HTML provides explicit explanation steps
and a restrained transition for objects deliberately shared across adjacent slides.
Reduced motion is respected. PowerPoint retains the complete editable diagram.

The reproducible Agent Commanders example is in `examples/agent-commanders/`.
Run its `render.py` with the existing Presentation Forge Python environment; use
`--output` to select the export directory. Its `verify_html.py` checks offline
navigation, text fit, explanation controls, notes and reduced motion. The source
keeps the original deck model as `before.json` for comparison.

This remains a proof of concept. No audience study has measured comprehension
or impact.
