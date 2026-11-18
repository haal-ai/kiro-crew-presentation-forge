# Long-Deck Workflow (18+ slides)

Load this file when building a presentation with **more than 18 slides**, or when the agent crashes / runs out of context trying to write an entire deck in one operation.

---

## Why this file exists

Writing a 30-45 slide deck as a single `write` tool call **will crash the agent**. The JSON payload is too large, the narration is too long, and a single syntax error invalidates the entire file. This file documents the incremental build process that was proven on a 4-deck, 149-slide project (Decks 00-03 on LLM inference).

---

## The incremental build process

### Step 1 — Write the header + first section (~12-15 slides)

Use the `write` tool to create the JSON file with:
- The full top-level metadata (`$schema`, `title`, `subtitle`, `company`, `author`, `date`, `maturity`, `confidentiality`, `narrator`)
- The `slides` array containing **only the first section** of slides (typically the intro + first major topic)

Validate immediately:
```bash
python -c "import json; d=json.load(open('deck.json',encoding='utf-8')); print('OK, slides:', len(d['slides']))"
```

### Step 2 — Append subsequent sections via Python scripts

For each subsequent section, create a small Python script (`append_partN.py`) that:
1. Defines the new slides as a Python list of dicts
2. Reads the existing JSON
3. Extends `deck["slides"]` with the new list
4. Writes the JSON back
5. Prints the new slide count

```python
"""Append Part N slides to the deck."""
import json

DECK = r"<absolute\path\to\deck.json"

partN = [
    { "layout": "section", "title": "...", "narration": "..." },
    # ... more slides
]

with open(DECK, "r", encoding="utf-8") as f:
    deck = json.load(f)

deck["slides"].extend(partN)

with open(DECK, "w", encoding="utf-8") as f:
    json.dump(deck, f, indent=2, ensure_ascii=False)

print(f"Appended {len(partN)} slides. Total: {len(deck['slides'])}")
```

Run it:
```bash
python append_partN.py
```

### Step 3 — Validate after each append

After each append, validate the JSON:
```bash
python -c "import json; d=json.load(open('deck.json',encoding='utf-8')); print('OK, slides:', len(d['slides'])); print('Layouts:', [s['layout'] for s in d['slides']])"
```

### Step 4 — Clean up temp scripts

After all sections are appended and the deck is complete:
```bash
del append_part*.py
```

### Step 5 — Render

```bash
python -W error .agents/skills/render-presentation-slide/tools/render_html.py \
  "<path/to/deck.json>" -o "<path/to/deck.html>" --theme custom
```

For 30+ slides with audio, this takes several minutes. Run in background:
```bash
# Use run_in_background: true in the exec tool
```

---

## Sizing guide

| Deck size | Sections | Slides per section | Approach |
|---|---|---|---|
| 1-18 slides | 1 | all | Single `write` call |
| 19-30 slides | 2-3 | 10-15 | `write` header + 1-2 appends |
| 31-50 slides | 3-4 | 10-15 | `write` header + 2-3 appends |
| 50+ slides | 4-5 | 10-15 | `write` header + 3-4 appends |

**Never exceed ~15 slides per `write` or `append` call.** The narration text for 15 slides is already 15,000+ characters.

---

## Narration sizing for technical decks

For **highly technical presentations** (systems engineering, infrastructure, architecture), each slide's narration should be **100-180 words** — roughly 40-70 seconds of spoken audio. This is 3-4x longer than the standard 40-60 word guidance in `narration.md`.

See `references/technical-narration.md` for the full pattern.

---

## Checklist before rendering

- [ ] JSON validates (no syntax errors, no invalid control characters)
- [ ] All Mermaid diagrams use safe syntax (see `references/mermaid-syntax.md`)
- [ ] Every slide has a `narration` field
- [ ] `narrator` block has `voice` specified (e.g., `en-GB-RyanNeural`)
- [ ] Slide count matches expectation
- [ ] No temp `append_*.py` scripts left behind
