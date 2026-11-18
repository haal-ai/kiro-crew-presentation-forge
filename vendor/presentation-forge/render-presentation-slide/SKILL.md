---
name: render-presentation-slide
description: >-
  Render Markdown documents into HTML slides, PDF, or PowerPoint presentations.
  Supports bulk rendering, page-by-page rendering, and PPTX generation. Use when
  the user wants to create a presentation or convert Markdown to slides. Also
  researches a subject on YouTube (transcripts -> analysis deck) and re-voices
  screen recordings with a clear neural voice re-timed sentence by sentence.
dependencies:
  - productivity-lib
---

# Presentations Render

Convert structured JSON content into presentation formats (HTML slides, PDF, PPTX).

This SKILL.md is the **entry point** — keep it lean. Detailed reference material lives in `references/` and is loaded only when needed.

## Reference index — load on demand

| When you need to… | Load this file |
|---|---|
| Know exact JSON fields for a layout | `references/layouts.md` |
| Pick an icon name for `icon_file` | `references/icons.md` |
| Configure themes, custom CSS, interactive effects, exporting | `references/themes.md` |
| Write voice narration for a deck | `references/narration.md` |
| Write narration for a **highly technical** deck (systems, infrastructure, deep-dives) | `references/technical-narration.md` |
| Write Mermaid diagrams (avoid syntax errors, safe patterns) | `references/mermaid-syntax.md` |
| Build a **long deck** (18+ slides) without crashing the agent | `references/long-deck-workflow.md` |
| Audit deck quality / apply design rules | `references/design-principles.md` |
| Research a subject on YouTube and turn the analysis into a deck | `references/youtube-research.md` |
| Replace the voice in a screen recording (re-voice + re-time the video) | `references/retime-narration.md` |
| Validate a JSON deck file programmatically | `deck.schema.json` (JSON Schema Draft-07) |

Do **not** load all reference files preemptively. Load only the one(s) needed for the current step.

---

## Long-deck trigger (18+ slides)

**If the planned deck has 18 or more slides, you MUST load `references/long-deck-workflow.md` before starting.** Writing a 30-45 slide deck as a single `write` tool call will crash the agent. The long-deck workflow describes the incremental build process (write header + first section, then append subsequent sections via Python scripts) that has been proven on a 149-slide, 4-deck project.

## Technical-deck narration trigger

**If the deck explains internal mechanisms, systems architecture, or infrastructure, load `references/technical-narration.md` instead of (or in addition to) `references/narration.md`.** Technical narration uses 100-180 words per slide (vs the standard 40-60), includes analogies and concrete examples, and uses deliberate pauses (`...`) for pacing. The standard narration guidance produces narration that is too shallow for technical topics.

## Mermaid diagram trigger

**Before writing any Mermaid diagram, load `references/mermaid-syntax.md`.** The renderer uses Mermaid 11, which has specific syntax requirements that differ from older Mermaid versions. Common errors (`<br/>` in labels, `classDef`/`class` statements, unicode characters, literal newlines) produce blank or broken diagrams that are easy to miss. The reference file documents every known error and the safe pattern to use instead.

---

## Pre-flight Interview

**Before generating any new presentation, run this interview once.**
Ask all questions in a **single grouped message** — never one by one.
If the user is updating an existing deck, skip the interview.

### Questions to ask

| Field | Question | Default / notes |
|---|---|---|
| `company` | Company or team name? | — |
| `author` | Your name or ID (will appear as `@author`)? | — |
| `email` | Your email (shown as a clickable mailto link)? | — |
| `maturity` | Stage — **Ideation / PoC / PoV / Production**? | Ideation |
| `date` | Presentation date (YYYY-MM-DD)? | today |
| `valid_until` | Valid-until date, or leave blank for no expiry? | — |
| `confidentiality` | Classification — **Public / Internal / Confidential / Secret**? | — |
| `site` | Website URL? *(auto-detected from git remote — confirm or override)* | auto |
| `visual_style` | How graphical should this deck be? **Highly graphical** (Mermaid + library images/logos + charts) / **Standard** (diagrams and assets where they clearly help) / **Text-focused** (minimal visuals)? | Highly graphical |
| `include_data_charts` | Does this topic involve data or metrics that should be shown as charts (bar, line, pie)? | Yes if data is present |
| `include_mermaid` | Should we use Mermaid diagrams to explain processes, architectures, or relationships? | **Yes by default** — use `diagram` for each major concept unless the user opts out |

Output a JSON header block for the user to confirm before proceeding, then wait for confirmation.

