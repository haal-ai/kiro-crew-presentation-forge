"""
render_page.py — Render + optionally rewrite a page.md into clean Markdown
---------------------------------------------------------------------------
Pass 1 (always): resolve image placeholders, embed images, add AI captions,
                 classify page_type and stamp it into frontmatter.
Pass 2 (--rewrite): LLM reformats the result into clean, readable Markdown.
                    Skips automatically for dashboard/kpi pages.

Usage:
    python src/render_page.py <page_id_or_folder>            # captions + classify
    python src/render_page.py <page_id_or_folder> --rewrite  # + LLM reformat
    python src/render_page.py <page_id_or_folder> --rewrite --force  # override type guard
"""

import json
import re
import sys
from pathlib import Path

OUTPUT_DIR = Path(__file__).parent.parent / "confluence_md_output"

# Page types
TYPE_DOCUMENTATION = "documentation"   # how-to, FAQ, guide — good rewrite candidate
TYPE_DASHBOARD     = "dashboard"       # KPI/metrics page dominated by charts
TYPE_MEETING       = "meeting"         # meeting notes
TYPE_REFERENCE     = "reference"       # tables, lists, reference data
TYPE_UNKNOWN       = "unknown"

REWRITE_SKIP_TYPES = {TYPE_DASHBOARD, TYPE_MEETING}

REWRITE_SYSTEM = """You are a technical documentation editor.
You receive a Markdown page extracted from Confluence that may have:
- Awkward or missing punctuation
- Run-on sentences or fragments
- Redundant headers or empty sections
- Tables with garbled cell content
- Broken or missing links (leave as-is, do not invent URLs)
- Image captions that are raw filenames

Your job:
1. Reformat into clean, well-structured Markdown
2. Fix grammar and readability — light touch, preserve all facts
3. Keep ALL image embeds exactly as-is: ![alt](path) lines must not change
4. Keep ALL italic captions (*...*) directly under images exactly as-is
5. Keep ALL Mermaid and PlantUML blocks exactly as-is
6. Keep the YAML frontmatter block exactly as-is
7. Do NOT add information that isn't in the source
8. Do NOT remove sections, even if they look empty — just clean them up
9. Output ONLY the final Markdown, no commentary
"""


def classify_page_type(content: str, analysis: dict) -> str:
    """
    Heuristic page type classifier — no LLM needed.

    Signals for dashboard/KPI:
      - High image count with mostly chart/screenshot types
      - Thin text: many empty table cells, low word density
      - Title keywords: KPI, metrics, dashboard, report, monthly, quarterly

    Signals for meeting:
      - Title keywords: meeting, minutes, standup, retrospective, sync

    Everything else defaults to documentation.
    """
    # --- frontmatter title ---
    title_m = re.search(r'^title:\s*"(.+)"', content, re.MULTILINE)
    title = title_m.group(1).lower() if title_m else ""

    # meeting keywords
    meeting_kw = ("meeting", "minutes", "standup", "stand-up", "retrospective",
                  "retro", " sync", "weekly sync", "monthly sync")
    if any(kw in title for kw in meeting_kw):
        return TYPE_MEETING

    # dashboard keywords in title
    dashboard_title_kw = ("kpi", "metric", "dashboard", "report", "monthly",
                          "quarterly", "weekly report", "news for", "status")
    title_is_dashboard = any(kw in title for kw in dashboard_title_kw)

    # --- image analysis ---
    n_images = len(analysis)
    if n_images > 0:
        # Only pure charts (not screenshots) are strong dashboard signals
        chart_count = sum(1 for v in analysis.values() if v.get("image_type") == "chart")
        screenshot_count = sum(1 for v in analysis.values() if v.get("image_type") == "screenshot")
        chart_ratio = chart_count / n_images
        # Screenshots in how-to pages are fine; charts in KPI pages are the signal
        chart_only_ratio = chart_count / n_images
    else:
        chart_ratio = chart_only_ratio = 0.0
        chart_count = screenshot_count = 0

    # --- text density ---
    # Strip frontmatter and count words vs empty table cells
    body = re.sub(r'^---.*?---\s*', '', content, flags=re.DOTALL)
    words = len(re.findall(r'\b\w+\b', body))
    empty_cells = len(re.findall(r'\|\s*\|', body))  # |  | pattern
    sections = len(re.findall(r'^#{1,3} ', body, re.MULTILINE)) or 1
    words_per_section = words / sections

    is_dashboard = (
        # Many charts = definitely a dashboard
        (n_images >= 10 and chart_only_ratio >= 0.6)
        # Title signals + moderate charts
        or (title_is_dashboard and n_images >= 5 and chart_only_ratio >= 0.4)
        # Lots of empty table cells + charts (KPI tables with image cells)
        or (empty_cells >= 10 and chart_count >= 5)
    )

    if is_dashboard:
        return TYPE_DASHBOARD

    # reference: mostly tables, low prose
    table_rows = len(re.findall(r'^\|', body, re.MULTILINE))
    if table_rows > 20 and words_per_section < 30:
        return TYPE_REFERENCE

    return TYPE_DOCUMENTATION


