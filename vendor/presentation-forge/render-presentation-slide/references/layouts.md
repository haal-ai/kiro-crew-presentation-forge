# Layout Reference

Full layout catalog and per-layout JSON field reference.
Load this file when you need to know exactly which fields a layout accepts.

---

## Authored compositions

`scene` provides an open spatial layout shared by HTML and editable PowerPoint. Use it when a catalogue layout would force a concept into repeated cards. Read [visual storyboarding](visual-storytelling.md) for the complete contract and explanation controls.

## Full layout table

| Layout | Use when… | Key visual |
|---|---|---|
| `title` | Opening or closing slide — one big statement | Giant title + subtitle + optional badge |
| `section` | Chapter break between topics | Full-bleed gradient with white title |
| `agenda` | Roadmap / table of contents | Numbered, colour-striped rows |
| `bullets` | Talking points, summaries, lists | Animated list; optional callout + side diagram |
| `two_column` | Parallel ideas — concept vs example, before vs after | Two equal cards side by side |
| `comparison` | Binary trade-off, pros vs cons | Left (✓) vs Right (✗) columns |
| `table` | Reference grid — comparing N things on M dimensions | Full table with header row |
| `timeline` | Phases, roadmaps, history | Colour-coded phase cards with optional time labels |
| `quote` | Single powerful statement from a person | Giant quote mark, centred text, attribution |
| `key_points` | 2–6 concepts each needing a title + short explanation | Icon cards in a grid; hover tooltip optional |
| `icon_grid` | Concept map / system diagram with named nodes | SVG icons or emoji in a grid, optional arrows between them |
| `icon_flow` | Multi-step pipeline / AI workflow across rows | SVG icons + arrows, snake-flow across two rows |
| `explain_split` | Each item has a short label AND a longer explanation | Left label card → Right detail card per row |
| `stats` | Impact numbers — 3–4 key metrics | Giant animated counter numbers |
| `step_by_step` | Sequential process with numbered steps | Vertical numbered list with connector line |
| `code_snippet` | Show actual code | Monospace block with lang label + optional line annotations |
| `checklist` | Status tracker — done / warn / fail / todo | Icon-prefixed rows, optional `reveal:true` |
| `image_text` | Photo, illustration, or Mermaid diagram alongside text | Visual panel one side, bullets/text the other |
| `progression` | Wide maturity path, leveled roadmap, full-slide progression | Full-width stage cards plus a dedicated takeaway block |
| `journey` | Difficulty ladder, maturity path, leveled roadmap | Horizontal staircase of progressive cards |
| `canvas` | Freeform workflow, spatial map, slide-level composition | Absolutely positioned cards with curved connectors |
| `person_grid` | Team or contributor credits | Avatar (initials fallback) + name + role cards |
| `diagram` | Mermaid flowchart / sequence / graph | Auto-zoom on click; optional side text; optional node tooltips |
| `cycle` | Circular process — 3–8 stages forming a loop | SmartArt-style colour-gradient circles in a ring; arrows with optional labels |
| `flow` | Linear step-by-step process — 2–6 stages in sequence | Rounded boxes with right-arrows; gradient fill; optional bullets per box; optional body text below |
| `column_flow` | Kanban / breakdown view — 2–6 parallel columns each with a header and stacked items | Coloured header box per column + lighter tinted item boxes with down arrows |
| `chart` | Data visual that benefits from a real chart, not a table | Apache ECharts canvas in HTML; PPTX placeholder note today |

> **When to pick `cycle`**: the user says "lifecycle", "loop", "continuous improvement", "DevOps cycle", "PDCA", "recurring process", or describes stages where the last step feeds back into the first. Use `step_by_step` when the process is linear (no loop back).

> **When to pick `flow`**: the user describes a **linear** process — pipeline, workflow, funnel, onboarding steps, data flow — where stages go left to right and do **not** loop back. 2–6 steps max. Use `step_by_step` for longer sequential lists (7+). Use `cycle` when the last stage feeds back into the first.

> **When to pick `column_flow`**: the user says "kanban", "breakdown by category", "swimlane", "phases with tasks", or has 2–6 named groups each containing multiple items that stack vertically within their column. Each column is independent — items do not flow horizontally across columns.

---

## Layout field reference

### `title`
```json
{
  "layout": "title",
  "title": "Main heading",
  "subtitle": "Supporting line",
  "badge": "Optional pill label",
  "badge_color": "#0f1a2e",
  "badge_text_color": "#60a5fa",
  "brand": "Footer brand string"
}
```

### `section`
```json
{
  "layout": "section",
  "title": "Chapter Name",
  "subtitle": "list · of · what's · inside"
}
```
> Renders a full-bleed gradient using the theme's two accent colours. Use when a chapter break helps the audience.

