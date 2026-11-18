# Presentation Forge — UI Intake Layer Design

Status: DESIGN (build is the next work item — do not implement here)
Scope: a "New Presentation" dashboard page that collects a structured brief and hands it
to the `presentation-forge` agent, which drives the vendored render CLIs. This document
is precise enough to build verbatim.

Related: `APP-DESIGN.md` (the app blueprint), `skills/presentation-forge-toolkit/SKILL.md`
 (render command mechanics), `vendor/presentation-forge/render-presentation-slide/`
(the render toolchain + `references/narration.md` + `references/technical-narration.md`).

---

## 1. How a KiroCrew app builds a UI page + backend route

Verified against the KiroCrew source (`src/kiro_crew/apps/`) and the installed builtins
(`ops-mission-control`, `meetings`, `spec-builder`, `auto-improvement`, `issue-radar`).

### 1.1 Manifest wiring (`app.json`)

```jsonc
"ui": {
  "pages": [
    { "route": "/presentation-forge", "label": "Presentation Forge", "icon": "Presentation" }
  ]
},
"backend": {
  "routes": "backend.routes:register_routes"     // "<module>:<callable>"
},
"permissions": {
  "api": [
    "/api/apps/presentation-forge",
    "/api/apps/presentation-forge/*",
    "/api/chat", "/api/chat/*"                    // to create + seed the agent slot
  ],
  "mcpTools": ["execute_bash","read","write","glob","grep","web_search","web_fetch"],
  "storage": true, "network": true
}
```

- `ui.pages[]` — each entry mounts a dashboard page at `route`, shown in the left nav with
  `label` + `icon` (a lucide icon name, e.g. `Presentation`/`Projector`). The page front-end
  is an ESM bundle the dashboard's in-process app host mounts (same host `ui.entry` uses).
- `backend.routes` — `"<module>:<callable>"`. At gateway startup the framework imports the
  module (relative to the app root) and calls `register_routes(app)` **synchronously**,
  passing the aiohttp `web.Application`. The callable mounts every `/api/apps/presentation-forge/*`
  route. This is the ONLY credentialed path to the backend — a raw `curl` to the same route
  is refused 403 (no caller identity), so the front-end calls these routes and the agent
  reaches them via `execute_bash` + the app secret exactly as `ops-mission-control` does.

### 1.2 Backend module contract (`backend/routes.py`)

```python
from aiohttp import web

def register_routes(app: web.Application) -> None:
    app.router.add_post("/api/apps/presentation-forge/brief",   _create_brief)   # front-end -> create job + seed agent
    app.router.add_get ("/api/apps/presentation-forge/state",   _get_state)      # page poll: jobs + status
    app.router.add_get ("/api/apps/presentation-forge/job/{id}",_get_job)        # one job's status + output paths
    app.router.add_get ("/api/apps/presentation-forge/voices",  _list_voices)    # static voice catalogue for the dropdown
    app.router.add_get ("/api/apps/presentation-forge/output/{id}/{file}", _serve_output)  # preview HTML/PPTX/MP4
```

- Sync `register_routes`, returns `None`, single `app` argument (the builtin contract —
  `issue_radar/backend/routes.py:register_routes` and `spec_builder` confirm the shape).
- State (jobs, brief, status, output paths) persists under
  `~/.kiro/crew/workspace/presentation-forge/state.json` (already created by `install.sh`
  step 4). One record per job.

### 1.3 How "Generate" drives the agent (the ops-mission-control pattern)

The page does NOT render slides itself. It creates a chat slot bound to the
`presentation-forge` agent and seeds it with the brief, mirroring how `ops-mission-control`'s
`dispatch` cron creates a slot per incident:

1. Front-end POSTs the brief JSON to `/api/apps/presentation-forge/brief`.
2. `_create_brief` writes a job record to `state.json` (status `queued`), then creates a
   chat slot with a **deterministic slot key** `presentation-forge-<job_id>` bound to the
   `presentation-forge` agent (via `/api/chat`), and seeds it with the seed prompt (§5).
   The deterministic key matters: the page's job panel polls that exact key to stream the
   agent's progress (same rule ops-mission-control documents for `ops-mission-control-<incident_id>`).
