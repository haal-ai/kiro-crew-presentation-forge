#!/usr/bin/env python3
"""Convert Markdown files to styled PDF using python-markdown + Playwright.

Usage:
    python src/md_to_pdf.py README.md                     # → README.pdf next to source
    python src/md_to_pdf.py docs/spec.md -o out/spec.pdf  # explicit output
    python src/md_to_pdf.py docs/*.md                     # batch mode
    python src/md_to_pdf.py docs/spec.md --theme dark      # dark theme
"""

import argparse
import asyncio
import re
import sys
from pathlib import Path

import markdown
from playwright.async_api import async_playwright

# ── Themes ──────────────────────────────────────────────────────────────
THEMES = {
    "light": {
        "bg": "#ffffff", "fg": "#1a1a1a", "muted": "#555",
        "accent": "#0078d4", "accent_light": "#e8f0fe",
        "border": "#e0e0e0", "code_bg": "#f6f8fa", "code_border": "#e1e4e8",
        "table_header_bg": "#f0f4f8", "table_stripe": "#fafbfc",
        "blockquote_border": "#0078d4", "blockquote_bg": "#f0f6ff",
    },
    "dark": {
        "bg": "#1e1e2e", "fg": "#cdd6f4", "muted": "#a6adc8",
        "accent": "#89b4fa", "accent_light": "#313244",
        "border": "#45475a", "code_bg": "#181825", "code_border": "#313244",
        "table_header_bg": "#313244", "table_stripe": "#1e1e2e",
        "blockquote_border": "#89b4fa", "blockquote_bg": "#181825",
    },
    "warm": {
        "bg": "#fffbf0", "fg": "#2d2006", "muted": "#6b5b3a",
        "accent": "#e65100", "accent_light": "#fff3e0",
        "border": "#e0d4b8", "code_bg": "#fef9ef", "code_border": "#e0d4b8",
        "table_header_bg": "#fff3e0", "table_stripe": "#fffbf5",
        "blockquote_border": "#e65100", "blockquote_bg": "#fff8f0",
    },
}


def _css(t: dict) -> str:
    return f"""
@page {{
  size: A4;
  margin: 25mm 20mm 25mm 20mm;
  @bottom-center {{
    content: counter(page);
    font-size: 9pt;
    color: {t["muted"]};
  }}
}}
* {{ box-sizing: border-box; }}
html {{ font-size: 11pt; }}
body {{
  font-family: 'Segoe UI', system-ui, -apple-system, sans-serif;
  color: {t["fg"]}; background: {t["bg"]};
  line-height: 1.65; max-width: 100%;
  margin: 0; padding: 0;
}}
h1 {{
  font-size: 24pt; font-weight: 700; color: {t["accent"]};
  margin: 0 0 8pt 0; padding-bottom: 6pt;
  border-bottom: 2px solid {t["accent"]};
}}
h2 {{
  font-size: 18pt; font-weight: 600; color: {t["accent"]};
  margin: 20pt 0 6pt 0; padding-bottom: 4pt;
  border-bottom: 1px solid {t["border"]};
}}
h3 {{ font-size: 14pt; font-weight: 600; margin: 16pt 0 4pt 0; }}
h4 {{ font-size: 12pt; font-weight: 600; margin: 12pt 0 4pt 0; }}
p {{ margin: 0 0 8pt 0; }}
a {{ color: {t["accent"]}; text-decoration: none; }}
a:hover {{ text-decoration: underline; }}

/* Lists */
ul, ol {{ margin: 0 0 8pt 0; padding-left: 22pt; }}
li {{ margin-bottom: 3pt; }}
li > ul, li > ol {{ margin-top: 2pt; margin-bottom: 2pt; }}

/* Code */
code {{
  font-family: 'Cascadia Code', 'Fira Code', 'Consolas', monospace;
  font-size: 9.5pt; padding: 1pt 4pt;
  background: {t["code_bg"]}; border: 1px solid {t["code_border"]};
  border-radius: 3pt;
}}
pre {{
  background: {t["code_bg"]}; border: 1px solid {t["code_border"]};
  border-radius: 6pt; padding: 12pt 14pt;
  overflow-x: auto; margin: 0 0 10pt 0;
  line-height: 1.45;
}}
pre code {{
  padding: 0; border: none; background: none;
  font-size: 9pt;
}}

/* Tables */
table {{
  width: 100%; border-collapse: collapse;
  margin: 0 0 12pt 0; font-size: 10pt;
}}
th {{
  background: {t["table_header_bg"]}; font-weight: 600;
  text-align: left; padding: 7pt 10pt;
  border: 1px solid {t["border"]};
}}
td {{
  padding: 6pt 10pt; border: 1px solid {t["border"]};
  vertical-align: top;
}}
tr:nth-child(even) td {{ background: {t["table_stripe"]}; }}

/* Blockquotes */
blockquote {{
  border-left: 4px solid {t["blockquote_border"]};
  background: {t["blockquote_bg"]};
  margin: 0 0 10pt 0; padding: 10pt 16pt;
  border-radius: 0 6pt 6pt 0;
  color: {t["muted"]};
}}
blockquote p {{ margin-bottom: 4pt; }}

/* Horizontal rules */
hr {{
  border: none; border-top: 1px solid {t["border"]};
  margin: 16pt 0;
}}

/* Images */
img {{
  max-width: 100%; height: auto;
  border-radius: 4pt; margin: 6pt 0;
}}

/* Checkboxes in task lists */
input[type="checkbox"] {{ margin-right: 6pt; }}

/* Print helpers */
h1, h2, h3, h4 {{ page-break-after: avoid; }}
pre, table, blockquote {{ page-break-inside: avoid; }}
"""


