# Local deck narration: Heart and Michael

For `chatterbox:heart` or `chatterbox:michael`, use the optional Apple Silicon
MLX runtime already shared by Explain a demo. Use existing dependencies and model
caches first. Do not download another model or silently switch to edge-tts.
The runtime can be selected with `PRESENTATION_FORGE_DEMO_PYTHON`; otherwise it
is `<app>/data/demo-runtime/.venv/bin/python`. A missing runtime is a setup
requirement, not successful narration. The existing setup script prepares it.

1. Write `narration` for every narrated slide. Use direct storytelling, simple
   English and natural speed. Keep notes as separate evidence. Expression 0.8
   means Chatterbox `exaggeration`, with `cfg_weight=0.3`. It is not pitch or rate.
2. Run `<local-python> <app>/scripts/narrate_deck.py deck.json --output narration
   --voice both --expression 0.8`. This loads cached local models only, writes
   per-slide WAVs and a hash-checked `narration/narration.json`. Interrupted runs
   reuse completed clips. Heart and Michael use synthetic reference recordings.
3. Run `<render-python> <tools>/render_html.py deck.json -o deck.html --theme
   custom --audio-manifest narration/narration.json --narration-voice heart`
   (or `michael`). HTML includes both tracks and a visible voice choice. Changing
   voice stops the old clip; press Listen to hear the chosen voice. The default
   voice remains in `narrationAudioSrcs` for existing PPTX/video tools. Missing
   local playback reports an error instead of substituting a browser voice.
4. Run `<render-python> <tools>/render_pptx.py deck.json -o deck.pptx --theme
   custom --audio-from deck.html`. PowerPoint embeds the HTML's initial voice.
   To export the other voice, render HTML with the other `--narration-voice` and
   use that HTML as `--audio-from`. PowerPoint does not have the HTML voice picker.
5. Optional video uses `render_video.py --tts html --html deck.html`, preserving
   the chosen initial voice. No new synthesis or online voice request is needed.
6. Check real browser audio playback for both choices, pause/stop, subtitles and
   all four visual themes. The optional local `scripts/check_deck_narration.py`
   compares the clips to the script with cached Whisper. It enables Whisper's
   repetition-recovery decoding and excludes words outside the actual clip.
   Speech recognition is a wording check, not a judgment of voice pleasantness.

FFmpeg packages WAVs as MP3 for portable HTML and PPTX. There are no speed,
pitch, denoise or other audio effects. HTML inserts a 2.5-second observation
pause between slides. Changing narration text invalidates the audio manifest.
Local narration currently requires Apple Silicon and the optional runtime.