def stamp_page_type(content: str, page_type: str) -> str:
    """Insert or update page_type in YAML frontmatter."""
    if re.search(r'^page_type:', content, re.MULTILINE):
        return re.sub(r'^page_type:.*$', f'page_type: {page_type}', content, flags=re.MULTILINE)
    # Insert before closing ---
    return re.sub(r'^(---\s*\n)', r'\1', content, count=1).replace(
        '\n---\n', f'\npage_type: {page_type}\n---\n', 1
    )


def find_page_dir(arg: str) -> Path:
    p = Path(arg)
    if p.is_dir():
        return p
    # Search root output dir and all space subfolders (e.g. confluence_md_output/GHC/)
    search_dirs = [OUTPUT_DIR] + [d for d in OUTPUT_DIR.iterdir() if d.is_dir() and not (d / "page.md").exists()]
    for search_dir in search_dirs:
        matches = list(search_dir.glob(f"{arg}_*"))
        if matches:
            return matches[0]
    raise SystemExit(f"Cannot find page folder for: {arg}")


def resolve_image_path(name: str, images_dir: Path) -> str | None:
    direct = images_dir / name
    if direct.exists():
        return f"images/{name}"
    for ext in (".png", ".jpg", ".jpeg", ".gif", ".svg"):
        candidate = images_dir / (name + ext)
        if candidate.exists():
            return f"images/{name}{ext}"
    return None


