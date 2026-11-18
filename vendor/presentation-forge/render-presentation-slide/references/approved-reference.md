# Approved references and free compositions

Determine whether the brief asks for exact playback of an approved presentation,
or a new presentation inspired by its quality. These are different operations.

## Preserve an approved deck

Keep its slide order, slide count, text, notes, artwork, typography and qualifiers.
Never replace its narrative with a generated outline or pick alternative layouts.
Record hidden slides and agree their inclusion; do not silently drop optional
material. Notes are the narration script unless the user requests a rewrite.
Use a companion document only to resolve a specific ambiguity.

`scripts/import_pptx_reference.py` extracts the original notes and order without
modifying the PPTX. The rendering command accepts the PowerPoint directly and
uses a local renderer to create internal slide frames, including hidden slides.
It resolves inherited theme fonts in a disposable render copy. The original
source and narrated PPTX retain their original objects and font inheritance.
Check the rendered typography and layout. Local rendering is not proof of a
pixel-identical native PowerPoint result. Do not require the user to provide an
intermediate export. An existing native export may optionally be supplied.

Generate local narration with `scripts/narrate_deck.py`, voice Michael or Heart,
expression 0.8 and guidance 0.3. Long notes are split at paragraph/sentence
boundaries for bounded synthesis. Their spoken words remain in the original order.
Completed clips and paragraphs are reusable after interruption.

`scripts/render_reference_deck.py SOURCE.pptx --audio-manifest
narration/narration.json --output OUTPUT --voice michael --video --tmp-dir SCRATCH`
creates narrated HTML, a native-object PPTX copy with audio, and the video.
Use the render environment for this command, the optional MLX environment for
speech generation, and a session scratch directory for video intermediates.

HTML/video reference playback uses exported source frames. This preserves visual
appearance, but the frames are not editable HTML diagrams. The original native
objects remain in the PPTX. The theme selector is hidden in reference playback;
silently offering recolouring of fixed frames would be misleading. Existing free
compositions keep all four themes, editable geometry and explanation steps.

Verify every HTML frame against its corresponding exported image, not just its
text or bounding boxes. Check source notes against the narration manifest, audio
playback, video slide boundaries, audio duration and the unmodified source hash.

## Learn from the Agent Commander open-stack reference

This user-approved 18-slide reference demonstrates useful design relationships:

- A split comparison explains separate execution paths versus a shared harness.
- A many-to-many architecture map explains choice across vendors.
- A three-layer diagram separates surfaces, harnesses and service relationships.
- A workspace boundary groups sessions, applications, crews and persistent work.
- Coverage bars give quantified evidence with visible qualifications.
- An application catalogue supports a deliberately dense overview.

Use these relationships as design vocabulary, not a mandatory sequence of fixed
templates. Give architecture diagrams labelled boundaries and meaningful links.
Keep headings, secondary descriptions, role colours and evidence footers at
consistent levels. Dense evidence slides can coexist with sparse statements and
large diagrams. Maintain the requested substance when improving the composition.

For new work, author fresh `scene` arrangements or select catalogue layouts by
their explanatory value. Native PPTX text, shapes and connectors remain editable;
HTML may add controlled explanatory motion and interaction. A beautiful reference
does not justify imposing its exact geometry on every new subject.
