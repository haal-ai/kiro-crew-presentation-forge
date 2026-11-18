# Re-voice a screen recording (retime narration)

Use this when the user recorded their screen while talking and wants their voice replaced
by a clear neural voice, with the text rewritten in simple English.

`retime_narration.py` gives **every block its own speed**: each block of the new script
is tied to the source time span where the user talked about the same screen, and that span
is sped up or slowed down so it lasts exactly as long as the new voice. The voice is never
stretched or pitched. Still screens (waiting, reading) are sped up more than moving
screens (typing, scrolling).

**A block is a paragraph: one screen or one topic, about 10–40 seconds.** One voice clip
per sentence sounds broken: every sentence ends with a pause, and a sentence that Whisper
split at a pause gets a gap in its middle. One clip per screen reads as natural speech, and
the screen still matches the voice screen by screen. `plan` writes paragraph blocks with
contiguous headers by default (`--group sentence` gives the old one-block-per-sentence
script), and `render` closes any gap left between two voiced blocks (`--keep-gaps` to opt out).

## Inputs

- **video** — `.mov` / `.mp4` screen recording with the user's voice. Always use the
  ORIGINAL recording as the source, never a rendered output: a rendered video already has
  a sped-up screen and would be sped up twice, and it loses quality.
- **voice** — ask "male or female voice?". If the user does not say, use `male`. Do not block on it.

| `--voice` | edge-tts voice |
|---|---|
| `male` (default) | `en-AU-WilliamMultilingualNeural` |
| `female` | `en-US-AvaMultilingualNeural` |
| any edge-tts name | e.g. `en-GB-SoniaNeural` |

## Steps

```bash
T=.agents/skills/render-presentation-slide/tools

# 1. Paragraph blocks with exact source times -> <video>.retime.txt (Whisper word timestamps)
python $T/retime_narration.py plan --input "<video>" --prompt "<product names, jargon>"

# 2. Look at the screen: grab a frame at the start of each block and read the names on it.
ffmpeg -v error -ss 2:15 -i "<video>" -frames:v 1 -vf scale=1280:-1 frame_2_15.jpg

# 3. Rewrite the text under each header (see rules below). Keep the headers contiguous.

# 4. Timing check, no video
python $T/retime_narration.py render --input "<video>" --script "<video>.retime.txt" --voice male --dry-run

# 5. Render
python $T/retime_narration.py render --input "<video>" --script "<video>.retime.txt" \
  --voice male --output "<output>.mp4"
```

## Rewrite rules

The speaker is often not a native English speaker, and speech is full of filler. The new
text must be **correct, natural English that stays simple** — a good written version of
what they meant, not a cleaned-up transcript.

- **Rewrite, do not transcribe.** Drop fillers and spoken glue that adds nothing: "uh",
  "so", "you know", "basically", "anyway", "and so on", "and everything", "as you can see",
  "obviously", "let me show you", repeated words and false starts. "Anyway, this is one
  session" becomes "And this is one session."
- **Fix the English, not only the words.** Correct grammar, word order, tenses, articles
  ("a", "the"), prepositions and wrong word choices. If a sentence sounds strange, rebuild it.
- **Keep the speaker's topics and their order** — that is the story, and it keeps the voice
  on the right screen. Improve how it is said, not what is shown.
- **Make it precise.** Fix misheard product names from the screen (frames) and from the
  product's docs, code and app manifests (Whisper writes "Kiru Crew" for Kiro Crew,
  "conference" for Confluence, "get a B shoot" for GitHub issues). You may complete a vague
  sentence with a fact you have verified in the docs or on screen — never with a guess.
- **Spell out acronyms** the listener may not know, the first time: "AI-DLC" becomes "the
  AI-Driven Development Life Cycle, a method from AWS". A voice reading "AIDLC" is not understood.
- **Simple, common, international English:** short sentences, one idea per sentence,
  everyday words that any non-native listener knows.
- **No slang, no idioms, no American-only or British-only expressions** — not "gonna",
  "awesome", "cool", "folks", "brilliant", "cheers", "a piece of cake", "kick off".
- Keep product names, technical terms and on-screen labels exactly as they are.
- **Never split a sentence across two blocks**, and keep each block about the screen it covers.

Example:

> said: *"So now I will going to open the chat and I write him my question for see what he answer"*
> new: *"Now I open the chat. I type my question to see the answer."*

Script editing:

- One block per screen or topic. Merge blocks that talk about the same screen: delete the
  second header and set the first header's end time to the second's end.
- **Keep the headers contiguous**: each block ends where the next one starts. A span that
  no header covers is a silence in the narration (`render` closes such gaps by default).
- Retake or mistake: add `cut` to the header, e.g. `[0:12.40-0:18.90 cut]` — that part of the video is removed.
- A part with no voice on purpose: leave the block body empty — the span is kept and sped up like a pause.
- Per-block options: `voice=female`, or `wav=<file>` to use a ready-made audio clip.

## Long recordings: make a series

A recording longer than about 6 minutes, or one that covers several topics, is easier to
watch as several short videos. Propose the split to the user (topic, source range, length)
before rewriting. Then write one script per video and render each one with `--range`:

```bash
python $T/retime_narration.py render --input "<video>" --script part2.retime.txt \
  --range 3:39.30-10:00.40 --voice male --output part2.mp4
```

Start each range on a block boundary (the tool warns when a block crosses the edge). Give
each video its own short first sentence ("Kiro Crew has many applications.") and a short
last sentence, and remove a line like "I will not go into the details" that only made sense
for the whole recording. Voice clips are cached, so only new text costs TTS time.

## QA before telling the user it is done

1. Read the report table. Fix every `WARN` line:
   - "voice is shorter than the screen" → add words, or `cut` part of the span, or raise `--max-speed`
   - "voice is longer than the screen action" → remove words, or widen the span
2. Check the narration has no gaps: no silence longer than about 0.7 s.
   ```bash
   ffmpeg -hide_banner -i "<output>.mp4" -vn -af silencedetect=noise=-40dB:d=0.7 -f null - 2>&1 | grep -c silence_duration
   ```
3. Spot-check frames at a few block starts in the output: the screen must show what the voice says.
4. A long silent end (the user stopped talking but kept recording) → add a `cut` block for it.
5. When you re-render, the output file is replaced in place: tell the user to reopen it.

Outputs: `<output>.mp4`, `<output>.timeline.json` (every piece with its speed), and a
`<output>.retime-work/` cache folder (voice clips; re-renders after a text change are fast).

## Requirements

`ffmpeg` on PATH and `pip install -r requirements-retime.txt` (Whisper is about 2 GB with
torch and is only needed for `plan`). The voice uses edge-tts, which needs internet and sends
the script text to Microsoft's TTS service.
