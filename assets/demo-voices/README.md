# Voice references

Chatterbox uses these short clips as reference voices. The names are reference names, not native Chatterbox speaker presets. `voices.json` lists them with their default settings.

## Synthetic voices (no real person)

Generated locally with Kokoro-82M. They contain no recordings of a real person.

| File | Kokoro voice | Settings |
|---|---|---|
| `heart.wav` | `af_heart` (speed 1.1) | expression 0.8, cfg 0.3 |
| `michael.wav` | `am_michael` (speed 1.1) | expression 0.8, cfg 0.3 |
| `emma.wav` | `bf_emma` (speed 1.0) | expression 0.8, cfg 0.3 |
| `bella.wav` | `af_bella` (speed 1.0) | expression 0.8, cfg 0.3 |
| `george.wav` | `bm_george` (speed 1.0) | expression 0.8, cfg 0.3 |
| `eric.wav` | `am_eric` (speed 1.0) | expression 0.8, cfg 0.3 |

## Personal voices

Personal recordings are not bundled with this source. Users can add their own
voice through the app after confirming permission. Existing user recordings stay
in the private app workspace. An optional deployment-owned voice catalogue can
also be configured outside Git; see `docs/configuration.md`.

## Licences

Kokoro-82M is published under Apache-2.0: https://huggingface.co/hexgrad/Kokoro-82M. Chatterbox Multilingual V3 is published under MIT: https://github.com/resemble-ai/chatterbox. Model weights are cached separately and are not bundled here.
