# Visual storyboarding and authored compositions

A catalogue is a starting point. Choose a visual relationship before a layout name.
The `scene` layout is an open composition: text, boundaries, nodes, ellipses and
connectors can be arranged for the subject. It is shared by HTML and editable PPTX.
It accepts no executable markup or JavaScript.

## Before authoring

Write `storyboard.json` with one entry per slide: `message`, `relationship`,
`composition`, `focus`, and `adjacent_contrast`. Preserve requested slide counts.
A relationship might be containment, sequence, dependency, comparison, ownership,
feedback, scale, a decision or a single statement. Select the layout afterwards.
Do not rotate layout names or add shapes simply to satisfy a quota.

Review the deck as a sequence of silhouettes. A compact statement can lead to a
large architecture map, then a focused example, then a quiet conclusion. Vary
scale, alignment, emphasis and density with purpose. A consistent palette and
repeated logical objects provide continuity. Do not repeat the same boxed grid
under different names. Do not add agenda or divider slides unless they help.

For architecture, show boundaries, labelled relationships and ownership. Put
labels close to their objects. A set of icons without relationships is not an
architecture diagram. Preserve useful whitespace; do not add decoration to fill it.

Use motion to explain a change or follow a dependency. No perpetual animation,
random entrance effects or automatic diagram playback. Support reduced motion,
keyboard operation and a complete static/print view. Keep qualifications visible;
never turn a proposed benefit into a measured finding.

## Scene contract

Coordinates are pixels on a 1280 x 720 stage. The stage scales as one composition.
Reserve y=654..720 for the explanation controls if `beats` are present.

```json
{
  "layout": "scene",
  "title": "Where context goes",
  "surface": "light",
  "composition": "ownership-boundary",
  "elements": [
    {"id":"title","kind":"text","x":64,"y":48,"w":1100,"h":60,"text":"Where context goes","font_size":44,"bold":true},
    {"id":"local","kind":"node","x":100,"y":230,"w":340,"h":120,"text":"Local execution","font_size":30,"fill":"surface","stroke":"line"},
    {"id":"model","kind":"node","x":790,"y":230,"w":340,"h":120,"text":"External model","font_size":30,"fill":"surface","stroke":"line"},
    {"id":"request","kind":"edge","from":"local","to":"model","color":"accent"},
    {"id":"caption","kind":"text","x":490,"y":240,"w":240,"h":60,"text":"Selected context","font_size":24}
  ],
  "beats": [
    {"label":"Complete relationship","focus":[]},
    {"label":"Inspect the transmission","focus":["local","request","caption","model"]}
  ]
}
```

`surface`: dark, light or accent, coordinated with the Custom identity.
`kind`: text, rect, ellipse, node or edge. Each element has a stable unique `id`.
Non-edges require `x,y,w,h`. Text uses `text,font_size,bold,align,color`.
Nodes add `padding` and a fill. Shapes accept `fill,stroke,stroke_width,radius`.
Edges reference `from,to` and optional `from_side,to_side` (left/right/top/bottom).
Use separate text elements to label connections, without covering the line.
An optional `continuity` identifier explicitly matches the same logical object on adjacent scenes. HTML moves that object once over 600 ms; it does not animate unrelated matching words or IDs. Reduced-motion preference disables this transition. Use `description` for a native SVG tooltip. All user text is escaped.

Colour tokens: bg, ink, muted, accent, accent2, surface, line, paper, navy,
signal and none (transparent fill/stroke). Use ink on surface and navy on paper.
Do not make labels low contrast to communicate state.

`beats` are optional presenter-controlled explanation steps. Each has `label`
and a `focus` list of element IDs. An empty focus shows the whole diagram.
Arrow keys visit steps before changing slide. Buttons provide previous/next and
a complete-diagram overview. Details are never dependent on hover alone.
HTML preserves readable context while changing emphasis. Focused connections trace once, rather than looping. Print and PowerPoint show all
objects. PowerPoint objects remain individually editable; HTML interaction is
not claimed to be PowerPoint animation. Supporting prose belongs in `notes`.

## Inspection, not promises

Run `tools/deck_audit.py deck.json -o design-audit.json`. It detects structural
runs, dominance and dense copy; it does not certify quality. Explain deliberate
repetition in the storyboard. Review every rendered slide and a contact sheet,
then test actual controls and inspect PowerPoint exports. Check the audience's
meaning survives the redesign, not just that every bounding box fits.

Design references: [Slide:ology public overview](https://www.duarte.com/resources/books/slideology/),
[Harvard Catalyst](https://catalyst.harvard.edu/writing-communication-center/visualize-science/slides/),
[assertion-evidence](https://www.assertion-evidence.org/), and
[reveal.js object continuity](https://revealjs.com/auto-animate/).
Use their principles, not copies of protected book pages or deck artwork.

## Optional visual identity and artwork

A scene may specify `font` (`Arial` or `Aptos`) and `palette`, mapping
existing semantic colour tokens to six-digit hex colours. Keep colour meanings
consistent across the deck. Do not change geometry merely to vary a template.
Aptos is optional and is not embedded; HTML falls back to Arial.

An `image` element has the same `x,y,w,h` geometry and an embedded PNG/JPEG
`src` data URI. Preserve its aspect ratio, or crop it before embedding. Include
`description` and record the reference source. Use pictures for artwork and
logos, not for diagrams that should remain editable. Images are embedded in
HTML and PPTX; no network image lookup occurs during playback.

HTML also has a readable static mode when a host blocks scripts. Open the HTML
in a normal browser for navigation, explanation controls and object motion.

HTML scene colours follow the presenter's four-mode theme button. Custom
restores each scene's authored palette; Dark, Light and High Contrast remap
semantic roles across the background, text, shapes and connectors. Use
`on_accent` for text on an accent-coloured shape, so High Contrast can use black
labels on yellow shapes. Artwork and logos retain their original image colours.