3. The agent ingests sources, authors `deck.json`, runs the render CLIs, and writes outputs
   under the job's output dir; it PATCHes job status (`rendering` → `done`/`failed`) and the
   output file list back via `/api/apps/presentation-forge/job/{id}`.
4. The page polls `/state` (or `/job/{id}`) and, on `done`, shows the preview (§6).

No new agent is needed — the single `presentation-forge` agent already has
`execute_bash/read/glob/web_fetch`. The page is an intake + status + preview surface.

---

## 2. The BRIEF JSON contract

The object the page produces and the agent consumes. Written to the job record and passed
verbatim in the seed prompt.

```jsonc
{
  "schemaVersion": 1,
  "jobId": "pf_20260913_1003_ab12",          // server-assigned
  "title": "Q3 Platform Review",              // deck title (free text; may be empty -> agent derives)
  "sources": {
    "documents": ["/abs/path/brief.md", "/abs/path/notes.pdf"],  // attached/selected files
    "repos":     ["/path/to/project-a", "/path/to/project-b"], // one or many local repo paths
    "urls":      ["https://example.com/post"],                   // one or many web pages
    "topic":     "free-text topic or outline the agent expands"  // optional
  },
  "slides": { "count": 12, "mode": "exact" },  // mode: "exact" = N, or "range" with min/max
  "audience": "engineers",                      // preset key (see §3) OR free text
  "voice":    "en-GB-RyanNeural",               // Azure voice name (see §3.4); "" -> renderer default
  "narrationStyle": "technical",                // storytelling | descriptive | technical (§3.3)
  "theme":    "custom",                         // custom | dark | light | high-contrast
  "outputs":  ["html", "pptx"],                  // any of: html, pptx  (+ "video" adds MP4)
  "video":    { "enabled": false, "width": 1920, "height": 1080, "fps": 30 }
}
```

Notes:
- `sources.*` are all optional but at least one of documents/repos/urls/topic must be
  non-empty; the front-end enforces "at least one source".
- `outputs` drives which render CLIs run. `"video"` is represented by `video.enabled=true`
  (kept separate because it carries width/height/fps and the ffmpeg gate).
- Everything is data the agent reads; nothing here is executed by the backend.

---

## 3. Field → engine mapping (every control)

The engine = the three render CLIs under
`vendor/presentation-forge/render-presentation-slide/tools/`. Flags below are the
ACTUAL argparse flags in the source (confirmed by reading `render_html.py`, `render_pptx.py`,
`render_video.py`).

### 3.1 Source inputs — agent-side, no engine flag
The agent ingests sources with its own tools before authoring `deck.json`:
- `documents[]` → `read`
- `repos[]` → `glob` + `read` (walk the tree, read key files)
- `urls[]` → `web_fetch`
- `topic` → prompt context
No render flag; sources shape the authored `deck.json` content only.

### 3.2 Slide count → agent authoring
No engine flag. The agent authors exactly `slides.count` slide objects (or within
`min..max` for `mode:"range"`). The renderers render whatever slides the deck contains.

### 3.3 Audience + Narration style → `narrator` block + narration DEPTH
There is **no `audience` field in the deck schema** — it is an app-level input the agent
translates into the deck's top-level `narrator` object (`persona` + `tone` + `pacing`) and
into narration WORD DEPTH, per `references/narration.md` (standard 40–60 words/slide) vs
`references/technical-narration.md` (technical 100–180 words/slide).

`narrationStyle` selects the narration MODE; `audience` selects persona/tone + depth. They
compose: e.g. audience=engineers + style=technical → technical mode, engineer persona,
100–180 words. The mapping the agent applies:

