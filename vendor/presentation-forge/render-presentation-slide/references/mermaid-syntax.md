# Mermaid Syntax Reference — Safe Patterns and Known Errors

Load this file when writing Mermaid diagrams for any slide. The renderer uses **Mermaid 11** (loaded from CDN). Mermaid is parsed by the browser **after** the HTML is generated, so syntax errors do not crash the render — they produce **blank or broken diagrams** that are easy to miss.

This file documents every syntax error that has been encountered and fixed in real decks, with the correct pattern to use instead.

---

## The renderer's Mermaid setup

The renderer (`render_html.py`) loads Mermaid 11 and initializes it with:

```javascript
mermaid.initialize({
  startOnLoad: true,
  theme: 'base',
  themeVariables: {
    primaryColor: '<accent>',
    primaryTextColor: '#fff',
    lineColor: '<mermaid_line_color>',
    // ...
  },
  flowchart: { curve: 'basis', padding: 20, useMaxWidth: true },
  sequence: { actorMargin: 80, messageMargin: 50, useMaxWidth: true, mirrorActors: true },
  fontSize: 16
});
```

The Mermaid code is injected into a `<div class="mermaid">CODE</div>`. The browser parses it as **HTML first**, then Mermaid parses the text content. This dual parsing is the source of most errors.

---

## Error 1: `<br/>` in node labels — BREAKS RENDERING

### The problem

```mermaid
graph TD
  A["Frontend<br/>accepts requests"] --> B["Router<br/>routes to workers"]
```

The browser parses `<br/>` as an **HTML element** inside the div, before Mermaid sees the text. Mermaid receives a broken string with a DOM node in the middle. The diagram either renders incorrectly or not at all.

### The fix

Use `\n` (newline escape) in the JSON string instead of `<br/>`:

```json
"mermaid": "flowchart TD\n  A[\"Frontend\\naccepts requests\"] --> B[\"Router\\nroutes to workers\"]"
```

In the rendered HTML, Mermaid 11 interprets `\n` inside node labels as a line break. This is the **only** safe way to do multi-line node labels.

### Rule

> **Never use `<br/>`, `<br>`, or any HTML tag inside Mermaid node labels.** Use `\n` for line breaks.

---

## Error 2: `classDef` and `class` statements — UNRELIABLE

### The problem

```mermaid
graph TD
  A[Node A] --> B[Node B]
  classDef blue fill:#1e3a5f,stroke:#60a5fa,color:#e2e8f0;
  class A blue;
```

`classDef` with semicolons and `class` statements are parsed inconsistently across Mermaid versions. In Mermaid 11 with the renderer's configuration, they sometimes work and sometimes silently fail, leaving nodes unstyled.

### The fix

Use per-node `style` statements instead:

```mermaid
flowchart TD
  A[Node A] --> B[Node B]
  style A fill:#1e3a5f,stroke:#60a5fa,color:#e2e8f0
  style B fill:#1f2937,stroke:#93c5fd,color:#e2e8f0
```

`style` is applied directly to a specific node ID and is reliably parsed.

### Rule

> **Never use `classDef` or `class` statements.** Use `style <nodeId> fill:...,stroke:...,color:...` for each node individually. No semicolons needed.

---

## Error 3: Special unicode characters in node labels — BREAKS PARSING

### The problem

```mermaid
graph TD
  A["Block 0 · 1 · 2 · 3"] --> B["0→7, 1→2, 2→9"]
```

Unicode characters like `·` (middle dot), `→` (arrow), `↔` (bidirectional arrow), `–` (en dash), `—` (em dash) can break Mermaid's parser, especially when they appear inside `["..."]` label strings. The behavior varies by browser and Mermaid version.

### The fix

Replace unicode with ASCII equivalents:

| Unicode | ASCII replacement |
|---|---|
| `·` (middle dot) | `,` (comma) or ` ` (space) |
| `→` (arrow) | `to` or `->` |
| `↔` (bidirectional) | `<->` |
| `–` (en dash) | `-` (hyphen) |
| `—` (em dash) | `-` (hyphen) |
| `Σ` (sigma) | `sum` |
| `≈` (almost equal) | `~` |

```mermaid
flowchart TD
  A["Block 0, 1, 2, 3"] --> B["0 to 7, 1 to 2, 2 to 9"]
```

### Rule

> **Use only ASCII characters inside Mermaid node labels.** Replace all unicode punctuation, arrows, and symbols with ASCII equivalents.

---

## Error 4: Literal newlines in Mermaid strings — INVALID JSON

### The problem

When writing JSON by hand (or when a tool inserts a real newline), the Mermaid string contains an actual newline character inside a JSON string, which is invalid JSON:

```json
"mermaid": "graph TD\n  A[Node A]\n  --> B[Node B]"
```

If a literal newline (not `\n` escape) appears inside the JSON string value, `json.load()` fails with `Invalid control character`.

### The fix

Always use `\n` (backslash-n, the JSON escape) in Mermaid strings, never literal newlines. When using Python `json.dump()` to write the file, this is handled automatically. When writing JSON by hand, ensure no literal newlines exist inside string values.

### Rule

