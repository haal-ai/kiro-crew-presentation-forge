# Presentation Forge — Kiro Crew App Design

**Historical packaging blueprint, not current installation instructions.** The
versioned renderer, bundled assets and examples now live under
`vendor/presentation-forge/`, outside the preserved app `data/` directory. The
dedicated virtual environment remains under `data/vendor/presentation-forge/.venv`;
old renderer files in preserved `data/` are ignored. See `README.md` and
`skills/presentation-forge-toolkit/SKILL.md` for current paths and commands. The
blueprint below records the original layout and is not a migration procedure.

**Blueprint for packaging `presentation-forge-toolkit` as an installable Kiro Crew app.**
This is the ANALYSIS + BLUEPRINT deliverable. The next session builds the package by
following this document verbatim. Nothing here has been built yet.

- **Source repo (packaged as-is, never modified):** `${PRESENTATION_FORGE_TOOLKIT_SOURCE}`
- **New app repo (this dir):** `${PRESENTATION_FORGE_SOURCE}`
- **Template app studied:** `${REFERENCE_APP_SOURCE}/`
- **App-dev reference:** `~/.kiro/crew/skills/kirocrew-app-dev/SKILL.md`

---

## 0. Key architectural decision (read first)

Presentation Forge is **NOT** structured like pptx-maker. pptx-maker ships an MCP
server (`@sdpm/*` tools) that its agents call. Presentation Forge has **no MCP
server** — its capability is a set of **standalone CLI Python scripts** under
`.agents/skills/render-presentation-slide/tools/` (`render_html.py`,
`render_pptx.py`, `render_page.py`, `md_to_pdf.py`, `render_video.py`). The source
README/AGENTS.md drive them exactly that way: `python <tool>.py <deck.json> -o out`.

Therefore the app is a **thin wrapper**:

1. **Content bundle** — copy the whole skill package (`SKILL.md`, `deck.schema.json`,
   `references/`, `icons/`, tools, example decks, `.assets/`) verbatim into
   `data/vendor/presentation-forge/`, preserving the *same relative layout* the source
   uses, so the render scripts resolve their sibling paths (icons/, references/, theme
   XML) with **no path rewrites** (the source README explicitly relies on this).
2. **Orchestration** — one agent (`presentation-forge`) that loads the skill as a
   `resources[]` file, and drives the render scripts via `execute_bash` using a
   dedicated `.venv` built under `data/vendor/`.
3. **No engine in-process.** The render scripts are invoked as **subprocesses** through
   the app's `.venv` python — never imported into the gateway process. This honours the
   app-privilege-boundary rule (third-party app Python runs unsandboxed with full
   gateway privilege; heavy engines stay out-of-process).

The agent binds the standard toolset (`execute_bash`, `read`, `write`, `glob`, `grep`,
`web_search`, `web_fetch`) — **not** an `@app/*` MCP server, because there is none.

---

## 1. Final app repo layout (tree)

```
kiro-crew-presentation-forge/                 # this repo (git-init'd next item)
├── app.json                                  # manifest (§2)
├── README.md                                 # human docs
├── APP-DESIGN.md                             # this file
├── .gitignore                                # ignores data/, installed.json, .venv, build artifacts
├── agents/
│   └── presentation-forge.json               # single agent spec (§3)
├── scripts/
│   ├── install.sh                            # optional accelerator: builds .venv + playwright + symlink (§4)
│   └── uninstall.sh                          # cleanup: removes skill symlink + .venv
├── skills/
│   └── presentation-forge/
│       └── SKILL.md                          # thin app-facing skill; points the agent at the vendored tools/refs
└── data/                                     # NOT committed (.gitignore) — populated at install/first-use
    └── vendor/
        └── presentation-forge/               # verbatim copy of the source skill package, SAME relative layout
            ├── render-presentation-slide/    # == source .agents/skills/render-presentation-slide/
            │   ├── SKILL.md
            │   ├── deck.schema.json
            │   ├── layout-guide.html
            │   ├── layout-guide.json
            │   ├── references/               # layouts, narration, technical-narration, mermaid-syntax,
            │   │                             #   long-deck-workflow, design-principles, themes, icons
            │   ├── icons/                    # built-in icon catalog SVGs
            │   ├── decks/                    # skill-bundled sample decks
            │   └── tools/
            │       ├── render_html.py
            │       ├── render_pptx.py
            │       ├── render_page.py
            │       ├── md_to_pdf.py
            │       ├── render_video.py
            │       ├── pptx_visuals.py
            │       └── custom_theme.xml
            ├── assets/                        # == source .assets/  (logos/ + images/)  [see risk note §6]
            │   ├── logos/
            │   └── images/
            ├── examples/
            │   └── decks/                     # the 12 example deck JSONs
            └── .venv/                         # created by install.sh / first-use bootstrap (NOT committed)
```