### `agenda`
```json
{
  "layout": "agenda",
  "title": "Agenda",
  "two_col": true,
  "items": [
    {"label": "Topic name", "sublabel": "optional subtitle or time estimate"}
  ]
}
```
> `two_col: true` splits items into two columns — good for 6+ items.

### `bullets`
```json
{
  "layout": "bullets",
  "title": "Slide title",
  "bullets": [
    "Plain string bullet",
    {"text": "Bullet with tooltip", "tooltip": "Hover detail text"}
  ],
  "callout": "💡 Key takeaway box below the list",
  "side_visual": "graph LR\n  A-->B"
}
```
> `side_visual` adds an inline Mermaid diagram in a right column alongside the list.
> `reveal: true` (see Interactive Effects) makes bullets appear one at a time.

### `two_column`
```json
{
  "layout": "two_column",
  "title": "Slide title",
  "left":  {"title": "Left heading", "text": "paragraph", "bullets": ["..."], "mermaid": "graph..."},
  "right": {"title": "Right heading", "text": "paragraph", "bullets": ["..."]}
}
```

### `comparison`
```json
{
  "layout": "comparison",
  "title": "Slide title",
  "left_title": "✓ When to use",
  "right_title": "✗ When to avoid",
  "pros": ["reason 1", "reason 2"],
  "cons": ["reason 1", "reason 2"]
}
```

### `table`
```json
{
  "layout": "table",
  "title": "Slide title",
  "headers": ["Col A", "Col B", "Col C"],
  "rows": [
    ["val1", "val2", "val3"]
  ]
}
```

### `timeline`
```json
{
  "layout": "timeline",
  "title": "Roadmap",
  "phases": [
    {"name": "Phase 1", "time": "Q1 2026", "items": ["deliverable A", "deliverable B"]},
    {"name": "Phase 2", "time": "Q2 2026", "items": ["deliverable C"]}
  ]
}
```

### `quote`
```json
{
  "layout": "quote",
  "text": "The quote text itself.",
  "attribution": "Person Name, Title"
}
```

### `key_points`
```json
{
  "layout": "key_points",
  "title": "Slide title",
  "points": [
    {
      "title": "Point heading",
      "text": "Short supporting sentence",
      "icon": "🚀",
      "icon_file": "llm",
      "tooltip": "Longer detail shown on hover"
    }
  ]
}
```
> `icon_file` uses any icon from the catalog (see `references/icons.md`). Takes priority over `icon` emoji.
> Points are rendered in a responsive grid — 1 column for 1 item, up to 3 columns for 3+.

### `icon_grid`
```json
{
  "layout": "icon_grid",
  "title": "System Overview",
  "cols": 4,
  "icon_size": 80,
  "items": [
    {"label": "Users", "icon_file": "human", "sublabels": ["optional sub"]},
    {"label": "Agent", "icon": "🤖"}
  ],
  "arrows": [
    {"from": 0, "to": 1, "label": "sends request", "color": "#60a5fa"}
  ],
  "caption": "Optional bottom caption"
}
```
> Use for concept maps. `arrows` adds styled arrow dividers between icons.
> `icon_file` must be a name from the icon catalog or `.assets/logos/`. Never a path to `.assets/images/`.

### `icon_flow`
```json
{
  "layout": "icon_flow",
  "title": "AI Pipeline",
  "icon_size": 80,
  "rows": [
    {
      "items": [
        {"label": "Input", "icon_file": "human", "sublabel": "user query", "tooltip": "optional"},
        {"label": "Agent", "icon_file": "agent"}
      ],
      "arrows": ["sends to"]
    },
    {
      "items": [
        {"label": "Output", "icon_file": "document"},
        {"label": "LLM", "icon_file": "llm"}
      ],
      "arrows": ["returns"]
    }
  ],
  "caption": "Optional bottom caption"
}
```
> Row 2 flows right-to-left automatically (snake pattern). Down arrows connect rows on alternating sides.

### `explain_split`
```json
{
  "layout": "explain_split",
  "title": "Why it matters",
  "points": [
    {
      "icon": "⚡",
      "icon_file": "llm",
      "title": "Short label",
      "body": "Longer explanation sentence that gives context and detail."
    }
  ],
  "caption": "Optional bottom note"
}
```
> Each row renders as a 1/3 + 2/3 split: compact hook card on left, explanation on right.

### `stats`
```json
{
  "layout": "stats",
  "title": "Impact",
  "items": [
    {"value": "94%", "label": "Accuracy", "sublabel": "on test set"},
    {"value": "3×", "label": "Faster", "sublabel": "vs baseline"}
  ],
  "caption": "Source or caveat line"
}
```
> Pure integers animate (count up from 0). Suffixes like `%` or `×` render as static text.

