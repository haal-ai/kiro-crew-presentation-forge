# Shared Logos

SVG (preferred) or PNG files for company/product logos used in presentations.

**Filename = the key used in any slide JSON.**

Example: `aws.svg` → `"icon_file": "aws"` in any slide layout that supports `icon_file`.

## Good sources

- https://simpleicons.org — brand SVGs, free, MIT-like license
- https://worldvectorlogo.com — broader coverage

## Priority

The renderer loads icons in this order (later wins):
1. Skill built-in icons (`tools/../icons/`)
2. **This folder** (`.assets/logos/`)
3. Project-local `icons/` folder next to the JSON
4. `--icons` flag overrides all

Put brand logos here; put deck-specific overrides next to their JSON.