Notes on layout choices:

- The source keeps the skill under `.agents/skills/render-presentation-slide/`. We keep
  **that exact directory name** inside `data/vendor/presentation-forge/` so the scripts'
  `SCRIPT_DIR / "render_html.py"` sibling-resolution (seen in `render_video.py`) and the
  skill's relative `references/`, `icons/`, `deck.schema.json` all keep working untouched.
- `.assets/` in the source is referenced by decks via paths **relative to the rendered
  HTML file** (per the skill's asset rules). The example decks were authored against the
  source repo's `.assets/` sitting two levels above `tools/`. We preserve `assets/`
  alongside `render-presentation-slide/` and document that authored decks should
  reference assets relative to their own output location (the next session verifies one
  example render end-to-end).
- Everything under `data/` is install-generated content, so it is `.gitignore`d in the
  app repo. The **source of truth that ships in git** is: `app.json`, `agents/`,
  `skills/`, `scripts/`, `README.md`. The vendored payload is copied in by `install.sh`
  (or the first-use self-heal) from the source repo. → If instead the payload should be
  committed into the repo (so App-Store clone is self-contained), see the open decision
  in §6; the recommended default is **commit the vendored payload** so a git-cloned
  install works without access to the private Custom source repo.

**Recommended (resolving the above):** COMMIT the vendored payload under
`data/vendor/presentation-forge/` EXCEPT the `.venv/` (always regenerated). This makes
the app self-contained for App-Store distribution. `.gitignore` then ignores only
`data/vendor/presentation-forge/.venv/`, `installed.json`, and build artifacts — not the
whole `data/`. Adjust `.gitignore` accordingly (see §2 note).

---

## 2. `app.json` manifest (exact content)

Modeled field-by-field on pptx-maker's `app.json`, adapted for a CLI-script wrapper
(no MCP server, so `permissions.mcpTools` lists the *native* tools the agent uses, and
there is no backend). `setup.onInstall` + a self-heal cron cover install.

```json
{
  "name": "presentation-forge",
  "version": "0.1.0",
  "displayName": "Presentation Forge",
  "description": "Author structured presentations from one JSON deck model, render them to a browser-first HTML review deck and to editable PowerPoint, add neural voice narration with edge-tts, and export a narrated HTML deck to MP4. A thin wrapper around the Presentation Forge render toolchain \u2014 the CLI renderers run as subprocesses in a dedicated virtualenv, nothing heavy runs in-process.",
  "author": "contributors",
  "tags": [
    "presentation",
    "slides",
    "html",
    "pptx",
    "narration",
    "video",
    "productivity"
  ],
  "highlights": [
    "One JSON deck model \u2014 render the same deck to HTML, editable PPTX, or a narrated MP4",
    "Browser-first authoring loop: 30+ layouts, Mermaid diagrams, ECharts, themes (custom / dark / light / high-contrast)",
    "Neural narration via edge-tts embedded straight into the HTML and PPTX surfaces",
    "Narrated HTML \u2192 MP4 export through the bundled render_video.py (ffmpeg + Playwright)",
    "Editable PowerPoint output \u2014 native titles, bullets, tables, shapes and charts, not whole-slide screenshots",
    "Thin wrapper: the render CLI runs out-of-process in its own virtualenv, honouring the app privilege boundary"
  ],
  "defaultEnabled": false,
  "iconUrl": "/app-assets/presentation-forge/icon.svg",
  "useCases": [
    "Turn a brief or outline into a narrated HTML deck you can iterate on in the browser, then export it as editable PPTX or as an MP4 video."
  ],
  "configuration": [
    "On first use the app builds a dedicated Python virtualenv under data/vendor and installs the render dependencies plus a Chromium for Playwright. Install ffmpeg (brew / winget / apt) to enable HTML\u2192MP4 export; HTML and PPTX work without it."
  ],
  "permissions": {
    "api": [
      "/api/apps/presentation-forge",
      "/api/apps/presentation-forge/*"
    ],
    "mcpTools": [
      "execute_bash",
      "read",
      "write",
      "glob",
      "grep",
      "web_search",
      "web_fetch"
    ],
    "storage": true,
    "network": true
  },
  "ui": {
    "pages": [
      {
        "route": "/presentation-forge",
        "label": "Presentation Forge",
        "iconUrl": "icon.svg"
      }
    ]
  },
  "agents": [
    "agents/presentation-forge.json"
  ],
  "skills": [
    "skills/presentation-forge"
  ],
  "setup": {
    "onInstall": "scripts/install.sh",
    "onUninstall": "scripts/uninstall.sh"
  },
  "dependencies": {
    "optionalCommands": [
      "ffmpeg"
    ]
  },
  "platform": {
    "os": [
      "macos",
      "linux",
      "windows"
    ]
  },
  "license": "Proprietary"
}
```

Field rationale (vs pptx-maker):

| Field | Decision | Why |
|---|---|---|
| `name` | `presentation-forge` | required, lowercase-slug, matches dir + all self-heal paths |
| `permissions` | **object** with `api`/`mcpTools`/`storage`/`network` | app-dev skill: a *list* silently parses to empty perms granting nothing |
| `permissions.mcpTools` | native tools, NOT `@sdpm/*` | there is no MCP server; the agent drives CLI scripts via `execute_bash` |
| `agents` | string paths, single agent | pptx-maker uses 4; we need only one authoring agent |
| `skills` | `["skills/presentation-forge"]` **string path** | object form `[{name,path}]` breaks the parser |
| `setup.onInstall` | `scripts/install.sh` | accelerator only — the self-heal cron/first-use must also work if it never fires |
| `ui.pages[].iconUrl` | `icon.svg` file path | string `icon` only works for builtins |
| `license` | `Proprietary` | source is proprietary Custom; pptx-maker's MIT-0 does not apply |
| no `backend` | omitted | no Python backend routes; UI (if any) is read-only status |
| `dependencies.optionalCommands` | `["ffmpeg"]` | MP4 path only; like pptx-maker's `soffice`/`pdftoppm` |

**UI scope:** a full React UI page is optional for v0.1.0. If shipped, it is a simple
read-only status/launcher page (`ui/index.mjs` + `ui/icon.svg`, `ui.entry: "index.mjs"`)
following the app-dev design system (theme tokens, background actions via
`POST /api/chat?ws=1`). For the first cut, the `ui.pages` entry can point at a minimal
launcher; the core value is the agent + skill + tools. If no UI ships in v0.1.0, drop the
`ui` block entirely (the app still installs and the agent is selectable).

**`.gitignore` (given the "commit the payload" decision in §1):**

```
installed.json
.app_secret
app-crons.json
/build
/release-info
data/vendor/presentation-forge/.venv/
data/vendor/presentation-forge/**/__pycache__/
data/vendor/presentation-forge/**/tools/output/
```

---

## 3. Agent spec `agents/presentation-forge.json` (exact content)

Only **valid agent-spec keys** (deny_unknown_fields — any unknown key rejects the whole
spec and silently falls back to the default agent). Valid keys used here: `name`,
`description`, `prompt`, `tools`, `toolsSettings`, `resources`, `welcomeMessage`,
`model`. **No** `permissions` key at the agent level (that lives in `app.json`), **no**
`mcpServers` (there is no MCP server to launch).

Paths are absolute under the installed app dir (`~/.kiro/crew/apps/presentation-forge/`),
matching how pptx-maker hardcodes absolute `file://` resource + vendor paths.

```json
{
  "name": "presentation-forge",
  "description": "Presentation authoring agent. Builds a JSON deck from the Presentation Forge deck model, renders it to HTML and PPTX, adds edge-tts neural narration, and can export a narrated HTML deck to MP4. Drives the bundled render CLI scripts as subprocesses through the app's virtualenv.",
  "prompt": "file://${PRESENTATION_FORGE_INSTALLED}/data/vendor/presentation-forge/render-presentation-slide/SKILL.md",
  "resources": [
    "file://${PRESENTATION_FORGE_INSTALLED}/skills/presentation-forge/SKILL.md",
    "file://${PRESENTATION_FORGE_INSTALLED}/data/vendor/presentation-forge/render-presentation-slide/deck.schema.json",
    "file://${PRESENTATION_FORGE_INSTALLED}/data/vendor/presentation-forge/render-presentation-slide/references/layouts.md",
    "file://${PRESENTATION_FORGE_INSTALLED}/data/vendor/presentation-forge/render-presentation-slide/references/narration.md",
    "file://${PRESENTATION_FORGE_INSTALLED}/data/vendor/presentation-forge/render-presentation-slide/references/technical-narration.md",
    "file://${PRESENTATION_FORGE_INSTALLED}/data/vendor/presentation-forge/render-presentation-slide/references/mermaid-syntax.md",
    "file://${PRESENTATION_FORGE_INSTALLED}/data/vendor/presentation-forge/render-presentation-slide/references/long-deck-workflow.md",
    "file://${PRESENTATION_FORGE_INSTALLED}/data/vendor/presentation-forge/render-presentation-slide/references/design-principles.md",
    "file://${PRESENTATION_FORGE_INSTALLED}/data/vendor/presentation-forge/render-presentation-slide/references/themes.md",
    "file://${PRESENTATION_FORGE_INSTALLED}/data/vendor/presentation-forge/render-presentation-slide/references/icons.md"
  ],
  "tools": [
    "execute_bash",
    "read",
    "write",
    "glob",
    "grep",
    "web_search",
    "web_fetch"
  ],
  "toolsSettings": {
    "execute_bash": {
      "allowedCommands": []
    }
  },
  "welcomeMessage": "Tell me the deck you want \u2014 a topic, an outline, or a URL \u2014 and I'll build a JSON deck, render it to HTML you can review, then export PPTX or a narrated MP4.",
  "model": "auto"
}
```

**How the agent reaches the render scripts** — the SKILL.md prompt instructs it to run
the vendored tools through the app `.venv`, using absolute paths. The canonical command
shapes it uses (documented in the app-facing `skills/presentation-forge/SKILL.md`):

```bash
# Resolve once (the SKILL.md defines these):
VENDOR=~/.kiro/crew/apps/presentation-forge/data/vendor/presentation-forge
PY=$VENDOR/.venv/bin/python                 # Windows: $VENDOR/.venv/Scripts/python.exe
TOOLS=$VENDOR/render-presentation-slide/tools

# HTML (primary authoring surface)
"$PY" "$TOOLS/render_html.py"  deck.json -o out/deck.html --theme custom
# PPTX (editable PowerPoint)
"$PY" "$TOOLS/render_pptx.py"  deck.json -o out/deck.pptx --narrate --voice en-GB-RyanNeural
# Narrated HTML -> MP4  (requires ffmpeg on PATH)
"$PY" "$TOOLS/render_video.py" deck.json --html out/deck.html --tts edge -o out/deck.mp4
```

`toolsSettings.execute_bash.allowedCommands: []` is a placeholder — the next session
should decide whether to leave `execute_bash` under normal interactive approval
(recommended for a user-facing authoring agent) or scope an allowlist. Do **not** add a
blanket `autoApprove` (bypasses the governance floor).

**Validation gate:** after writing this spec, run
`python3 -c "import json,sys; json.load(open(sys.argv[1]))" agents/presentation-forge.json`
and confirm the agent loads (does not fall back to default) — deny_unknown_fields means
one stray key silently disables the whole agent.

---

## 4. Dependency & install strategy

### Python dependencies (from source `requirements.txt` / `pyproject.toml`)

`python-pptx>=1.0.0`, `Pillow>=10.0.0`, `lxml>=5.1.0`, `playwright>=1.44.0`,
`edge-tts>=6.1.0`, `markdown>=3.5`. Video path additionally uses `edge-tts` (already
listed) as its TTS engine; the `kokoro` offline path is **optional** and out of scope for
v0.1.0 (documented, not installed) — `render_video.py --tts edge` avoids it entirely.

### Strategy: dedicated `.venv` under `data/vendor/` (NOT system Python)

A self-contained virtualenv keeps the app's deps off the user's global environment and
matches the source repo's own `.venv` convention. The install is done by `install.sh`
(accelerator) AND is idempotently self-healed on first agent use if the venv is missing.

**`scripts/install.sh` (exact commands):**

```bash
#!/usr/bin/env bash
set -euo pipefail
APP="$HOME/.kiro/crew/apps/presentation-forge"
VENDOR="$APP/data/vendor/presentation-forge"
VENV="$VENDOR/.venv"

# 1. Symlink the app-facing skill into the flat skills namespace (scanner only reads flat)
mkdir -p "$HOME/.kiro/crew/skills"
ln -sfn "$APP/skills/presentation-forge" "$HOME/.kiro/crew/skills/presentation-forge"

# 2. Build the dedicated virtualenv
python3 -m venv "$VENV"
"$VENV/bin/pip" install --upgrade pip
"$VENV/bin/pip" install \
  "python-pptx>=1.0.0" "Pillow>=10.0.0" "lxml>=5.1.0" \
  "playwright>=1.44.0" "edge-tts>=6.1.0" "markdown>=3.5"

# 3. Install the Chromium that Playwright drives (HTML screenshot + PPTX visuals + video frames)
"$VENV/bin/playwright" install chromium

# 4. State dir for the UI/status
mkdir -p "$HOME/.kiro/crew/workspace/presentation-forge"
[ -f "$HOME/.kiro/crew/workspace/presentation-forge/state.json" ] || \
  echo '{}' > "$HOME/.kiro/crew/workspace/presentation-forge/state.json"

# 5. ffmpeg is NOT installed here (system-level, may need sudo/brew) — checked at video time (§5)
echo "presentation-forge install complete. For MP4 export, install ffmpeg (brew install ffmpeg)."
```

**Self-heal (first-use fallback, since onInstall is unreliable across versions):** the
app-facing `SKILL.md` opens with an idempotent bootstrap the agent runs silently before
its first render:

```bash
VENDOR=~/.kiro/crew/apps/presentation-forge/data/vendor/presentation-forge
[ -x "$VENDOR/.venv/bin/python" ] || bash ~/.kiro/crew/apps/presentation-forge/scripts/install.sh
[ -e ~/.kiro/crew/skills/presentation-forge ] || \
  ln -sfn ~/.kiro/crew/apps/presentation-forge/skills/presentation-forge ~/.kiro/crew/skills/presentation-forge
```

Every command is guarded so it is a no-op once satisfied. (Optionally the manifest can
add a `crons[]` self-heal job like the app-dev pattern; for an interactive authoring app
the first-use bootstrap in SKILL.md is sufficient and cheaper.)

### Windows note

Venv python is `.venv/Scripts/python.exe` (not `bin/python`); `playwright.exe` under
`Scripts/`. The SKILL.md resolves `$PY` per-OS. `ffmpeg` via `winget install Gyan.FFmpeg`.

---

## 5. HTML → MP4 video path (wiring + requirements)

`render_video.py` pipeline (from its own header): read deck JSON → render (or reuse) the
HTML → screenshot each slide via Playwright Chromium → synthesize per-slide audio (edge-tts
in our config; kokoro optional) → mux each PNG+audio into a clip with **ffmpeg** →
concatenate to one MP4.

**Requirements the app must guarantee:**

1. **Playwright Chromium** — installed by `install.sh` step 3 (`playwright install chromium`).
2. **edge-tts** — in the `.venv` (dependency list); invoked via `--tts edge`.
3. **ffmpeg on PATH** — NOT installed by the app (system binary). The SKILL.md **must
   presence-check before attempting MP4** and give a clear remediation instead of a
   cryptic subprocess failure:

```bash
if ! command -v ffmpeg >/dev/null 2>&1; then
  echo "ffmpeg not found — MP4 export needs it. Install: brew install ffmpeg (macOS) / winget install Gyan.FFmpeg (Windows) / apt install ffmpeg (Linux). HTML and PPTX do not need ffmpeg."
  # do NOT run render_video.py; offer HTML/PPTX instead
fi
```

**Recommended invocation** (reuse the already-rendered narrated HTML so audio isn't
regenerated, and pin edge as the engine to avoid the kokoro model download):

```bash
"$PY" "$TOOLS/render_video.py" deck.json --html out/deck.html --tts edge \
  --width 1920 --height 1080 --fps 30 -o out/deck.mp4
```

The video helper is **adjacent tooling**, not the platform's core boundary (source
README is explicit). v0.1.0 wires it as an available-on-demand export behind the ffmpeg
check; the broader video toolchain (`video-assistant`) is out of scope.

