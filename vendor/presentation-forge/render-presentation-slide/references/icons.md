# Icon Catalog

Built-in icon catalog for use via `"icon_file": "<name>"` in `key_points`, `icon_grid`, `icon_flow`, and `explain_split` layouts.

**Bundled icons directory:** `.agents/skills/render-presentation-slide/icons/`
**Shared logos directory:** `.assets/logos/` (also resolved by `icon_file`)

To add a brand logo: drop an SVG in `.assets/logos/` (e.g. `aws.svg`) and reference it as `"icon_file": "aws"`. Good source: https://simpleicons.org.

---

## Bundled icons

| Icon name | Best for |
|---|---|
| `agent` | Agent, autonomous loop, agentic workflows |
| `ai-assitance` | AI chat, copilot assistance, suggestions |
| `block-arrow` | Flow, transition, direction, next step |
| `bug-defect` | Code review, bugs, defects, security issues |
| `build` | Build pipelines, CI/CD, compile, deploy |
| `cloud-connection` | Cloud agents, remote infra, SaaS, Azure |
| `coder` | VS Code, IDE, coding, implementation |
| `data-code-doc` | Code snippets, SDKs, APIs, data |
| `details` | Deep-dive, specs, technical details |
| `document` | Documents, reports, articles, files |
| `human` | Individual user, developer, person |
| `human-explore` | Research, discovery, browsing |
| `human-hierarchy` | Org structure, multi-agent orchestration |
| `human-idea` | Key insight, concept, idea, understanding |
| `human-relation` | Collaboration, partnership, integration |
| `improvment` | Improvement, upgrade, optimisation |
| `llm` | Language models, reasoning, inference |
| `logic` | Workflows, engine, runtime, protocol |
| `meeting` | Review, demo, presentation, discussion |
| `metric` | Stats, KPIs, counts, scale, numbers |
| `performance` | Speed, efficiency, benchmark |
| `progression` | Step-by-step, phases, roadmap, journey |
| `relation` | Connections, dependencies, interop |
| `success` | Outcomes, results, achievement, impact |
| `support` | Support, service, enablement |
| `terminal` | CLI, TUI, shell, gh copilot, bash |
| `todo-list` | Backlog, tasks, checklists, action items |
| `users` | Team, group, organisation, people |
| `world` | Platform overview, ecosystem, landscape |

---

## Background watermark — auto-selection

Background icon watermarks are automatically assigned to every slide at render time based on keyword scoring of the slide content.

**Auto-selection rules:**
- If `"icon"` is present in a slide → use it (explicit override)
- Otherwise → score all icons against the slide's title + content via keyword match → highest score wins
- Tie / no match → use the layout default (`stats` → `metric`, `quote` → `human-idea`, `step_by_step` → `progression`, etc.)
- `icon_grid`, `icon_flow`, `diagram`, `person_grid` → no watermark (already visual)
- Override opacity per slide: `"icon_opacity": 0.05` (very subtle) to `0.12` (visible)

**When writing slide JSON**, do NOT manually set `"icon"` unless you want to override. The renderer handles it.
**Exception:** Set `"icon": null` to explicitly suppress the watermark on a specific slide.

## Team monthly brand catalogue

These names now work in HTML and PowerPoint `icon_file` fields:
`brand-kiro`, `brand-github`, `brand-cognition`, `brand-claude`, `brand-aws`,
`brand-cursor`, plus the wide vector `custom-wordmark`.

The six marks were extracted from the user-supplied monthly presentation.
`icons/brands/catalog.json` records media entries, original dimensions and hashes.
Marks identify products; they are not interchangeable concept icons. Retain their
colours and proportions. The PNG marks have white backing for all four themes.
GitHub's source is only 32 pixels; use its small badge at at most 48 pixels.
Do not present these as higher resolution or newly verified vendor logos.
Existing concept glyphs remain available, with theme tinting. For authored scenes,
use an `image` element with `icon_file: "brand-kiro"` and square geometry instead
of copying a data URI. A scene image accepts either `src` or `icon_file`.