### `step_by_step`
```json
{
  "layout": "step_by_step",
  "title": "How it works",
  "reveal": true,
  "two_col": false,
  "steps": [
    {"title": "Step name", "body": "Detail sentence", "icon": "🔍"},
    {"title": "Step name", "body": "Detail sentence"}
  ]
}
```
> `reveal: true` = press → to reveal each step. `two_col: true` = two columns of steps.
> Per-step `icon` is an emoji only. No image or `icon_file` per step.

### `code_snippet`
```json
{
  "layout": "code_snippet",
  "title": "Example",
  "lang": "python",
  "code": "def hello():\n    print('world')",
  "annotations": [
    {"line": 2, "text": "Entry point called by the orchestrator"}
  ],
  "caption": "Source: src/main.py"
}
```

### `checklist`
```json
{
  "layout": "checklist",
  "title": "Release Checklist",
  "reveal": true,
  "two_col": true,
  "items": [
    {"status": "done", "label": "Unit tests pass", "detail": "100% coverage"},
    {"status": "warn", "label": "Performance test", "detail": "P95 > 200ms"},
    {"status": "fail", "label": "Security scan"},
    {"status": "todo", "label": "Documentation"}
  ]
}
```
> Status icons: `done` = ✓ green, `warn` = ⚠ amber, `fail` = ✗ red, `todo` = ○ grey.
> Field is `label`, not `text`.

### `image_text`
```json
{
  "layout": "image_text",
  "title": "Slide title",
  "subtitle": "Image caption or sub-heading",
  "image": "../../../../../.assets/images/architecture.svg",
  "image_theme_tint": "auto",
  "image_side": "left",
  "body": "Paragraph text alongside the image.",
  "bullets": ["Supporting point 1", "Supporting point 2"]
}
```
> `image` path is relative to the rendered HTML file location.
> `image_theme_tint: "auto"` helps dark monochrome SVGs remain visible on dark themes. Use `"none"` to opt out.
> You can replace `image` with `mermaid` to keep the same split composition while rendering a live diagram instead of a static asset.

### `progression`
```json
{
  "layout": "progression",
  "title": "Six topics — increasing depth, pick your level",
  "subtitle": "Use the full slide when the path itself is the message",
  "body": "Start where your current level fits. This should read as one broad journey, not a cramped split view.",
  "takeaway": "Not a strict ladder — start where you fit, then move deeper when it helps.",
  "items": [
    {"stage": "Entry", "label": "Tools", "icon": "🔧", "text": "Know which assistant to reach for"},
    {"stage": "Beginner", "label": "Artifacts", "icon": "📄", "text": "Understand rules, skills, and steering"},
    {"stage": "Intermediate", "label": "SDD", "icon": "📐", "text": "Go from vision to plan to code"}
  ]
}
```
> Use `progression` when the whole slide should become the roadmap.
> It keeps the stages full-width and moves the explanation into a proper takeaway block instead of a side note.
> In PPTX, `progression` degrades to a clean `flow`-style fallback.

### `journey`
```json
{
  "layout": "journey",
  "title": "Topic Progression",
  "subtitle": "Entry to expert",
  "staircase": true,
  "items": [
    {"stage": "Entry", "label": "Prompting", "icon": "💬", "text": "Low barrier"},
    {"stage": "Beginner", "label": "Artifacts", "icon_file": "document", "text": "Reusable outputs"},
    {"stage": "Intermediate", "label": "Agents", "icon_file": "agent", "text": "Guided execution"},
    {"stage": "Advanced", "label": "Harnesses", "icon_file": "build", "text": "Workflow control"}
  ],
  "caption": "Optional bottom caption"
}
```
> Use `journey` when the message is about progression, maturity, or increasing difficulty.
> `staircase: true` nudges each successive card upward to reinforce the escalation.
> In PPTX, `journey` degrades to a clean `flow`-style fallback.