---

## Asset usage rules — READ BEFORE BUILDING A DECK

There are **three distinct asset pools**, and mixing them up is the #1 cause of broken slides.

| Pool | Location | Used via field | Allowed in layouts |
|---|---|---|---|
| **Built-in icon catalog** | bundled `icons/` (see `references/icons.md`) | `"icon_file": "<name>"` | `key_points`, `icon_grid`, `icon_flow`, `explain_split` |
| **Brand / product logos** | `.assets/logos/` | `"icon_file": "<logo-name>"` — same mechanism as catalog | same as above |
| **Photos / illustrations** | `.assets/images/` | `"image": "<path>"` or `"avatar": "<path>"` (path relative to the rendered HTML file) | `image_text`, `person_grid`, `diagram` side visual |

**Hard rules:**

- `icon_file` only accepts a name from the **icon catalog** or `.assets/logos/`. It does **not** accept a path and does **not** accept images from `.assets/images/`.
- Images from `.assets/images/` are only used via `image` or `avatar`, only in layouts that explicitly support them.
- `cycle`, `flow`, `step_by_step`, `checklist`, `stats`, `quote`, `agenda`, `table`, `timeline`, `bullets`, `two_column`, `comparison`, `column_flow` do **not** accept per-item images or per-item icon SVGs.
- Before writing `"icon_file": "<name>"`, verify the name exists in `references/icons.md` or in `.assets/logos/`. Otherwise use an emoji `"icon"` or change the layout.

### Encourage asset use — default behaviour

When building any deck, scan `.assets/images/` and `.assets/logos/` first and **proactively use them** rather than ship a text-only deck:

- Relevant illustrations in `.assets/images/` → at least one `image_text` slide per major topic (prefer more when the library fits).
- Brand logos in `.assets/logos/` matching named entities → use `icon_grid` or `icon_flow` instead of plain text lists.
- Team or contributors mentioned → `person_grid`, with `avatar` paths from `.assets/images/` when photos exist.
- System / pipeline / workflow content → prefer `icon_flow` or `icon_grid` over `bullets`.
- Repeating/loop process → `cycle`. Linear 2–6 step process → `flow`.

**Library + diagram nudge (do this by default):**

1. List files in `.assets/images/` and `.assets/logos/` before writing slides; pick matches early, not as an afterthought.
2. Prefer a dedicated `diagram` (Mermaid) slide for each major concept — do not only bury a small `mermaid` block inside `two_column` when the diagram is the point.
3. For every major section (`section` break), aim for at least one of: `diagram`, `image_text` (library image), or `icon_grid` / `icon_flow` (logos/icons).
4. If a slide is mostly prose or bullets, ask once: “Can this be a Mermaid `diagram`?” and “Is there a library image or logo that carries this?” — if yes, switch layout.

Mention to the user which assets and diagrams you are using.

---

## Visual storyboarding first

Before choosing any layout, load `references/visual-storytelling.md`. Write a brief storyboard with each slide's message, visual relationship, composition and contrast with its neighbours. The catalogue below is a toolkit, not a fixed template. Use the open `scene` layout for subject-specific compositions and editable architecture diagrams; HTML supports optional presenter-controlled explanation beats. Run `tools/deck_audit.py` and inspect the rendered sequence. Existing layouts remain valid. Do not randomize layouts or add decoration to improve a count.

## Layout decision flow

For every slide, walk this tree before picking a layout. **Goal: visual first, text-only last.** Full table of layouts is in `references/layouts.md`.

1. Opening / closing / chapter break → `title` or `section`
2. Team or list of people → `person_grid` (with avatars from `.assets/images/` if present)
3. Relevant illustration in `.assets/images/` → `image_text`
4. **Any concept explainable as a flowchart, sequence, or relationship → `diagram` (Mermaid)** — prefer a visual explanation when it makes the relationship clearer
5. **Any data, metrics, or quantitative comparison → `chart` (ECharts)** — show it, don't describe it
6. Repeating process / lifecycle → `cycle`
7. Linear 2–6 step process → `flow`
8. Linear 7+ step sequence → `step_by_step`
9. Workflow / pipeline across components → `icon_flow`
10. System map / ecosystem with named entities → `icon_grid`
11. 2–6 concepts each with title + short explanation → `key_points`
12. Parallel comparison (A vs B, pros vs cons) → `two_column` or `comparison`
13. Reference data across rows + columns → `table`
14. Single impactful quote → `quote`. Key numbers → `stats`
15. Code → `code_snippet`
16. Status tracker → `checklist`. Kanban-style → `column_flow`
17. Only if none of the above apply → `bullets` (5–7 lines max, plus a `callout`)