| audience preset | narrator.persona | narrator.tone | depth (words/slide) | default narrationStyle |
|---|---|---|---|---|
| `executive` | "a senior advisor briefing leadership on what matters and why" | "crisp, confident, plain-spoken, no jargon" | 40–60 (standard) | descriptive |
| `engineers` | "a calm senior engineer walking a peer through the design and its tradeoffs" | "precise, unhurried, generous with concrete examples" | 100–180 (technical) | technical |
| `mixed` / `general` | "an experienced presenter explaining the topic to a broad audience" | "clear, warm, story-led, defines terms as it goes" | 40–60 (standard) | storytelling |
| `customers` | "a product specialist showing customers what this does for them" | "friendly, benefit-led, concrete, never hype" | 40–60 (standard) | descriptive |

`narrationStyle` → mode + persona wording overlay:
- `storytelling` → standard mode; persona leans narrative ("tells the story around the content").
- `descriptive` → standard mode; persona leans explanatory/plain read of what's on screen.
- `technical` → technical mode (100–180 words, analogy + concrete example per slide, spell
  out acronyms on first use), per `technical-narration.md`.

When `audience` is free text (not a preset), the agent infers persona/tone and picks depth:
technical mode if the topic/audience reads technical or the deck is ≥18 slides, else standard.

### 3.4 Voice → `narrator.voice` + `--voice`
Dropdown of Azure Neural voices from `references/narration.md`. Written to
`narrator.voice` in the deck AND passed as `--voice <name>` to the renderers.

| value | character | best for |
|---|---|---|
| `en-GB-RyanNeural` | British male, calm, measured | technical deep-dives, engineering |
| `en-GB-SoniaNeural` | British female, warm, clear | teaching, foundations |
| `en-US-AriaNeural` | American female, conversational | product demos, lighter topics |
| `en-US-GuyNeural` | American male, professional | corporate, executive summaries |

`/api/apps/presentation-forge/voices` returns this list so the dropdown has one source of
truth. Empty voice → renderer default (the design should always send an explicit voice).

### 3.5 Theme → `--theme`
`custom | dark | light | high-contrast`, passed as `--theme <name>` to `render_html.py`
and `render_pptx.py`. (`render_html.py` default is `custom`; `render_pptx.py`'s argparse
default is `dark` but accepts the same set — always pass `--theme` explicitly.)

### 3.6 Output formats → which CLI runs
| outputs / video | command (run in-place via the venv `$PY`, see toolkit SKILL) |
|---|---|
| `html` | `render_html.py deck.json -o out/deck.html --theme <t> --voice <v>` (omit narration with `--no-narrate` only if the user disabled voice) |
| `pptx` | `render_pptx.py deck.json -o out/deck.pptx --theme <t> --narrate --voice <v>` (drop `--narrate` if voice disabled) |
| `video.enabled` | `render_video.py deck.json --html out/deck.html --tts edge --voice <v> --width <w> --height <h> --fps <fps> -o out/deck.mp4` |

Rendering both HTML and PPTX runs both commands. Video reuses the already-rendered HTML
(`--html out/deck.html`) so audio is not regenerated.

---

## 4. Feasibility check + controls to CUT or constrain

Confirmed against the real argparse in the three tools. Flags that exist:
`render_html.py`: `--theme --theme-css --pdf --pptx --icons --no-narrate --voice --browser-tts --open`.
`render_pptx.py`: `--theme --narrate --voice --theme-from --theme-index`.
`render_video.py`: `--tts {kokoro,edge,html} --voice --speed --pause --width --height --fps --settle-ms --keep-tmp --tmp-dir --html`.

Every UI control maps to a real flag or to agent authoring. **No control needs to be cut.**
Constraints to bake into the builder:

1. **Video voice + tts are coupled — MUST send `--tts edge` with an Azure `--voice`.**
   `render_video.py`'s defaults are `--tts kokoro --voice am_adam` (a kokoro voice). If the
   UI passes an Azure voice (e.g. `en-GB-RyanNeural`) without `--tts edge`, it goes to the
   kokoro path and the Azure name is invalid. The builder MUST always emit `--tts edge`
   for the video path (kokoro is explicitly out of scope for v0.1.0 per the toolkit SKILL).
2. **Video needs ffmpeg — presence-check before running.** `render_video.py` requires
   `ffmpeg` on PATH. The page must gate the "+ video" option: run `command -v ffmpeg`; if
   absent, disable the video toggle with the remediation text from the toolkit SKILL
   (`brew/winget/apt install ffmpeg`) — HTML and PPTX do not need it. Never surface a raw
   subprocess failure.
