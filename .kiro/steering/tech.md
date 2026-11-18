---
inclusion: always
---

# Technology — kiro-crew-presentation-forge

> Orientation summary. Verify against `app.json`, `scripts/install.sh` and the source.
> Versions below are **declared minimums** (`>=`), not proof of an installed or tested version.

## Stack

- **App:** `presentation-forge` v0.5.2 (display name "Presentation Forge"), Kiro Crew app manifest `app.json`.
- **Backend:** Python, aiohttp-style handlers in `backend/routes.py`, registered through
  `backend.hooks.routes = backend.routes:register_routes`. Routes are relative to `/api/apps/presentation-forge`.
- **UI:** JavaScript module `ui/index.mjs`, page route `/presentation-forge`.
- **Render toolchain:** standalone Python CLI scripts under
  `vendor/presentation-forge/render-presentation-slide/tools/`, run as subprocesses.
- **Runtime:** system `python3` ≥ 3.10 is required. Platforms declared: macOS, Linux, Windows.

## Key dependencies (declared in `scripts/install.sh`, no lockfile)

There is no `requirements.txt` or `pyproject.toml` at the repo root. `install.sh` builds
`data/vendor/presentation-forge/.venv` and pip-installs:

- `python-pptx>=1.0.0`, `Pillow>=10.0.0`, `lxml>=5.1.0`, `playwright>=1.44.0`, `edge-tts>=6.1.0`, `markdown>=3.5`
- `yt-dlp>=2026.8.19`, `youtube-transcript-api>=1.2.4`, `truststore>=0.10.4`, `numpy>=1.26`
- then `playwright install chromium`.

On demand (not in `install.sh`): Whisper (about 2 GB with torch) for re-voice and for
podcast episodes with no text transcript. The agent installs it on first use.

## External services and tools

- edge-tts neural voices (network).
- Playwright + Chromium (HTML screenshots, PPTX visuals, video frames).
- ffmpeg — optional command (`dependencies.optionalCommands`), needed for MP4 export and re-voice.
- YouTube captions (via `youtube-transcript-api` / `yt-dlp`).
- Podcast RSS feeds resolved from Spotify / Apple / RSS URLs.
- AWS: not used, as far as the sources show (inferred).

## Permissions (`app.json`)

- `api`: `/api/apps/presentation-forge*`, `/api/chat*`.
- `mcpTools`: `execute_bash`, `read`, `write`, `glob`, `grep`, `web_search`, `web_fetch`.
- `storage: true`, `network: true`.
- One agent: `agents/presentation-forge.json`. One skill: `skills/presentation-forge-toolkit`.

## Persistence and data dirs

- Installed app: `~/.kiro/crew/apps/presentation-forge/`; versioned renderer at `vendor/presentation-forge/`, venv at `data/vendor/presentation-forge/.venv` (gitignored).
- UI/job state: `~/.kiro/crew/workspace/presentation-forge/state.json` (created by `install.sh`).
- Job outputs are served by `GET /output/{id}/{file}`; exact output dir is set in `backend/routes.py` (`_job_out_dir`).

## Tests

- Tests sit next to the tools: `test_cdn_guards.py`, `test_pptx_native.py`,
  `test_retime_narration.py`, `test_youtube_research.py` (pytest, inferred from `.pytest_cache`).
- No test runner for the app wrapper itself. Not run as part of writing this file.