> **Bias the deck graphical.** Before falling back to `bullets`, always ask (in parallel): (1) Mermaid `diagram`? (2) chart for numbers? (3) library image via `image_text`? (4) logos/icons via `icon_grid` / `icon_flow`? Prefer a full `diagram` slide over a tiny Mermaid inset. Prefer real `.assets/images/` / `.assets/logos/` over inventing decoration. Use `chart` for any numeric data.

> **Tooltips are mandatory for diagrams and charts.** When using `diagram`, always provide a `tooltips` object mapping node labels to explanatory text. When using `chart`, always include `"tooltip": {"trigger": "axis"}` or `"trigger": "item"` in `echarts_option`. Hover interactions make presentations self-documenting.

> **Use scale deliberately.** Make the main visual readable and use intentional whitespace. Do not add content just to fill the stage. Never leave large empty margins. If a layout renders content in a small centered area, switch to a wider alternative or add complementary elements (`side_visual`, `callout`, `image`). A slide with 4+ items should span the full width; a diagram or chart should fill 80–100% of the slide area. For the full space-utilization checklist, load `references/design-principles.md`.

> For fuller composition, space usage, and tone checks, load `references/design-principles.md`.

### Comparison rule of thumb

- Use `comparison` only when the slide should feel like a real trade-off or balanced opposition.
- If one side is clearly the preferred destination, use `two_column` for a neutral side-by-side or `explain_split` / `key_points` for the actual takeaway.
- Do not use `comparison` just because you have two labels; the visual styling implies tension and can misframe a teaching slide.

---

## Tools and commands

All scripts live in `.agents/skills/render-presentation-slide/tools/`.

| Script | Purpose | Key flags |
|---|---|---|
| `render_html.py` | Render JSON deck to HTML | `--theme` (default `light`; also `dark`, `high-contrast`, and optional private `custom`), `--theme-css <file.css>`, `--open`, `--no-narrate` |
| `render_pptx.py` | Generate PPTX from JSON deck | `--theme` (same names as HTML, builds a real PowerPoint theme), `--audio-from <deck.html>` (reuse the HTML's narration audio: same voice, no network), `--narrate`, `--voice male\|female\|<edge-tts name>`, `--transition fade\|morph\|none`, `--animate auto\|click\|none`, `--theme-from <other.pptx>` |
| `render_page.py` | Render a single Markdown page to HTML | `--input`, `--output` |
| `render_bulk.py` | Bulk render multiple Markdown files | `--input-dir`, `--output-dir` |
| `md_to_pdf.py` | Convert Markdown to PDF | `--input`, `--output` |
| `render_video.py` | Narrated deck to MP4 | `--html <deck.html> --tts html` (reuse embedded audio), `--tts edge\|kokoro`, `--width`, `--height` |
| `youtube_research.py` | Subject → YouTube videos → transcripts for an analysis deck | `--subject`, `--query`, `--days`, `--must-include`, `--max-videos`, `--out` |
| `retime_narration.py` | Re-voice a screen recording, re-timed sentence by sentence | `plan --input`, `render --script --voice male\|female --dry-run` |

The last two have their own optional requirements (`requirements-research.txt`,
`requirements-retime.txt`); load their reference file before using them.

### Single deck — HTML

```bash
python .agents/skills/render-presentation-slide/tools/render_html.py \
  path/to/deck.json -o path/to/deck.html --theme custom --open
```

### Single deck — PPTX

```bash
python .agents/skills/render-presentation-slide/tools/render_pptx.py \
  path/to/deck.json -o path/to/deck.pptx
```

For theme details, custom CSS, interactive effects, and how to share decks portably, load `references/themes.md`.

---

## JSON structure (top level)

```json
{
  "title": "Deck Title",
  "subtitle": "Optional subtitle",
  "company": "Org name",
  "author": "Author",
  "date": "YYYY-MM-DD",
  "narrator": { "...": "see references/narration.md" },
  "slides": [
    { "layout": "...", "...": "see references/layouts.md" }
  ]
}
```

## Local Heart/Michael deck narration

For Chatterbox voice choices, read `references/local-narration.md`. Generate
local audio at expression 0.8 and guidance 0.3; package it with `--audio-manifest`.
Preserve natural speed and pitch. Both voices remain selectable in HTML.
Do not substitute an online or browser voice when local narration was requested.
