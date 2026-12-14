---
name: create-concept-card
description: Create a graphical concept card from a repository, documentation, files, or a pasted brief. Use for capability overviews, onboarding flows, support modes, member handoffs, or decisions. Deliver both a standalone SVG and editable Mermaid by default.
---

# Create a concept card

**Default deliverables:** generate a graphical SVG and a matching Mermaid (.mmd) source for every card. Return both files. Use the user's language. For planning and interpreting sources, recommend **GPT Luna with High reasoning or stronger**, where available. Treat this as a preference. Rendering works offline with Python 3 and its standard library.

## Collect the brief

Use details already given. Ask for the missing items together, in plain language:

1. Where is the source information? Accept local folders, files, a repository URL and optional revision, or pasted text.
2. What should the graphic **show**? Ask which actors, inputs, outputs, handoffs, decisions, or alternatives the reader should see.
3. What should the card **tell** the reader? Ask for the audience and the one point they should remember.

Use a supplied maturity label exactly, including experimental, pre-POC or POC. Omit status when unspecified. If the source is inaccessible, request an excerpt or a readable path. If the user already gave a usable description, proceed using it and identify it as the source.

## Translate evidence into a diagram

Read the relevant source material. For implementation claims, inspect the configuration, workflow or code that decides the behavior. Keep the source location and revision or section. Distinguish intended behavior, measured behavior, and illustrative examples. Give a nearby reference workflow its own attribution rather than presenting its people or steps as the target project's verified roster.

Write a title and one sentence that conveys the takeaway. Choose the visible structure from the brief: sequence for ordered work, branches for alternate routes or output formats, and convergence for multiple inputs. Label nodes with short actions and the actual actor or deliverable. For decisions, name each outcome on its destination node. Include concrete thresholds or exceptions when they change the outcome. Prefer two short lines and a meaningful arrow to a paragraph. Keep the source suitable for the intended audience (use a document name or relative path when a full local path is private).

## Produce both files

Place a JSON brief in the working directory using the structure in `assets/example.json`. Each inner list in `rows` is one horizontal rank of one to three nodes. Use unique alphanumeric IDs starting with a letter. Connect nodes in adjacent rows with ordered pairs in `edges`. Order branches to minimize crossing. The optional `status` appears in the header. Each entry in `sources` is a short human-readable reference.

From the skill folder run:

    python3 scripts/render_card.py /path/to/brief.json /path/to/output/card-name

This writes `card-name.svg` and `card-name.mmd`. The two files share the same nodes, edges, takeaway and maturity. To use outside a skill runner, open this instruction file in any assistant and run the same command locally. No account or API key is required by the renderer.

For swimlanes, cycles or layouts beyond the bundled renderer, author a standalone SVG and equivalent Mermaid directly. Keep live decision paths, retries, and actors visible in both. If command execution is unavailable, supply complete SVG and Mermaid in two labeled code blocks suitable for saving.

Before delivery, open the rendered SVG when possible or inspect its geometry and parse its XML. Check that the diagram answers the requested takeaway, every arrow leads to the correct actor or outcome, text fits, and the Mermaid preserves the same relationships. Hand back the actual files and identify any consequential source gap briefly.
