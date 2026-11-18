# Narration Generation

Load this file when the user asks to "add narration", "write voice narration", or make the deck sound natural when spoken aloud.

> **For highly technical decks** (systems engineering, infrastructure, architecture, deep-dives with 18+ slides), load `references/technical-narration.md` **instead**. It uses 100-180 words per slide with analogies and examples, which is 3-4x longer than the standard guidance here. The standard 40-60 word narration is too shallow for technical topics where concepts need explanation, not just announcement.

The ▶ LISTEN button in the rendered HTML reads a `narration` field from each slide (falls back to `notes` if absent). Unlike `notes` (terse speaker reminders), `narration` must be **spoken aloud** — it needs to sound natural, clear, and professionally engaging.

Subtitles (CC) start **off** by default. Users can toggle them on with the CC button. This keeps the presentation clean on first view while making captions available on demand.

**This step is done entirely by the AI agent, not a script.**

---

## Step 1 — Read the narrator persona

Open the target JSON file. Look for a top-level `narrator` object:

```json
"narrator": {
  "persona": "enthusiastic tech educator — think energetic conference speaker",
  "tone": "conversational, witty, never robotic",
  "pacing": "one sentence per visual beat, pause naturally at commas",
  "language": "en",
  "avoid": ["bullet point number one", "as you can see", "this slide shows"]
}
```

If `narrator` is absent, **infer it from the deck title/topic** — default to a calm, credible technical presenter explaining the material to peers.

---

## Step 2 — Read every slide and generate its `narration`

For each slide in `slides[]`:

1. Extract all meaningful content: `title`, `subtitle`, `bullets`, `items`, `phases`, `rows`, `text`, `body`, `callout`, etc.
2. Extract the existing `notes` string if present — use it as a hint, not the final text.
3. Write a `narration` string that:
  - **Follows the slide's logic as a short story** — what matters, why it matters, what the audience should notice next
  - **Tells the story around the content, not a dry read-out**
  - **Uses natural spoken rhythm** — clear sentences, measured pace, no theatrical punchlines
  - **Adds explicit pauses** — use short sentences, commas, semicolons, em dashes, and occasional ellipses (`...`) to slow delivery; never pack a title plus agenda list into one breath
  - **Pauses after slide titles and section changes** — section and agenda slides should sound like a calm transition, not a rapid index readout
   - **Calls out interactions** — e.g. "click the theme button to switch palettes", "hover over the nodes to see tooltips"
   - **Runs 15–25 seconds when spoken aloud** (~40–60 words at 150 wpm) — tight, confident, never padded
   - **Stops when the point is made** — do not over-explain, do not sell, do not add a closing flourish for its own sake
  - **Tone: practitioner talking to peers** — not a product pitch, not a keynote performance, not a motivational speech
  - **Stay factual** — do not invent benefits, outcomes, risks, or intent that are not supported by the slide or source material
  - **Stay professional** — avoid hype, exaggerated urgency, and emotional overstatement
   - **Transition is optional** — only add a forward link if it genuinely sets up the next slide
4. Write the string in plain prose — no markdown, no asterisks, no brackets
5. **Avoid repeating `no` at the start of consecutive clauses** (e.g. `"No bullets, no diagrams, no chrome"`) — the Web Speech API language detector misreads repetitive `no` as Portuguese/Spanish and switches voice mid-sentence. Rephrase as `"Strip out the bullets, remove the diagrams, clear the chrome"` or similar.

### Voice guardrails

- Sound like an experienced engineer explaining a design or workflow to other professionals.
- Be engaging through clarity, sequence, and relevance — not through enthusiasm or marketing language.
- Prefer observation and implication over slogan-like statements.
- Use storytelling structure, but keep the facts anchored to what is actually on the slide.
- If the slide is already strong visually, the narration should guide attention, not compete for drama.

### Avoid these narration patterns

- hype words such as `fantastic`, `amazing`, `incredible`, `game-changing`, `revolutionary`
- grand claims such as `this changes everything`, `this is the future`, `this solves the problem once and for all`
- invented certainty such as `you need to do this`, `this is obviously the only way`, `this guarantees success`
- apocalyptic framing such as `without this, everything breaks`, `this is the end of the world`
- self-congratulatory phrasing such as `we have done so much good`, `we built something extraordinary`
- reading bullets verbatim with filler transitions

Prefer phrasing like:

- `Here the point is...`
- `What changes on this slide is...`
- `The useful distinction is...`
- `This is where the flow becomes more structured...`
- `The takeaway is practical...`

**Quality checklist per slide:**
- [ ] Would this sound natural read aloud by a colleague, not a salesperson?
- [ ] Does it avoid reading out the bullets word-for-word?
- [ ] Does it add context or insight not visible on screen?
- [ ] Is it under 60 words? If not, cut until it is.
- [ ] Does it stop when the point is made, without a marketing closer?
- [ ] Is every claim supported by the slide or the known source material?
- [ ] Does it sound professional and story-led without sounding enthusiastic for its own sake?

---

## Step 3 — Write narrations back to the JSON

Inject `"narration": "..."` into each slide object in the JSON, immediately after the `"notes"` line (or after `"layout"` if no `notes`). Do **not** remove or modify `notes`.

Example result:
```json
{
  "layout": "bullets",
  "title": "Bullets — scannable point lists",
  "bullets": ["..."],
  "notes": "Bullets is the default fallback layout.",
  "narration": "Every presentation needs a workhorse layout — and bullets is exactly that. It's the one that shows up when nothing more specific fits, and honestly? It handles everything. You can drop in a tooltip on any item so your audience can hover for deeper context. Stick a callout box underneath for that one insight that must not be missed. And if you want a diagram alongside, add a side visual with Mermaid code and it renders right there. Simple. Reliable. Always there for you."
}
```

---

## Step 4 — Re-render

After writing all narrations, re-render with the standard command:

```bash
python -W error .agents/skills/render-presentation-slide/tools/render_html.py \
  "<path/to/deck.json>" -o "<path/to/deck.html>" --theme custom --open
```

The ▶ LISTEN button will now speak the richer `narration` text. Users can enable CC subtitles via the CC toggle to see the text on screen while listening.

---

## Narrator persona — full schema

Add this block at the top level of the deck JSON (alongside `title`, `slides`, etc.):

```json
"narrator": {
  "persona": "string — who is speaking (e.g. 'a seasoned architect explaining to developers')",
  "tone": "string — adjectives (e.g. 'warm, direct, occasionally dry-humoured')",
  "pacing": "string — rhythm hint (e.g. 'deliberate, pause after key points')",
  "language": "en",
  "voice": "string — Azure TTS voice name (e.g. 'en-GB-RyanNeural'). If omitted, renderer picks a default.",
  "avoid": ["list of phrases/patterns to never use"]
}
```

If the JSON has no `narrator`, default to: experienced technical presenter, calm and direct tone, factual storytelling, avoid robotic filler phrases and avoid hype.

### Recommended voices

| Voice | Language | Character | Best for |
|---|---|---|---|
| `en-GB-RyanNeural` | British English | Calm, measured, professional male | Technical deep-dives, engineering decks |
| `en-GB-SoniaNeural` | British English | Warm, clear, female | Teaching, foundations, educational |
| `en-US-AriaNeural` | American English | Conversational, female | Product demos, lighter topics |
| `en-US-GuyNeural` | American English | Professional, male | Corporate, executive summaries |

Always specify `voice` explicitly. The default voice may not match the persona tone.
