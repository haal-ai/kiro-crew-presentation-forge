# Technical Narration Pattern

Load this file when writing narration for **highly technical presentations** — systems engineering, infrastructure, architecture, deep-dive topics where the audience needs concepts explained, not just announced.

This pattern was developed and proven on a 149-slide, 4-deck series on LLM inference infrastructure. It is the **override** for the standard 40-60 word guidance in `narration.md` when the topic demands depth.

---

## When to use this pattern

Use this pattern when **any** of the following are true:
- The deck explains internal mechanisms (how something works, not just what it does)
- The audience may not know every acronym (HBM, KV cache, NCCL, NVLink, etc.)
- The topic involves tradeoffs that need examples to be understood
- The deck is 18+ slides (long-form, needs storytelling to maintain engagement)
- The user has asked for "more explanation", "deeper narration", or "examples"

**Do NOT use this pattern for:**
- Executive summaries (use standard 40-60 word narration)
- Marketing decks (use standard narration)
- Short decks (< 18 slides) where brevity is the point

---

## The core difference: 100-180 words per slide

Standard narration: 40-60 words (~15-25 seconds). States the point, moves on.

Technical narration: 100-180 words (~40-70 seconds). Explains the concept, gives an analogy, gives a concrete example, then moves on.

The audience is listening, not reading. They cannot re-scan a paragraph they missed. So each concept must be:
1. **Stated** — what is this thing?
2. **Analogised** — what is it like, in everyday life?
3. **Exemplified** — give me a concrete instance with numbers
4. **Connected** — how does it relate to what we just covered?

---

## The narrator persona that works

### Voice: en-GB-RyanNeural

This voice (British male, calm, measured) has been used across 149 slides and consistently produces clear, professional narration. It handles technical terms well and sounds like a senior engineer explaining to a peer.

```json
"narrator": {
  "persona": "a calm, measured British systems engineer walking a peer through the topic — thinks in hierarchies and tradeoffs, never rushes a key idea, loves a concrete example",
  "tone": "soft, unhurried, quietly precise, dryly observant, generous with explanation",
  "pacing": "very deliberate — long pauses after each key concept, short sentences, let the numbers and examples breathe",
  "language": "en-GB",
  "voice": "en-GB-RyanNeural",
  "avoid": ["as you can see", "let's dive in", "exciting", "game-changer", "revolutionary", "this changes everything", "without this everything breaks", "obviously", "simply"]
}
```

### Persona variants by deck type

| Deck type | Persona tweak | Tone tweak |
|---|---|---|
| Foundations / teaching | "a patient British teacher who assumes nothing" | "warm, encouraging, never condescending, loves a good analogy" |
| Architecture / overview | "a calm, measured British systems engineer walking a peer through the full stack" | "soft, unhurried, quietly precise, generous with explanation" |
| Deep-dive / internals | "a patient British systems engineer who has spent years inside the system" | "methodical, quietly enthusiastic about clever engineering, never glib" |
| Design / abstraction | "a thoughtful British systems engineer who appreciates a clean abstraction" | "measured, quietly admiring of good engineering, never breathless" |

### Other voices that work

If a different voice is needed, these have been tested:
- `en-GB-SoniaNeural` — British female, warm, clear (good for teaching decks)
- `en-US-AriaNeural` — American female, conversational (good for product demos)
- `en-US-GuyNeural` — American male, professional (good for corporate decks)

Always specify `voice` explicitly in the `narrator` block. If omitted, the renderer picks a default that may not match the persona.

---

## Pacing: how to write pauses

The text-to-speech engine reads `...` (three dots / ellipsis) as a **noticeable pause**. This is the primary tool for controlling delivery speed.

### Pause patterns

| Pattern | Effect | When to use |
|---|---|---|
| `...` between sentences | Short pause (~0.5s) | Default — use between most sentences |
| `...` after a key term | Emphasis pause (~0.5s) | After introducing a new concept: "The KV cache ... is the model's memory." |
| `...` between clauses | Micro-pause (~0.3s) | To break up a long sentence: "The weights ... the recipe. ... The input ... the ingredients." |
| Two `...` in a row (`... ...`) | Long pause (~1s) | Before a major reveal or conclusion |
| Short sentences | Natural pause at period | "Simple. ... Efficient. ... Universal." |

### Example narration with pacing

```
"Let me make this concrete with numbers. ... An H100 has eighty gigabytes of HBM. ... That is the whole budget. ... For everything. ... Weights, KV cache, activations, the current batch. ... All of it. ... Now, the weights of a seventy-billion-parameter model in sixteen-bit precision take about one hundred and forty gigabytes. ... Already too big for one GPU. ... But here is the staggering part. ... A single request - just one conversation - with a hundred and twenty-eight thousand tokens of context ... needs three hundred and twenty gigabytes of KV cache. ... Three hundred and twenty. ... For one conversation. ... That is four times the entire GPU."
```