---

## 6. Risk / decision list

| # | Item | Assessment / decision |
|---|---|---|
| 1 | **Proprietary Custom branding in `.assets/`** (logos: aws, claude, cisco, oracle, microsoft, google…; Custom theme XML `custom_theme.xml`; `--theme custom`) | **Keep as-is** for the local/personal install (the goal is packaging + local install, not public redistribution). **FLAG before any App-Store / public publish:** third-party logos and the `custom` brand theme are licensed assets — a public listing needs a licensing/branding review or a stripped asset set + neutral default theme. `license: "Proprietary"` in the manifest reflects this. Do not publish to the public registry without that review. |
| 2 | **Payload size** | `.assets/images/` holds ~20 SVGs many 200KB–850KB (bureaucraty.svg ~850KB) plus a few PNGs; `docs/presentation/` in source has a 2MB HTML and a 5.6MB MP4 (**exclude** those — not needed by the app). Committing the vendored payload (§1 recommendation) adds a few MB of assets + example decks — acceptable for a git repo but note it. `.venv/` (hundreds of MB) and Chromium are **always regenerated, never committed** (.gitignore). |
| 3 | **Committed-payload vs copy-from-source (OPEN DECISION, recommended resolved)** | Recommended: **commit** `data/vendor/presentation-forge/` (minus `.venv/`) so a git-clone install is self-contained and does not need the private Custom source repo. Alternative: keep `data/` gitignored and have `install.sh` copy from the source path — simpler diff but breaks any install that lacks the source checkout. Next session: go with commit-the-payload unless the branding review (item 1) forbids it. |
| 4 | **No MCP server / no backend** | Deliberate — the value is CLI scripts driven by an agent, unlike pptx-maker. Means no `@app/*` tools and no `backend` block. The UI (if any) is read-only status. |
| 5 | **`deny_unknown_fields` on the agent spec** | One stray key silently disables the agent (falls back to default). Validate the spec loads after writing it (§3 gate). Only the listed keys are used. |
| 6 | **`execute_bash` privilege** | The agent runs render subprocesses via `execute_bash` under normal interactive approval. Do NOT add blanket `autoApprove`/broad allowlist — keep the governance floor. Scope an allowlist only if a smoother UX is needed later. |
| 7 | **Python version** | Source `.venv` is py3.14; `requires-python>=3.10`. `install.sh` uses the system `python3` (must be ≥3.10). Next session verifies the host `python3 --version` before relying on it. |
| 8 | **ffmpeg absence** | Handled gracefully (§5 check) — MP4 degrades to a clear message; HTML/PPTX unaffected. |
| 9 | **Cross-platform paths** | venv python path and playwright binary differ on Windows; SKILL.md resolves `$PY`/`$TOOLS` per-OS. Manifest `platform.os` lists all three but MP4/asset workflows are validated on macOS first. |
| 10 | **Asset path resolution in example decks** | Example decks reference `.assets/` relative to the rendered HTML's location. After vendoring, the next session must render one example (e.g. `layout-gallery.json`) end-to-end and fix any relative-path drift before declaring the bundle correct. |