def enrich(content: str, analysis: dict, images_dir: Path) -> tuple[str, int, int]:
    """Pass 1: embed images + add AI captions. Returns (rendered, n_embedded, n_unavail)."""

    def _info(name: str) -> dict:
        return analysis.get(name) or analysis.get(Path(name).stem, {})

    def enrich_image(m: re.Match) -> str:
        full, img_path = m.group(0), m.group(2)
        name = Path(img_path).name
        info = _info(name)
        desc = info.get("description", "")
        mermaid = info.get("mermaid") if info.get("image_type") == "diagram" else None
        lines = [full]
        if desc:
            lines.append(f"*{desc}*")
        if mermaid:
            lines.append(f"\n```mermaid\n{mermaid.strip()}\n```")
        return "\n".join(lines)

    def replace_unavailable(m: re.Match) -> str:
        name = m.group(1).strip()
        img_path = resolve_image_path(name, images_dir)
        info = _info(name)
        desc = info.get("description", "")
        mermaid = info.get("mermaid") if info.get("image_type") == "diagram" else None
        lines = []
        lines.append(f"![{desc or name}]({img_path})" if img_path else f"*[Image not found: {name}]*")
        if desc:
            lines.append(f"*{desc}*")
        if mermaid:
            lines.append(f"\n```mermaid\n{mermaid.strip()}\n```")
        return "\n".join(lines)

    n_embedded = len(re.findall(r'!\[[^\]]*\]\(images/', content))
    n_unavail = len(re.findall(r'\*\[Image not available:', content))

    # Strip Scroll/Confluence macro artifacts left by the extractor
    rendered = re.sub(r'\n\*\[(scroll-ignore|scroll-only|scroll-title|scroll-pdf-ignore|'
                      r'scroll-html-ignore|anchor|excerpt|children|pagetree|'
                      r'recently-updated|livesearch)[^\]]*\]:[^\n]*\n', '\n', content)
    rendered = re.sub(r'^\*\[(scroll-ignore|scroll-only|scroll-title)[^\]]*\]:[^\n]*\n',
                      '', rendered, flags=re.MULTILINE)

    # Convert *[uml]: @startuml...@enduml* artifacts into proper plantuml blocks
    # with a searchable summary so content survives embedding pipeline stripping
    from confluence_to_md import summarize_plantuml_dsl
    def _fix_uml(m):
        src = m.group(1).strip()
        summary = summarize_plantuml_dsl(src)
        prefix = f"\n> **Diagram**: {summary}\n" if summary else ""
        return f"{prefix}\n```plantuml\n{src}\n```\n"
    rendered = re.sub(
        r'\*\[(?:uml|plantuml)\]:\s*(@startuml.*?@enduml)\*',
        _fix_uml, rendered, flags=re.DOTALL
    )

    # Convert *[code]: lang content* artifacts into proper fenced code blocks
    KNOWN_LANGS = {"powershell", "bash", "sh", "shell", "python", "py", "java",
                   "javascript", "js", "typescript", "ts", "json", "xml", "yaml",
                   "yml", "sql", "text", "txt", "html", "css", "go", "rust", "c",
                   "cpp", "csharp", "cs", "ruby", "rb", "kotlin", "swift", "pasbcq"}
    LANG_ALIASES = {"ps": "powershell", "sh": "bash", "shell": "bash",
                    "js": "javascript", "ts": "typescript", "py": "python",
                    "txt": "text", "yml": "yaml", "cs": "csharp", "rb": "ruby",
                    "rdark": "text"}  # RDark is a Confluence code theme, not a language

    def _fix_code(m):
        first_token = m.group(1).strip()
        rest = m.group(2).strip()
        token_lower = first_token.lower()
        if token_lower in KNOWN_LANGS or token_lower in LANG_ALIASES:
            lang = LANG_ALIASES.get(token_lower, token_lower)
            src = rest
        else:
            # first token is a title, not a language — treat as plain text
            lang = "text"
            src = (first_token + " " + rest).strip()
        return f"\n```{lang}\n{src}\n```\n"

    rendered = re.sub(
        r'\*\[code\]:\s*(\S+)\s+(.*?)\*(?=\s*(?:\n|$))',
        _fix_code, rendered, flags=re.DOTALL
    )
    # Single-line code with no content after lang (e.g. error messages)
    rendered = re.sub(
        r'\*\[code\]:\s*([^\n\*]+)\*',
        lambda m: f"\n`{m.group(1).strip()}`\n",
        rendered
    )

    # Resolve transclude placeholders -> local page.md links
    def _resolve_transclude(m):
        title = m.group(1)
        space_title = m.group(2)  # "SPACE/Title" or "/Title"
        # Search for a matching extracted page folder
        for search_root in [OUTPUT_DIR] + [d for d in OUTPUT_DIR.iterdir() if d.is_dir()]:
            for folder in search_root.iterdir():
                if not folder.is_dir():
                    continue
                candidate_md = folder / "page.md"
                if not candidate_md.exists():
                    candidate_md = folder / "page_raw.md"
                if not candidate_md.exists():
                    continue
                header = candidate_md.read_text(encoding="utf-8", errors="replace")[:300]
                title_m = re.search(r'^title:\s*"(.+)"', header, re.MULTILINE)
                if title_m and title_m.group(1).strip().lower() == title.strip().lower():
                    rel = candidate_md.resolve()
                    return f"\n> [!transclude] [{title}]({rel})\n"
        # Not found locally — keep as a note
        return f"\n> **[Transcluded content from: {title}]** *(page not extracted locally)*\n"

    rendered = re.sub(
        r'> \[!transclude\] \[([^\]]+)\]\(confluence-page://([^)]*)\)',
        _resolve_transclude, rendered
    )

    rendered = re.sub(r'!\[([^\]]*)\]\((images/[^\)]+)\)', enrich_image, rendered)
    rendered = re.sub(r'\*\[Image not available: ([^\]]+)\]\*', replace_unavailable, rendered)

    # Strip legacy table-excerpt / transclusion artifacts from old extractions
    rendered = re.sub(r'^\*\[table-excerpt\]:[^\n]*\n', '', rendered, flags=re.MULTILINE)
    rendered = re.sub(r'^\*\[excerpt-include\]:[^\n]*\n', '', rendered, flags=re.MULTILINE)

    # Convert *[expand]: title lang? true? content* artifacts into details blocks
    # The format is: *[expand]: HEADER\nCONTENT*
    # The closing * may appear mid-line (e.g. "<id>1</id>*") so we can't rely on
    # it being at end-of-line. Instead we match: opening *[expand]: up to the
    # LAST * that is followed by \n\n or \n*[ or end-of-string.
    def _fix_expand(m):
        header = m.group(1).strip()   # e.g. "XML RESPONSE xml true" or "EDIFACT QUERY powershell true"
        content = m.group(2).strip()
        # Parse header: words before known lang keywords are the title
        known_langs = {"xml", "json", "powershell", "text", "bash", "sql", "yaml"}
        parts = header.split()
        lang = ""
        title_parts = []
        for p in parts:
            if p.lower() in known_langs:
                lang = p.lower()
                if lang == "powershell":
                    lang = "text"
                break
            if p.lower() == "true":
                break
            title_parts.append(p)
        title = " ".join(title_parts) if title_parts else "Details"
        return f"\n<details><summary>{title}</summary>\n\n```{lang}\n{content}\n```\n\n</details>\n"

    # Match *[expand]: HEADER\nCONTENT*  where the closing * is the last * before
    # a blank line (\n\n), before the next *[ block, or at end of string.
    # Use a two-step approach: find each *[expand]: block boundary explicitly.
    def _replace_expand_blocks(text):
        result = []
        pos = 0
        pattern_start = re.compile(r'\*\[expand\]:\s*(.+?)\n', re.DOTALL)
        while pos < len(text):
            m = pattern_start.search(text, pos)
            if not m:
                result.append(text[pos:])
                break
            # Append everything before this expand block
            result.append(text[pos:m.start()])
            header = m.group(1)
            content_start = m.end()
            # Find the closing *: last * before \n\n or \n*[ or end-of-string
            # Strategy: scan forward for the terminator
            rest = text[content_start:]
            # Terminators: \n\n*[ (next block), or *\n\n, or *\n followed by \n, or * at end
            # We look for * that is followed by (\n\n|\n*\[|\Z)
            end_m = re.search(r'\*(?=\n\n|\n\*\[|\Z)', rest)
            if end_m:
                content = rest[:end_m.start()]
                pos = content_start + end_m.end()
            else:
                # No clean terminator — take everything to end
                content = rest
                pos = len(text)
            # Call _fix_expand directly with a simple namespace object
            class _M:
                def __init__(self, h, c): self._h, self._c = h, c
                def group(self, i): return self._h if i == 1 else self._c
            result.append(_fix_expand(_M(header, content)))
        return ''.join(result)

    rendered = _replace_expand_blocks(rendered)
    return rendered, n_embedded, n_unavail