Read this aloud. The pauses give the listener time to absorb each number. Without them, it would be a breathless data dump.

---

## Storytelling structure for technical decks

### The four-beat pattern (per slide)

1. **Setup** — "Let me explain X." or "Now a subtle but important point."
2. **Concept** — Define the thing, plainly.
3. **Analogy** — "Think of it as..." or "Imagine..."
4. **Example** — "Concrete example:..." with real numbers.

### The section pattern (per topic)

1. **Section slide** — "Layer N — Topic Name" (sets the stage, 30-40 words)
2. **Concept slide(s)** — explain what it is (key_points or explain_split)
3. **Diagram slide** — visualise it (diagram with Mermaid)
4. **Example slide** — make it concrete with numbers (stats, key_points, or diagram)
5. **Connection slide** — how it ties to the previous/next layer

### The deck pattern (overall)

1. **Title** — what is this deck about
2. **Agenda** — the structure, 4-6 items
3. **Sections** — each major topic, with the section pattern above
4. **Synthesis** — a diagram or table that ties everything together
5. **Myths/confusions** — common misunderstandings, debunked (audiences love this)
6. **One sentence** — the thesis, as a quote slide
7. **Thank you** — closing, forward-looking

---

## The analogy library

Analogies that have been tested and work well in technical narration:

| Concept | Analogy | Source deck |
|---|---|---|
| HBM | "The GPU's desk — everything it's working on must fit on it" | Deck 01 |
| KV cache | "A reading notebook — jot down key facts so you don't re-read the book" | Deck 01 |
| Memory hierarchy | "A pyramid — tip is HBM, base is remote storage" | Deck 01 |
| Dynamo / KVBM / NIXL | "Warehouse manager / inventory policy / forklift" | Deck 01, 02 |
| Idle request in HBM | "Leaving your car running in a parking spot" | Deck 01 |
| Weights | "A recipe — refined over training, frozen at deployment" | Deck 00 |
| Embeddings | "A library — each book has a spine label (key) and content (value)" | Deck 00 |
| Attention Q/K/V | "Library search — your question (query), spine labels (keys), book content (values)" | Deck 00 |
| Matrix multiplication | "A voting system — each output cell is a weighted sum" | Deck 00 |
| GPU kernel | "A foreman giving instructions to workers" | Deck 00 |
| PagedAttention | "OS virtual memory — pages and block tables, from the 1960s" | Deck 03 |
| Tensor parallelism | "Splitting a layer's attention heads across GPUs" | Deck 01 |
| Pipeline parallelism | "An assembly line — each stage processes a chunk" | Deck 01 |
| Prefix caching | "Two users share a system prompt — compute once, reuse" | Deck 02 |
| Quantization | "Fewer bits per weight = smaller model, at some accuracy cost" | Deck 03 |

When writing new technical decks, **invent analogies in this style**. The pattern is: everyday object → technical concept → why they match → where the analogy breaks down (optional).

---

## Acronym handling

**Always spell out an acronym the first time it appears in narration**, even if it is also spelled out on the slide. The listener cannot re-read the slide.

Pattern:
```
"... HBM — High Bandwidth Memory — is the memory stacked on top of the GPU chip. ..."
```

After the first introduction, use the acronym alone:
```
"... When HBM fills up, KVBM pages cold blocks to DRAM. ..."
```

**Exception**: if the acronym is universally known (CPU, GPU, RAM, API), do not spell it out. Use judgment.

---

## What to avoid in technical narration

1. **Do not read the bullets verbatim** — the audience can see them. Add context, analogy, or example instead.
2. **Do not skip the analogy** — for a technical audience, the analogy is often more valuable than the definition. It gives them a mental model.
3. **Do not rush the numbers** — when citing a statistic (80 GB, 3.35 TB/s, 70 billion parameters), pause before and after. Let the number land.
4. **Do not use hype words** — "revolutionary", "game-changer", "exciting". The audience is technical. They want precision, not enthusiasm.
5. **Do not assume vocabulary** — if a term might be unfamiliar (tensor, kernel, FLOPs, bandwidth), define it briefly. Even technical audiences appreciate a refresher.
6. **Do not pack multiple concepts into one narration** — one concept per slide, one slide per narration. If a concept needs more, split the slide.

---

## Quality checklist for technical narration

- [ ] Is it 100-180 words? (40-70 seconds spoken)
- [ ] Does it spell out every acronym on first use?
- [ ] Does it include at least one analogy or concrete example?
- [ ] Does it use `...` pauses to control pacing?
- [ ] Does it avoid reading bullets verbatim?
- [ ] Does it avoid hype words?
- [ ] Does it connect to the previous or next slide where appropriate?
- [ ] Would a colleague find this clear and unhurried when listened to without seeing the slide?
