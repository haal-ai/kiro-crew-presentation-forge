---
inclusion: always
---

# Structure — kiro-crew-presentation-forge

> Orientation to the real layout. Detail lives in `README.md` and `APP-DESIGN.md` §1.

## Git state (checked 2026-10-05)

- Current branch: `consolidate/installed-and-media` (not `master`).
- Last commit: `fe07b65` 2026-10-05 15:53 +0200 — `chore(gitignore): ignore pytest cache and editor .orig backups`.
- `git status --short`: **clean** (no tracked or untracked changes). Only gitignored items exist:
  `installed.json`, `smoke-test-output/`, `pptx-narrate-verify/`, the `.venv`, caches.
- These steering files are new and untracked until someone commits them.

## Top-level layout

```
kiro-crew-presentation-forge/
├─ app.json                      # manifest (v0.3.0, permissions, routes hook, setup scripts)
├─ README.md                     # install, usage, command shapes, licensing note
├─ APP-DESIGN.md, UI-DESIGN.md   # app design and dashboard UI design
├─ agents/presentation-forge.json  # the authoring agent (drives the CLI via execute_bash)
├─ skills/presentation-forge-toolkit/SKILL.md  # bootstrap, command shapes, ffmpeg check
├─ backend/routes.py             # dashboard API (jobs, state, voices, recordings, outputs)
├─ ui/index.mjs, ui/icon.svg     # dashboard page
├─ scripts/install.sh, uninstall.sh  # build / remove the vendored .venv
├─ vendor/presentation-forge/
│  ├─ render-presentation-slide/ # vendored toolkit: SKILL.md, tools/, references/, icons/, decks/, deck.schema.json
│  ├─ assets/                    # licensed logos + images
│  └─ examples/decks/            # example deck JSONs (minimal-starter, layout-gallery)
├─ data/vendor/presentation-forge/.venv/  # preserved runtime dependencies
├─ installed.json                # local install marker (gitignored)
└─ smoke-test-output/, pptx-narrate-verify/  # local test output (gitignored)
```

## Where to look

| Capability | Entry file / module |
|---|---|
| Manifest, permissions, routes hook | `app.json` |
| Dashboard API routes | `backend/routes.py` → `register_routes` (`/brief`, `/state`, `/job/{id}`, `/voices`, `/recordings`, `/output/{id}/{file}`) |
| Job seed prompt sent to chat | `backend/routes.py` → `_seed_prompt`, `_status_contract` |
| Dashboard page | `ui/index.mjs` |
| Agent behaviour | `agents/presentation-forge.json`, `skills/presentation-forge-toolkit/SKILL.md` |
| HTML render | `.../tools/render_html.py` |
| PPTX render | `.../tools/render_pptx.py` + `pptx_layouts.py`, `pptx_shapes.py`, `pptx_theme.py`, `pptx_visuals.py`, `pptx_motion.py` |
| Narrated MP4 | `.../tools/render_video.py` |
| YouTube research | `.../tools/youtube_research.py` |
| Podcast research | `.../tools/podcast_research.py` |
| Re-voice a recording | `.../tools/retime_narration.py` (`plan`, `render`) |
| Markdown page / PDF | `.../tools/render_page.py`, `.../tools/md_to_pdf.py` |
| Deck schema | `.../render-presentation-slide/deck.schema.json` |
| Install / venv | `scripts/install.sh` |

(`...` = `vendor/presentation-forge/render-presentation-slide`)
