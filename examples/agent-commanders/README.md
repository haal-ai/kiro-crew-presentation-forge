# Agent Commanders: visual composition example

Twelve slides explain the same category and preserve the draft paper's scope and
qualifications. `before.json` is the previous catalogue-based source. `compose.py`
authors the new subject-specific arrangements using the shared scene renderer;
`deck.json` and `storyboard.json` are its reproducible output.

The sequence uses an asymmetric cover, a responsibility diagram, a layered map,
a worked example, parallel coordination lanes, a typographic distinction, a
close-up artifact, a feedback loop, an integration bridge, ownership boundaries,
a statement with conditions, and a decision framework. The design references
and rationale are in `docs/visual-storytelling.md` at the repository root.

Use the existing Forge virtual environment to run `render.py --output <folder>`.
It invokes this branch's renderers, not the installed renderers. No narration is
produced. `verify_html.py <folder>/deck.html --output <review-folder>` checks the
rendered example with installed Chrome and writes screenshots and a report.

The audit intentionally remains advisory. It classifies slides 8 through 10 as
related spatial diagrams. Their circle, bridge and ownership boundary serve
separate explanations and were retained after visual review. The audit does not
rate aesthetics or prove that the new deck is more effective with an audience.

HTML has four slides with explanation controls. Arrow keys step through the
explanation before navigating onward; Overview shows the whole diagram. An
explicit shared-person transition connects slides 2 and 3. PowerPoint shows the
full diagram and its notes, with editable text, shapes and attached connectors.

### Team monthly visual reference

`team_style.py --reference /absolute/path/to/monthly.pptx --output /absolute/path/to/output`
creates a separate variant using the user-supplied monthly deck. Run it with the
same Python environment as `render.py`. The reference is an explicit input;
its artwork and logos are not checked into this repository. The output includes
`reference-provenance.json`. This currently targets that specific reference's
media entries, not an automatic arbitrary-template importer.

The variant preserves the approved story and composition sequence. It adds
navy/blue/purple styling, stable Arial type, a cover image band and
small supporting tool logos. HTML remains readable in script-free file previews;
interactive presentation controls require opening the file in a browser.


### Local narration review

The checked-in `narration.json` is the spoken script, not generated audio. After
creating the team-style deck, run `scripts/narrate_deck.py` in the existing local
MLX runtime with `--voice both --expression 0.8`. Pass its output manifest to
`team_style.py --narration-manifest /absolute/path/to/narration/narration.json
--voice heart` (or `michael`). The HTML offers both voices; PPTX embeds the chosen
initial voice. No model downloads are attempted by the narration script.
See `references/local-narration.md` for runtime and verification requirements.