def md_to_html(md_text: str, theme: dict, title: str = "") -> str:
    """Convert markdown text to a full styled HTML document."""
    extensions = [
        "tables", "fenced_code", "codehilite", "toc",
        "nl2br", "sane_lists", "smarty",
    ]
    extension_configs = {
        "codehilite": {"css_class": "highlight", "guess_lang": False},
        "toc": {"permalink": False},
    }
    body = markdown.markdown(
        md_text, extensions=extensions,
        extension_configs=extension_configs
    )

    # Convert [ ] and [x] to checkboxes
    body = re.sub(
        r'<li>\s*\[ \]',
        '<li><input type="checkbox" disabled>',
        body
    )
    body = re.sub(
        r'<li>\s*\[x\]',
        '<li><input type="checkbox" checked disabled>',
        body, flags=re.IGNORECASE
    )

    display_title = title or "Document"
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{display_title}</title>
<style>{_css(theme)}</style>
</head>
<body>
{body}
</body>
</html>"""


async def html_to_pdf(html: str, output: Path) -> int:
    """Render HTML string to PDF via Playwright Chromium."""
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        page = await browser.new_page()
        await page.set_content(html, wait_until="networkidle")
        await page.pdf(
            path=str(output),
            format="A4",
            margin={"top": "25mm", "right": "20mm",
                    "bottom": "25mm", "left": "20mm"},
            print_background=True,
            display_header_footer=True,
            header_template='<span></span>',
            footer_template=(
                '<div style="width:100%;text-align:center;font-size:9px;'
                'color:#999;font-family:sans-serif;">'
                '<span class="pageNumber"></span> / '
                '<span class="totalPages"></span></div>'
            ),
        )
        await browser.close()
    return output.stat().st_size


def convert(md_path: Path, out_path: Path | None, theme_name: str) -> Path:
    """Convert a single .md file to PDF. Returns the output path."""
    theme = THEMES.get(theme_name, THEMES["light"])
    md_text = md_path.read_text(encoding="utf-8")
    title = md_path.stem.replace("-", " ").replace("_", " ").title()
    html = md_to_html(md_text, theme, title)

    if out_path is None:
        out_path = md_path.with_suffix(".pdf")

    size = asyncio.run(html_to_pdf(html, out_path))
    return out_path, size


def main():
    ap = argparse.ArgumentParser(
        description="Convert Markdown → styled PDF (python-markdown + Playwright)")
    ap.add_argument("files", nargs="+", help="One or more .md files")
    ap.add_argument("-o", "--out", help="Output PDF path (single file only)")
    ap.add_argument("--theme", choices=list(THEMES), default="light",
                    help="Color theme (default: light)")
    args = ap.parse_args()

    paths = [Path(f) for f in args.files]
    for p in paths:
        if not p.exists():
            print(f"  Error: {p} not found", file=sys.stderr)
            sys.exit(1)

    if args.out and len(paths) > 1:
        print("  Error: -o/--out only works with a single input file",
              file=sys.stderr)
        sys.exit(1)

    print(f"MD → PDF  (theme: {args.theme})")
    for p in paths:
        out = Path(args.out) if args.out else None
        result, size = convert(p, out, args.theme)
        print(f"  {p}  →  {result}  ({size:,} bytes)")


if __name__ == "__main__":
    main()