### `canvas`
```json
{
  "layout": "canvas",
  "title": "Spec-Driven Delivery",
  "subtitle": "Arrange concepts where the story needs them",
  "items": [
    {"id": "vision", "x": 4, "y": 60, "w": 14, "h": 14, "label": "Vision", "icon": "💡", "style": "accent"},
    {"id": "design", "x": 48, "y": 54, "w": 20, "h": 18, "label": "Design", "note": "HLD + LLD", "icon_file": "claude-code", "asset_fit": "logo"},
    {"id": "message", "x": 63, "y": 20, "w": 31, "h": 24, "label": "Takeaway", "body": "Start from intent. Design before you code.", "style": "outline"}
  ],
  "connectors": [
    {"from": "vision", "to": "design"},
    {"from": "design", "to": "message", "from_side": "top", "to_side": "left", "style": "dashed", "label": "explain"}
  ],
  "caption": "Optional bottom caption"
}
```
> Use `canvas` when strict rows or columns make the slide feel forced.
> Coordinates are percentages of the slide (`x`, `y`, `w`, `h`), so author it like a lightweight design board.
> Set `asset_fit: "logo"` when a wide brand mark should keep its aspect ratio instead of being squeezed into a square icon slot.
> In PPTX, `canvas` degrades to a readable bullet fallback and points readers to the HTML version for the full spatial layout.

### `person_grid`
```json
{
  "layout": "person_grid",
  "title": "The Team",
  "cols": 4,
  "people": [
    {"name": "Alice Martin", "role": "Lead Architect", "detail": "10 years infra", "avatar": "../../../../../.assets/images/alice.png"}
  ]
}
```
> `avatar` URL is optional — falls back to coloured circle with initials.

### `cycle`
```json
{
  "layout": "cycle",
  "title": "Development Lifecycle",
  "subtitle": "Optional subtitle line",
  "steps": [
    {"label": "Plan",   "text": "Define scope"},
    {"label": "Design", "text": "Architecture"},
    {"label": "Build",  "text": "Implementation"},
    {"label": "Test",   "text": "QA"},
    {"label": "Deploy", "text": "Release"}
  ],
  "arrow_labels": ["kickoff", "spec done", "PR merged", "signed off", "rollback?"],
  "body": "Optional concise message shown in a right-hand panel beside the ring."
}
```
> `steps`: 3–8 items. Each item needs at least `"label"`. Add `"text"` for a second line inside the circle.
> `arrow_labels`: optional array of strings — one per arrow, clockwise order. Leave `""` to skip a label.
> `body`: optional. When present, the ring shifts to the left and the text panel appears on the right.
> No images or icons per step.

### `flow`
```json
{
  "layout": "flow",
  "title": "3-Step Process",
  "steps": [
    {"label": "Discover", "bullets": ["User interviews", "Market research"]},
    {"label": "Design",   "bullets": ["Wireframes", "Prototyping"]},
    {"label": "Deliver",  "bullets": ["Dev handoff", "Go-live"]}
  ],
  "body": "Optional message shown below all boxes, spanning full width."
}
```
> `steps`: 2–6 items. Each needs at least `"label"`. Add `"bullets"` for a list inside the box, or `"text"` for a single line.
> `body`: optional. When present, boxes shift up and the text appears below a full-width accent rule.
> Field is `steps`, not `stages`. No images per step.

### `column_flow`
```json
{
  "layout": "column_flow",
  "title": "Sprint Kanban",
  "columns": [
    {"label": "Backlog",     "items": ["Feature A", "Feature B", "Bug fix"]},
    {"label": "In Progress", "items": ["Auth module", "Dashboard"]},
    {"label": "Review",      "items": ["API layer"]},
    {"label": "Done",        "items": ["Login page", "CI/CD"]}
  ]
}
```
> `columns`: 2–6 items. Each needs at least `"label"`. `"items"` (or `"bullets"`) is the list of strings stacked below.
> Items that exceed available vertical space are silently clipped — keep items concise.

### `diagram`
```json
{
  "layout": "diagram",
  "title": "Architecture",
  "mermaid": "graph LR\n  A[User] --> B[API]\n  B --> C[(DB)]",
  "caption": "Optional bottom caption",
  "side_text": "Optional explanation paragraph shown right of the diagram",
  "tooltips": {
    "API": "FastAPI gateway — handles auth + routing"
  }
}
```
> Any Mermaid diagram type works (graph, sequence, gantt, pie…). Click to zoom. `tooltips` keys match exact node labels.

### `chart`
```json
{
  "layout": "chart",
  "title": "Quarterly trend",
  "chart_type": "bar",
  "echarts_option": {
    "tooltip": {"trigger": "axis"},
    "xAxis": {"type": "category", "data": ["Q1", "Q2", "Q3", "Q4"]},
    "yAxis": {"type": "value"},
    "series": [
      {"type": "bar", "data": [12, 18, 15, 24], "name": "Adoption"}
    ]
  },
  "caption": "Optional source or caveat line"
}
```
> `chart_type` is a hint for humans; the real configuration lives in `echarts_option`.
> HTML renders the full Apache ECharts visual.
> PPTX currently shows a placeholder note instead of a native chart. Use `table` or `stats` instead if PPTX fidelity matters.
