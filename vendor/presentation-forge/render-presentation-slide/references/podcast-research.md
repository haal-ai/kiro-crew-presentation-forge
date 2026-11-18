# Podcast research → analysis deck

Use this when the user gives a **podcast** (a Spotify show/episode link, an Apple link, or an
RSS feed) and wants the result shown as a presentation. It is the podcast twin of
`youtube-research.md` and writes the SAME output shape, so the analyse + deck + narration
steps are identical.

Spotify audio is DRM and cannot be downloaded. The tool resolves a Spotify show/episode URL to
the show's **public RSS feed** (Apple iTunes search API, no key), then works from the feed.

## 1. Collect transcripts

```bash
PY="$VENDOR/.venv/bin/python"
TOOLS="$VENDOR/render-presentation-slide/tools"

# One episode the user named (Spotify / Apple / RSS episode URL)
"$PY" "$TOOLS/podcast_research.py" \
  --url https://open.spotify.com/episode/XXXX \
  --subject "<subject>" --out research/<topic-slug>

# Research a whole show on a subject (holistic survey across episodes)
"$PY" "$TOOLS/podcast_research.py" \
  --show https://open.spotify.com/show/YYYY \
  --subject "<subject>" --must-include <word> --latest 40 --max-episodes 8 \
  --out research/<topic-slug>

# Give the RSS feed directly (skips the Spotify→RSS resolve)
"$PY" "$TOOLS/podcast_research.py" --feed https://.../feed.xml --latest 3 --out research/latest
```

| Flag | Use it for |
|---|---|
| `--url` | A single episode (Spotify / Apple / RSS). Deep-dive mode. |
| `--show` | A show URL to research across its episodes. Holistic mode. |
| `--feed` | The RSS feed URL directly, if you already have it. |
| `--subject` | What the research is about (used in `sources.md` and the deck). |
| `--must-include` | Episode title/notes must contain one of these words (repeatable). |
| `--latest N` | Only the N most recent episodes before filtering. |
| `--max-episodes` | How many transcripts to keep (default 6). |
| `--whisper-model` | tiny/base/small/medium (default base) — only used for episodes with no text transcript. |
| `--no-whisper` | Never transcribe audio; text transcripts only (fast). |

Outputs in `--out` (same names as the YouTube tool):

- `sources.md` — table of episodes with a transcript (episode, show, date, length, source, link)
- `transcripts/<id>.txt` — header + transcript in ~30-second paragraphs `[M:SS] text`
- `episodes.jsonl` — every episode checked, with why it was skipped

### Transcript source order (cheapest first)
1. an RSS `<podcast:transcript>` tag (free, instant, often VTT/SRT with timestamps);
2. a transcript URL in the show notes (e.g. a Substack/web transcript);
3. download the MP3 and run local Whisper (no API) — needs ffmpeg; skipped with `--no-whisper`.

The packages it needs (`requests`, `truststore`, and for Whisper `openai-whisper`) are already
in the app venv. Exit code 2 means no transcript was found: widen `--latest`, drop
`--must-include`, or allow Whisper.

## 2. Analyse — holistic vs deep-dive

- **Many episodes (holistic):** group what is said across episodes into 4–7 themes, note which
  episodes say each, keep critical voices visible. Same as the YouTube survey.
- **1–4 episodes (deep-dive):** one or a few sources is not a survey. Use `web_search` to enrich
  the specialist or unclear terms (names, jargon, cited papers, products) and add outside context
  before building the deck, so the deck explains, not just repeats.

Read `sources.md` first, then every transcript. Quote short exact phrases with their timestamp.

## 3. Build the deck

Author `deck.json` (layouts in `references/layouts.md`), add `narration` per
`references/narration.md`, then render:

```bash
"$PY" "$TOOLS/render_html.py" research/<topic-slug>/deck.json \
  -o research/<topic-slug>/deck.html --theme custom
```

## Network
TLS uses the OS trust store (`truststore`), so it works behind a company proxy. `--insecure`
turns TLS checks off and is a last resort.
