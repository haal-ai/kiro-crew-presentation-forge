# Themes, Effects, and Portability

Load this file when the user asks about theming, custom CSS, interactive runtime effects, or how to share a deck outside the repo.

---

## HTML themes

The HTML renderer provides three generic themes and an optional custom theme:

| Theme | CLI | Notes |
|---|---|---|
| `custom` | `--theme custom` | Optional private palette; falls back to generic light. |
| `dark` | `--theme dark` | Original deep-blue dark theme. |
| `light` | `--theme light` | **Default**. Light surfaces, dark text. |
| `high-contrast` | `--theme high-contrast` | Black background, white text, yellow/cyan accents. AA-compliant. |

The 🎨 button in the rendered HTML cycles through all four themes at runtime.

### Custom CSS overrides

Append a custom CSS file on top of the chosen theme:

```bash
python .agents/skills/render-presentation-slide/tools/render_html.py deck.json \
  -o deck.html --theme custom --theme-css path/to/overrides.css
```

The contents of `overrides.css` are injected into the rendered HTML and persist when exporting/printing.

---

## PPTX themes

`render_pptx.py --theme <name>` builds a **real PowerPoint theme** from the deck theme
(`custom`, `dark`, `light`, `high-contrast`, plus `default`, `warm`, `corporate`): the slide
background, text, card and accent colours of the HTML theme, with Aptos fonts. Every shape uses
theme colour slots, so the deck can still be re-coloured from PowerPoint's **Design** tab.

| Flag | Purpose |
|---|---|
| `--theme <name>` | Palette for the generated PowerPoint theme (default `dark`). |
| `--theme-from <other.pptx>` | Use the theme of another PPTX file instead (e.g. an official template). `--theme-index N` picks its N-th theme. |

## PPTX motion

| Flag / JSON | Purpose |
|---|---|
| `--transition fade\|morph\|none` | Slide transition (default `fade`). `morph` needs PowerPoint 2019+/365 and falls back to fade elsewhere. |
| `--animate auto\|click\|none` | Entrance animation for each card / step / column (default `auto`: they build up on their own; with `--narrate` they are spread over the narration). |
| `--watermark` | Add the faint automatic background icon on text slides (off by default). |
| deck `"pptx": {"transition": "morph", "animate": "click", "watermark": true}` | Same options, stored in the deck. |
| slide `"animate": false` | No entrance animation on that slide. |
| slide `"icon": "<name>"` / `"icon": null` | Force or suppress the background icon on that slide. |

Built-in SVG icons are inserted as **native PowerPoint icons** (vector, with a PNG fallback), so
they can be recoloured or converted to shapes in PowerPoint. Diagrams are grouped native shapes,
not SmartArt: they open the same way in PowerPoint, Keynote, Google Slides and LibreOffice.

---

## Interactive effects (apply to any slide)

| Effect | How to enable | What it does |
|---|---|---|
| **reveal** | `"reveal": true` on `step_by_step` or `checklist` | Items appear one at a time with → key |
| **animated counter** | Use `stats` layout with integer `value` | Numbers count up from 0 when slide enters view |
| **diagram zoom** | Use `diagram` layout | Click on diagram = fullscreen zoom overlay |
| **tooltip** | `"tooltip": "text"` on any `key_points`, `icon_flow`, or `bullets` item | Hover card appears |
| **side Mermaid** | `"side_visual": "graph..."` on `bullets` | Diagram renders in right column |
| **two columns** | `"two_col": true` on `agenda`, `checklist`, `step_by_step` | Layout splits into 2 columns |

---

## Sharing / portability

`image` and `avatar` paths are resolved **relative to the rendered HTML file**.
Sharing a deck outside the repo therefore requires copying the referenced images alongside it.

### Recommended export workflow

1. Copy the rendered HTML and its referenced images into a single folder.
2. Flatten the paths in the source JSON (e.g. `"image": "images/foo.svg"`) and re-render.
3. Or export to PPTX — `render_pptx.py` embeds images into the file, so the `.pptx` is fully self-contained.
