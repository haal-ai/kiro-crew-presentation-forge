---
inclusion: always
---

# Product — kiro-crew-presentation-forge

> Orientation summary. Authoritative detail lives in `README.md`, `APP-DESIGN.md` and `UI-DESIGN.md`.

## What it is

A Kiro Crew app (`presentation-forge`). It is not a standalone program: it installs into a
Kiro Crew instance and is used from the dashboard page or the chat agent.

You write one JSON "deck model". The app renders the same deck in three ways:

- a browser HTML deck for review (30+ layouts, Mermaid, ECharts, themes),
- an editable PowerPoint file (native titles, bullets, tables, shapes, charts),
- a narrated MP4 video (edge-tts neural voice, Playwright frames, ffmpeg).

The app is a thin wrapper. The render tools run as subprocesses in their own virtualenv.
Nothing heavy runs inside the gateway process.

## Who uses it

- People who make slide decks and videos from a topic, documents, repos or URLs.
- People who want a quick research summary of YouTube videos or podcasts on a subject.
- People who record their screen and want a clearer voice and simpler English.

Personas beyond this are not described in the sources (unknown).

## Major capability areas

- **Deck authoring and render**: deck.json → HTML, PPTX, MP4.
- **YouTube research**: subject + filters (days, views, title words) → transcripts → analysis deck with cited videos.
- **Podcast research**: Spotify / Apple / RSS show or episode → transcripts (RSS tag, show notes, or local Whisper) → analysis deck with cited episodes.
- **Re-voice a screen recording**: words rewritten in simple English, read by a male (William) or female (Ava) voice, video re-timed screen by screen; a long recording can be cut into a series.
- **Dashboard page**: tabs for each job type, a shared settings card, and a Jobs list with previews.

## Status

- `app.json` version: **0.5.3**. `defaultEnabled: false`.
- README states: "v0.1.x-level proof of concept — not production-ready". It needs more work
  before it can be deployed and maintained.
- License: Proprietary. Private licensed branding and personal voice references remain outside
  the shared source. Do not publish to a public registry without a licensing review.
