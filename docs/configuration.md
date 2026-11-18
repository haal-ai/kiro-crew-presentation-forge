# Configuration, credentials, and private assets

Presentation Forge is a Kiro Crew app. Install it through the app manager. The source package contains the application, render tools, examples, tests, and six synthetic reference voices. Its license remains **Proprietary**. Preparing a neutral source tree does not grant a public redistribution license.

## Default setup

Use the app's documented **Prepare local voice and browser** action for the local rendering toolchain. The install/setup scripts can install packages and download model or browser assets. Run them through the normal approved flow. Do not run heavy render or model installation inside the gateway process.

Light is the default presentation theme. Dark and high-contrast themes remain available. The custom theme falls back to generic light when no private theme is configured. The default PowerPoint theme structure comes from the installed `python-pptx` dependency, rather than a company template.

Configure source repositories, application addresses, and output folders in each job. Use paths from the current machine. Keep credentials in the approved host or service credential store, not in a deck, repository URL, prompt, or source file. For applications that require login, use the dedicated normal sign-in browser flow.

## Keep account data private

Jobs, generated outputs, uploaded voices, browser profiles, and tool virtual environments belong in the app's runtime workspace or `data` directory. They are not source files. Source updates must preserve these resources. A repository cleanup must not delete a user's jobs, voice consent records, or credentials.

## Optional private branding

Keep licensed themes and company marks outside Git. The app and renderers can read optional configuration from `~/.config/kiro-crew/private-integrations.json`. Set `KIRO_CREW_PRIVATE_CONFIG` to use another private file.

A synthetic configuration is:

```json
{
  "presentation_forge": {
    "theme_file": "/path/to/private/presentation-theme.json",
    "theme_aliases": { "legacy-brand-name": "custom" },
    "voices_dir": "/path/to/private/voice-references"
  }
}
```

A theme file can contain `html`, `pptx`, and `slots` palette dictionaries, an Office theme XML string in `xml`, and an SVG string in `wordmark_svg`. These are administrator-controlled local assets. Configure only assets that the deployment is permitted to use. Never add the real private theme file or its archive to the source repository.

The HTML palette can include `css_overrides`. The native PowerPoint renderer uses the configured XML structure and color slots. Existing explicit `--theme-css` and `--theme-from` renderer options remain available for a one-off private export.

Select **custom** to apply the private theme. A private alias can translate an older saved theme name to `custom` without placing that name in the shared code or schema. Review saved decks and automation settings during migration. An old private theme name must be mapped in private configuration before it is reused.

Shared theme defaults are chosen for portability. Licensed company branding requires the private configuration and assets; renaming a company theme is not a licensing review.

## Personal voice references

The source includes only the documented synthetic references. Personal recordings stay private. Users can record or upload their own voice through the app after confirming permission.

An optional deployment voice directory contains `voices.json` and its referenced audio files. Its catalogue uses the same voice metadata fields as the synthetic catalogue. Private voice IDs and names remain in that private file. This lets an existing installation preserve approved private voices without copying recordings into the shared source. Keep consent and license records with those assets.

A private voice directory is read only. Invalid references or missing configured audio produce a clear error. They are not silently replaced with a different speaker.

## Development checks and packaging

Use the existing renderer Python environment for `pytest -q tests`, and run `node --test tests/*.mjs` for JavaScript checks. Rendering tests use temporary fixtures. Do not exercise live inference, downloads, application login, or production recording as part of an isolated test run.

Before a snapshot is published, inspect filenames, text, SVG metadata, raster screenshots, audio, and archive contents. A text scan cannot detect a name printed inside a screenshot or identify a recorded voice. Keep real user screenshots and recordings in private storage. The illustrative diagrams in the examples contain no production data.