def _is_nova_model(model_id: str) -> bool:
    return "nova" in model_id.lower()


def _is_mistral_model(model_id: str) -> bool:
    return "mistral" in model_id.lower()


def _is_llama_model(model_id: str) -> bool:
    return "llama" in model_id.lower() or "meta." in model_id.lower()


def _build_request_body(content: str, model_id: str) -> str:
    """Build the Bedrock invoke_model body — format varies by model family."""
    if _is_nova_model(model_id):
        # Amazon Nova
        return json.dumps({
            "system": [{"text": REWRITE_SYSTEM}],
            "messages": [{"role": "user", "content": [{"text": content}]}],
            "inferenceConfig": {"maxTokens": 8192, "temperature": 0.1},
        })
    elif _is_mistral_model(model_id):
        # Mistral — uses OpenAI-compatible messages format
        return json.dumps({
            "messages": [
                {"role": "system", "content": REWRITE_SYSTEM},
                {"role": "user",   "content": content},
            ],
            "max_tokens": 8192,
            "temperature": 0.1,
        })
    elif _is_llama_model(model_id):
        # Meta Llama — prompt-based, no system message key
        prompt = f"<|begin_of_text|><|start_header_id|>system<|end_header_id|>\n{REWRITE_SYSTEM}<|eot_id|><|start_header_id|>user<|end_header_id|>\n{content}<|eot_id|><|start_header_id|>assistant<|end_header_id|>\n"
        return json.dumps({
            "prompt": prompt,
            "max_gen_len": 8192,
            "temperature": 0.1,
        })
    else:
        # Anthropic Claude (default)
        return json.dumps({
            "anthropic_version": "bedrock-2023-05-31",
            "max_tokens": 8192,
            "temperature": 0.1,
            "system": REWRITE_SYSTEM,
            "messages": [{"role": "user", "content": content}],
        })