3. **PPTX narration is opt-in (`--narrate`), HTML narration is on-by-default (`--no-narrate`
   to suppress).** The "voice off" case is TWO different flags: omit `--narrate` for pptx,
   add `--no-narrate` for html. The builder must branch per format, not assume symmetry.
4. **`render_pptx.py --theme` default differs (`dark`).** Harmless because we always pass
   `--theme` explicitly, but the builder must never rely on the default.
5. **`--tts kokoro` (offline) is out of scope for v0.1.0** — do not expose a kokoro option
   in the voice dropdown; the dropdown is Azure/edge voices only.

Nothing else in the intake set is unsupported.

---

## 5. Seed prompt (what `_create_brief` sends into the agent slot)

The backend seeds the `presentation-forge-<jobId>` slot with a prompt that embeds the brief
verbatim and names the job's output dir. Skeleton:

```
You are rendering a presentation from this intake brief (JSON follows). Work under the
output dir <OUTPUT_DIR> and update job status via
PATCH /api/apps/presentation-forge/job/<jobId> as you go (queued->rendering->done|failed),
posting the produced file paths in the "outputs" array.

1. Ingest sources: read documents[], glob+read repos[], web_fetch urls[], use topic as context.
2. Author deck.json with exactly slides.count slides. Set the top-level narrator block from
   the audience/narrationStyle mapping (persona, tone, pacing, voice) and write narration at
   the mapped word depth (standard 40-60 / technical 100-180). Follow
   references/narration.md or references/technical-narration.md accordingly.
3. Render per outputs[] and video (see the command shapes in
   skills/presentation-forge-toolkit/SKILL.md). For video, run the ffmpeg presence-check
   first and always use --tts edge with the chosen Azure --voice.
4. On success, PATCH status=done with the output file paths; on any failure, status=failed
   with the error. Keep chat output short — the page streams this slot.

BRIEF:
<brief JSON>
```

---

## 6. Where outputs land + how the page previews them

- **Output dir per job:** `~/.kiro/crew/workspace/presentation-forge/jobs/<jobId>/out/`
  (under the app's writable workspace state dir, never inside the vendored tree — the toolkit
  SKILL forbids moving/writing inside `vendor/...`). Assets referenced relative to the
  HTML resolve because the agent places `out/` with the deck, or uses absolute paths into
  `vendor/presentation-forge/assets/`.
- **Files:** `out/deck.html`, `out/deck.pptx`, `out/deck.mp4` (whichever were requested),
  plus any narration audio the renderers emit alongside.
- **Preview:** the page serves outputs through
  `GET /api/apps/presentation-forge/output/{jobId}/{file}` (a scoped static handler bound to
  that job's `out/` dir — never an arbitrary path):
  - HTML → embed in an `<iframe>` (the browser-first review deck, ▶ LISTEN + CC work inline).
  - MP4 → `<video controls>`.
  - PPTX → download link (binary; no inline preview).
- **Job list:** `/state` returns all job records (id, title, status, outputs, createdAt) so
  the page shows history and lets the user reopen a previous deck's preview.

---

## 7. Build checklist (next work item)

1. `backend/routes.py` with `register_routes(app)` and the 5 routes in §1.2 + the scoped
   output static handler in §6; job state in `state.json`.
2. `app.json`: add `backend.routes`, `/api/chat` to `permissions.api`, keep the existing
   `ui.pages` entry (set a real `icon`).
3. Front-end page (ESM) for `/presentation-forge`: the intake form (sources, slide count,
   audience, voice dropdown from `/voices`, narration style, theme, outputs + video toggle
   gated on ffmpeg), a Generate button that POSTs the brief, and a job panel that polls the
   `presentation-forge-<jobId>` slot + `/job/{id}` and renders the preview.
4. Seed-prompt wiring in `_create_brief` (§5) + slot creation with the deterministic key.
5. End-to-end test: one brief → HTML+PPTX (+MP4 when ffmpeg present) under the job out dir,
   previewable in the page.