---

## 7. Build checklist for the next session (do in order)

1. Decide branding review outcome (§6.1) → commit-payload vs copy-from-source (§6.3).
2. Copy source skill package → `data/vendor/presentation-forge/render-presentation-slide/`
   (verbatim, same layout); copy `.assets/` → `data/vendor/presentation-forge/assets/`;
   copy `examples/decks/` → `data/vendor/presentation-forge/examples/decks/`.
   **Exclude** source `docs/presentation/*.mp4` and the 2MB overview HTML, `.venv/`, `__pycache__`.
3. Write `app.json` (§2), `agents/presentation-forge.json` (§3),
   `skills/presentation-forge/SKILL.md` (thin: bootstrap + command shapes + ffmpeg check),
   `scripts/install.sh` + `uninstall.sh` (§4), `README.md`, `.gitignore`.
4. `git init` the app repo; commit per the payload decision.
5. Install locally: `kirocrew app install ${PRESENTATION_FORGE_SOURCE}`,
   then restart the gateway via the gateway-restart skill's scheduled-restart flow.
6. Verify: agent selectable and loads (not default); skill appears in the flat namespace;
   `.venv` built; render one example deck to HTML **and** PPTX; if ffmpeg present, one MP4.
7. Only after local validation passes, revisit App-Store publish (needs §6.1 review).