def _parse_response(result: dict, model_id: str) -> str:
    """Extract text from Bedrock response — format varies by model family."""
    if _is_nova_model(model_id):
        return result["output"]["message"]["content"][0]["text"]
    elif _is_mistral_model(model_id):
        return result["choices"][0]["message"]["content"]
    elif _is_llama_model(model_id):
        return result["generation"]
    else:
        return result["content"][0]["text"]


def rewrite_with_llm(content: str, model_id: str = "eu.anthropic.claude-sonnet-4-5-20250929-v1:0") -> str:
    """Pass 2: LLM reformats into clean Markdown."""
    import boto3
    import subprocess
    import time

    def _get_session():
        session = boto3.Session(profile_name="claude-sso", region_name="eu-central-1")
        try:
            session.client("sts").get_caller_identity()
        except Exception:
            print("  [auth] SSO token expired — refreshing...", flush=True)
            subprocess.run(["aws", "sso", "login", "--profile", "claude-sso"], check=True)
            session = boto3.Session(profile_name="claude-sso", region_name="eu-central-1")
        return session

    client = _get_session().client("bedrock-runtime",
        config=__import__("botocore.config", fromlist=["Config"]).Config(
            read_timeout=300,
            connect_timeout=10,
            retries={"max_attempts": 3, "mode": "adaptive"},
        )
    )

    body = _build_request_body(content, model_id)

    print(f"  [rewrite] Calling {model_id}...", flush=True)
    for attempt in range(1, 4):
        try:
            resp = client.invoke_model(
                modelId=model_id,
                body=body,
                contentType="application/json",
                accept="application/json",
            )
            result = json.loads(resp["body"].read())
            return _parse_response(result, model_id)
        except Exception as e:
            if attempt == 3:
                raise
            wait = attempt * 15
            print(f"  [rewrite] attempt {attempt} failed ({e.__class__.__name__}) — retrying in {wait}s", flush=True)
            time.sleep(wait)


def render(page_dir: Path, do_rewrite: bool = True, force: bool = False,
           model_id: str = "eu.anthropic.claude-sonnet-4-5-20250929-v1:0") -> Path:
    md_file = page_dir / "page.md"
    raw_backup = page_dir / "page_raw.md"
    analysis_file = page_dir / "images_analysis.json"
    images_dir = page_dir / "images"

    if not md_file.exists():
        # Recover from a previously interrupted render
        if raw_backup.exists():
            import shutil
            shutil.copy2(str(raw_backup), str(md_file))
            print(f"  [recover] Restored page.md from page_raw.md")
        else:
            raise SystemExit(f"No page.md in {page_dir}")

    analysis = json.loads(analysis_file.read_text(encoding="utf-8")) if analysis_file.exists() else {}
    content = md_file.read_text(encoding="utf-8")

    rendered, n_embedded, n_unavail = enrich(content, analysis, images_dir)
    print(f"  Enriched {n_embedded} embedded images, resolved {n_unavail} unavailable placeholders")

    # Classify and stamp page_type
    page_type = classify_page_type(rendered, analysis)
    rendered = stamp_page_type(rendered, page_type)
    print(f"  Page type: {page_type}")

    # Auto-decide rewrite: skip non-documentation types unless forced
    if do_rewrite and page_type in REWRITE_SKIP_TYPES and not force:
        print(f"  [skip] page_type='{page_type}' — skipping rewrite. Use --force to override.")
        do_rewrite = False

    if do_rewrite:
        raw_backup = page_dir / "page_raw.md"
        if not raw_backup.exists():
            md_file.write_text(rendered, encoding="utf-8")
            md_file.rename(raw_backup)
            print(f"  Backed up original -> page_raw.md")

        rendered = rewrite_with_llm(rendered, model_id=model_id)
        rendered = stamp_page_type(rendered, page_type)
        print(f"  [rewrite] Done")
        out_file = md_file
    else:
        out_file = page_dir / "page_rendered.md"

    out_file.write_text(rendered, encoding="utf-8")
    print(f"  Written: {out_file}")
    return out_file


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("page",          help="Page ID or folder path")
    parser.add_argument("--no-rewrite",  action="store_true")
    parser.add_argument("--force",       action="store_true")
    parser.add_argument("--model",       default="eu.anthropic.claude-sonnet-4-5-20250929-v1:0",
                        help="Bedrock model ID for rewrite (default: sonnet-4-5)")
    args = parser.parse_args()
    page_dir = find_page_dir(args.page)
    render(page_dir, do_rewrite=not args.no_rewrite, force=args.force, model_id=args.model)