> **Mermaid strings must use `\n` escapes, never literal newline characters.** Use `json.dump()` to write JSON files — it handles escaping automatically.

---

## Error 5: Tall vertical diagrams overflow the slide

### The problem

A `flowchart TD` (top-down) diagram with 5+ nodes in a vertical chain renders taller than the slide's viewport. The bottom nodes are clipped or invisible.

### The fix

Switch to `flowchart LR` (left-right) for diagrams with 4+ nodes in a chain:

```mermaid
flowchart LR
  A[Step 1] --> B[Step 2] --> C[Step 3] --> D[Step 4] --> E[Step 5]
```

For diagrams that must be vertical (e.g., hierarchical with branches), keep the chain short (3 nodes max) and use branches to spread horizontally:

```mermaid
flowchart TD
  A[Top] --> B[Left branch]
  A --> C[Right branch]
```

### Rule

> **Use `flowchart LR` for any linear chain of 4+ nodes.** Use `flowchart TD` only for short vertical chains (3 nodes max) or branching hierarchies.

---

## Error 6: `subgraph` labels with special characters

### The problem

```mermaid
graph TD
  subgraph "Contiguous per-request allocation"
    R1[Req A]
  end
```

Subgraph labels in quotes sometimes work, but are inconsistent. Labels with spaces, hyphens, or special characters can break.

### The fix

Use the `subgraph id[Label]` syntax:

```mermaid
flowchart TD
  subgraph S1[Contiguous allocation]
    R1[Req A]
  end
```

Or use simple single-word labels:

```mermaid
flowchart TD
  subgraph Allocation
    R1[Req A]
  end
```

### Rule

> **Use `subgraph <id>[<Label>]` syntax for subgraphs with multi-word labels.** Avoid quoted subgraph labels.

---

## Error 7: Light theme node text unreadable on dark custom fills

### The problem

Deck Mermaid diagrams often use dark custom node fills, for example:

```mermaid
flowchart LR
  A[8x GPUs] --> B[NVLink Switch]
  style A fill:#1f2937,stroke:#93c5fd,color:#e2e8f0
```

In the dark, custom, and high-contrast themes this looks correct. In the renderer's **light** theme, Mermaid may render HTML-based node labels (`foreignObject` / `.nodeLabel`) with dark text despite the `color:#e2e8f0` style. The result is dark text on a dark node, nearly invisible.

### The fix

The renderer now includes CSS that forces Mermaid **node labels** to light text in `body.theme-light`, while keeping edge labels dark on the white canvas:

```css
body.theme-light .mermaid .node .label,
body.theme-light .mermaid .nodeLabel,
body.theme-light .mermaid .nodeLabel *,
body.theme-light .mermaid foreignObject .nodeLabel,
body.theme-light .mermaid foreignObject .nodeLabel * {
  color: #f8fafc !important;
  fill: #f8fafc !important;
}
body.theme-light .mermaid .edgeLabel,
body.theme-light .mermaid .edgeLabel * {
  color: #0f172a !important;
  fill: #0f172a !important;
  background: rgba(255,255,255,0.78) !important;
}
```

### Rule

> **When using dark custom node fills, verify diagrams in light mode as well as dark/custom.** If node labels vanish in light mode, fix renderer CSS rather than weakening the deck's diagram colors.

---

## Safe Mermaid template

Here is a template that uses all the safe patterns. Copy this as a starting point:

```json
"mermaid": "flowchart LR\n  A[Node One] --> B[Node Two]\n  B --> C[Node Three]\n  C --> D[Node Four]\n  style A fill:#1e3a5f,stroke:#60a5fa,color:#e2e8f0\n  style B fill:#1f2937,stroke:#93c5fd,color:#e2e8f0\n  style C fill:#1f2937,stroke:#93c5fd,color:#e2e8f0\n  style D fill:#111827,stroke:#64748b,color:#94a3b8"
```

### Color palette that works with the custom theme

| Role | Fill | Stroke | Text color |
|---|---|---|---|
| Primary / accent | `#1e3a5f` | `#60a5fa` | `#e2e8f0` |
| Secondary | `#1f2937` | `#93c5fd` | `#e2e8f0` |
| Tertiary / muted | `#111827` | `#64748b` | `#94a3b8` |
| Highlight / purple | `#3b1f4d` | `#c084fc` | `#e2e8f0` |
| Error / red | `#3b1f1f` | `#f87171` | `#fecaca` |

---

## Pre-render validation checklist

Before rendering a deck with Mermaid diagrams, scan every `mermaid` field and check:

- [ ] No `<br/>`, `<br>`, or any HTML tags inside node labels
- [ ] No `classDef` or `class` statements — use `style` per node
- [ ] No unicode characters (arrows, dots, dashes, symbols) — use ASCII
- [ ] No literal newlines — only `\n` escapes
- [ ] Linear chains of 4+ nodes use `flowchart LR`, not `TD`
- [ ] Subgraph labels use `subgraph id[Label]` syntax, not quoted strings
- [ ] All `style` declarations have no trailing semicolons

If any check fails, fix it before rendering. A broken Mermaid diagram renders as blank space and is easy to miss in the final HTML.
