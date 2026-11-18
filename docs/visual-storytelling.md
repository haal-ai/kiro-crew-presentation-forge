# Visual storytelling improvement

Status: proof of concept. The versioned renderer now ships under `vendor/`; generated
state and Python environments remain under `data/`.

The Agent Commanders baseline uses nine layout names across twelve slides, but repeatedly presents a small centred composition on the same dark background. Layout diversity is not the same as visual diversity. Several PowerPoint layouts also collapse to generic flows or bullets. Existing instructions conflict: diagram-first guidance coexists with list defaults, mandatory agenda/section slides and a rule to fill all space.

The change introduces a shared editable scene model for HTML and PowerPoint, content-based composition planning, and a diagnostic audit. HTML can focus successive parts of a diagram with explicit controls. PowerPoint preserves the full explanation as editable objects. Existing layouts remain available.

## Design references

- [Duarte, Slide:ology](https://www.duarte.com/resources/books/slideology/): translating an idea into an informative graphic. Public overview consulted, not the full copyrighted book.
- [Harvard Catalyst, slide design](https://catalyst.harvard.edu/writing-communication-center/visualize-science/slides/): concise messages supported by visual evidence, readable labels and restrained effects.
- [Penn State, assertion-evidence](https://www.assertion-evidence.org/): choose the message before the supporting visual.
- [reveal.js, Auto-Animate](https://revealjs.com/auto-animate/): retain related objects while explaining a change; the implementation here does not add reveal.js as a dependency.

These are design references, not evidence of measured improvement in audience comprehension for this implementation. No third-party deck or book artwork is copied.

## Acceptance

- Preserve the original demo and all existing layouts.
- Create a visibly different twelve-slide Agent Commanders example, with the same factual limits.
- Validate HTML navigation, focus controls, reduced motion, print and text fit.
- Export editable PowerPoint objects and verify the package and object bounds.
- Keep deployment and installation separate from branch validation.

## Validation on the example

- 33 focused regression checks pass: scene validation, escaped content, schema,
  notes, native PowerPoint, connected endpoints, pipeline prompts and portable resources.
- Twelve HTML slides checked offline, with no clipped text or browser errors.
  Explanation buttons, keyboard navigation, notes, a smaller viewport, print
  controls, a bounded shared-object transition and reduced motion were exercised.
- The PowerPoint has twelve slides, 142 editable text objects and 24 native
  connectors, with no raster media or objects outside the stage. It was rendered
  through LibreOffice for visual review, not opened in Microsoft PowerPoint.
- The audit flags the related spatial-diagram sequence on slides 8 to 10. Manual
  review retained the distinct feedback loop, bridge and ownership map. Neither
  warning counts nor layout counts are measures of presentation effectiveness.

## Adoption boundary

Earlier source-branch demos did not exercise app installation. Existing
installations preserve their `data/` directory on updates; the versioned renderer
now lives outside that directory so normal updates replace it without replacing
the local Python environments. The old renderer in preserved `data/` is ignored.

## Team monthly reference and restricted previews

The user supplied `Monthly_GenAI_2026_11_06.pptx` as a visual reference. Its
26 source slides mix Custom and Office themes. We retained the useful visual
vocabulary: navy `#000835`, blue `#3A8BFF`, purple `#B650FF`, pale blue
`#C5D5F9`, restrained tool marks and a photographic
cover band. We did not copy its dense technical tables or replace the approved
Agent Commanders compositions. The new `team_style.py` produces a separate
variant and records the exact media entries and hashes used. Reference artwork
and logos are not bundled into this source repository. The reference file is
unchanged. The reference uses Aptos. The comparison uses Arial because
LibreOffice substituted a serif font for Aptos despite a local font
installation. Fonts are not embedded.

Scenes now accept optional semantic palette overrides, font selection and
embedded PNG/JPEG images. Text, shapes and connectors remain editable in PPTX;
only artwork and logos are raster pictures. Images cannot load remote URLs.
Use the same width/height ratio in both exports; crop source images before
embedding when a cover band needs a different ratio.

The dashboard HTML file viewer uses `iframe sandbox=""`, which blocks scripts.
Previously all slides started transparent until JavaScript selected a slide.
HTML now starts as a readable, scrolling static deck. Successful initialization
opts into the interactive presentation. This preserves the viewer security
policy; no Kiro Crew change is required. Interactive controls require opening
the HTML in a browser outside the script-free file preview.

Validation: 40 focused tests pass, including the dashboard-equivalent script-free
iframe and normal browser navigation. All 12 team-style HTML slides were checked
offline: no clipped text or browser errors. LibreOffice rendered all 12 PPTX
slides for inspection. This does not establish Microsoft PowerPoint rendering
or measurable audience impact. The source changes are still a proof of concept,
not installed into the running application.

### Theme-switching regression

Scene paints previously embedded RGB literals, so the existing theme button
changed the surrounding controls while the composition stayed fixed. HTML now
uses semantic CSS variables for SVG fills, strokes, labels and scene surfaces.
Custom restores the authored colours; Dark, Light and High Contrast override
those roles. Number labels use `on_accent` to retain contrast in each mode.
PPTX continues exporting the selected authored palette as native RGB shapes.
A browser regression clicks the real theme button through all four modes and
checks actual computed paints and restoration of the original palette.


## Reusable icons and local deck narration

Six product marks and the vector Custom wordmark were extracted from the supplied
monthly deck into `icons/brands/`. Their catalogue records original entry names,
source hashes and dimensions. Brand marks retain their colours and square aspect
ratios, with a white backing so black logos remain readable across themes. GitHub
has a 32-pixel source and stays a small badge. Existing concept glyphs remain
available. HTML, native PowerPoint layouts and authored scenes can resolve the
new names without needing the monthly deck at render time.

The branch connects the existing optional MLX runtime to narrated decks through
`scripts/narrate_deck.py` and a verified local audio manifest. It generates Heart
and Michael using cached Chatterbox multilingual v3, expression 0.8 and guidance
0.3. Audio is generated locally, without tempo, pitch or denoise effects. The HTML
includes both voices and a visible picker, including at 700 pixels wide. Changing
voice stops the old clip. The chosen initial voice is reusable by existing PPTX
and video exporters. PowerPoint gets one voice per exported deck, not a picker.
The source app's deck settings now offer both local voices and the existing
optional runtime setup control. Re-voice keeps its separate online voice path.

Validation on Agent Commanders:
- 65 source regression tests passed. The final visible-picker adjustment also
  passed the two local playback regressions, and UI syntax checks passed.
- All 24 real clips (12 slides in each voice) played in offline Chrome without
  browser-voice fallback or page errors. Voice selection, stop and subtitles worked.
- The cached local Whisper checker matched at least 93.8% of script words on
  each clip. It tries greedy recognition first and retries mismatches once with
  Whisper's standard repetition recovery; all attempts remain in its report.
  This is a wording consistency check, not a voice-quality or pronunciation score.
- Heart and Michael PowerPoint exports each contain 12 MP3 tracks; all 24 tracks
  decoded through FFmpeg. Actual Microsoft PowerPoint audio playback was not
  exercised. The extracted-icon PowerPoint was visually rendered with LibreOffice.
- The installed app, gateway and Kiro Crew core are unchanged. Source-app intake
  changes have not been demonstrated through an installed background authoring job.

The local narrated deck remains a branch proof of concept. Use the HTML in a normal
browser for audio: the dashboard's script-free file viewer only supports static
slides. The sample's `team_style.py --narration-manifest ... --voice heart|michael`
reproduces both the HTML and narrated PPTX once the local audio has been generated.

Final Chrome review found a separate repaint defect: showing the narrator dock
could drop SVG foreignObject text from the painted frame while its DOM geometry
remained correct. Giving each HTML label its own paint layer fixes it. A visual
regression compares the rendered text region before and after dock hover; it
passes together with theme switching and script-free preview checks.
