"""Presentation Forge — external-app backend routes.

EXTERNAL (installed) app contract — deliberately NOT the builtin
``register_routes(app: web.Application) -> None`` shape. Per the
``kirocrew-app-dev`` skill and ``kiro_crew.apps.route_registry``:

* ``register_routes(ctx: AppContext) -> list[AppRoute]``.
* Paths are RELATIVE to ``/api/apps/presentation-forge`` and ``{param}`` segments
  land in ``request.match_info``.
* Each handler is ``async def h(request: web.Request, ctx: AppContext)``.
* The manifest declares this as ``backend.hooks``, NOT the ``backend.routes``
  base-path string (that field triggers the standalone-process proxy, which
  serves dead stubs that shadow these handlers).

The page is an intake + status + preview surface. It does NOT render slides.
"Generate" POSTs a BRIEF here (``/brief``); this writes a job record and the seed
prompt, and the FRONT-END launches the ``presentation-forge`` agent in a
deterministic slot (``presentation-forge-<jobId>``) via ``POST /api/chat?ws=1``
— the documented external-app dispatch mechanism (the ops-mission-control
"slot per entity" pattern). The agent ingests sources, authors ``deck.json``,
runs the vendored render CLIs, and PATCHes job status + output paths back here.

State lives at ``<workspace>/presentation-forge/state.json`` and per-job output
under ``<workspace>/presentation-forge/jobs/<jobId>/out/`` — never inside the
vendored tree.
"""

from __future__ import annotations

from .portable_assets import normalize_theme

import asyncio
import json
import re
import secrets
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from aiohttp import web

from . import demo, podcast

from kiro_crew.apps.context import AppContext
from kiro_crew.apps.route_registry import AppRoute

APP_NAME = "presentation-forge"

# ---------------------------------------------------------------------------
# Paths / state
# ---------------------------------------------------------------------------

# The writable workspace state dir install.sh (step 4) creates. Resolved lazily
# so the module imports cleanly at gateway start even before the dir exists.
_STATE_ROOT = Path.home() / ".kiro" / "crew" / "workspace" / APP_NAME
_STATE_FILE = _STATE_ROOT / "state.json"
_JOBS_DIR = _STATE_ROOT / "jobs"

# A job id is server-minted (see _new_job_id) so it is always safe. Every route
# that takes {id}/{file} re-validates against these to refuse a crafted value —
# the output handler binds a static file server to one job's out/ dir and must
# never resolve outside it.
_SAFE_JOB_ID_RE = re.compile(r"pf_[0-9]{8}_[0-9]{6}_[a-z0-9]{4}$")
_SAFE_FILE_RE = re.compile(r"[A-Za-z0-9._-]+$")

# Cap on a stored brief so a job record cannot be bloated.
_MAX_BRIEF_BYTES = 64 * 1024

# Deck narrator choices. Local Chatterbox is separate from online re-voice.
_VOICES = [
    {"value": "chatterbox:heart", "label": "Heart | local Chatterbox", "character": "Expression 0.8, natural speed and pitch", "bestFor": "local deck narration"},
    {"value": "chatterbox:michael", "label": "Michael | local Chatterbox", "character": "Expression 0.8, natural speed and pitch", "bestFor": "local deck narration"},
    {"value": "en-AU-WilliamMultilingualNeural", "character": "Australian male, warm, calm, multilingual",
     "bestFor": "default narration, mixed and non-native audiences"},
    {"value": "en-US-AvaMultilingualNeural", "character": "American female, friendly, caring, multilingual",
     "bestFor": "female narration, mixed and non-native audiences"},
    {"value": "en-GB-RyanNeural", "character": "British male, calm, measured",
     "bestFor": "technical deep-dives, engineering"},
    {"value": "en-GB-SoniaNeural", "character": "British female, warm, clear",
     "bestFor": "teaching, foundations"},
    {"value": "en-US-AriaNeural", "character": "American female, conversational",
     "bestFor": "product demos, lighter topics"},
    {"value": "en-US-GuyNeural", "character": "American male, professional",
     "bestFor": "corporate, executive summaries"},
]

_VALID_THEMES = ("custom", "dark", "light", "high-contrast")
_VALID_STYLES = ("storytelling", "descriptive", "technical")
_VALID_OUTPUTS = ("html", "pptx")
# The three page tabs. "deck" is the original brief (and the default for old clients).
_VALID_KINDS = ("deck", "research", "podcast", "revoice")
# Screen recordings the re-voice tab can pick from (newest first), and the file types it accepts.
_RECORDING_DIRS = ("Desktop", "Movies", "Downloads")
_VIDEO_SUFFIXES = (".mov", ".mp4", ".m4v", ".mkv")
_MAX_RECORDINGS = 30
# Characters refused in values the seed prompt quotes into shell commands.
_SHELL_UNSAFE = ('"', "`", "$", "\\", "\n", "\r")


def _lines(value: Any, limit: int = 20, size: int = 200) -> list[str]:
    """A list (or newline text) of short strings, trimmed and capped."""
    items = value.splitlines() if isinstance(value, str) else (value or [])
    out = [str(x).strip()[:size] for x in items if str(x).strip()]
    return out[:limit]


def _int_in(value: Any, default: int, lo: int, hi: int, name: str) -> tuple[int | None, str]:
    try:
        number = int(value if value not in (None, "") else default)
    except (TypeError, ValueError):
        return None, f"{name} must be an integer"
    if not lo <= number <= hi:
        return None, f"{name} must be between {lo} and {hi}"
    return number, ""


def _video_path(raw: Any) -> tuple[Path | None, str]:
    """A local screen recording: absolute, inside the home folder, an existing video file."""
    text = str(raw or "").strip()
    if not text:
        return None, "video.path is required"
    if any(ch in text for ch in _SHELL_UNSAFE):  # the path is quoted into the agent's shell commands
        return None, "video file name has unsupported characters (quotes, $, backslash, backtick)"
    path = Path(text).expanduser()
    if not path.is_absolute():
        return None, "video.path must be an absolute path"
    try:
        resolved = path.resolve(strict=True)
    except (OSError, RuntimeError):
        return None, "video file not found"
    home = Path.home().resolve()
    if home not in resolved.parents:
        return None, "video file must be inside your home folder"
    if not resolved.is_file() or resolved.suffix.lower() not in _VIDEO_SUFFIXES:
        return None, f"video file must be one of {list(_VIDEO_SUFFIXES)}"
    return resolved, ""


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _new_job_id() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    return f"pf_{stamp}_{secrets.token_hex(2)}"


def _read_state() -> dict[str, Any]:
    """Read the whole job store; a missing/corrupt file reads as empty.

    Empty rather than raising: the page's poll must paint even on first run
    before install.sh has written the file.
    """
    try:
        raw = _STATE_FILE.read_text(encoding="utf-8")
    except OSError:
        return {}
    try:
        doc = json.loads(raw)
    except ValueError:
        return {}
    return doc if isinstance(doc, dict) else {}


def _write_state(doc: dict[str, Any]) -> None:
    _STATE_ROOT.mkdir(parents=True, exist_ok=True)
    tmp = _STATE_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    tmp.replace(_STATE_FILE)


def _job_out_dir(job_id: str) -> Path:
    return _JOBS_DIR / job_id / "out"


async def _json_body(request: web.Request) -> dict[str, Any] | None:
    try:
        body = await request.json()
    except (ValueError, LookupError):
        return None
    return body if isinstance(body, dict) else None


# ---------------------------------------------------------------------------
# Brief validation + seed prompt
# ---------------------------------------------------------------------------

def _validate_brief(body: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    """Coerce a client brief to the stored shape, or return (None, reason).

    Three kinds (the page tabs): ``deck`` (default) — UI-DESIGN.md §2: at least one
    source, valid enums, sane slide count; ``research`` — a deck whose source is a
    YouTube subject (``research`` object); ``revoice`` — re-voice a local screen
    recording (``recording`` object). `audience` is free text OR a preset — never
    rejected (the agent maps it).
    """
    kind = str(body.get("kind") or "deck")
    if kind not in _VALID_KINDS:
        return None, f"kind must be one of {list(_VALID_KINDS)}"

    voice = str(body.get("voice", ""))
    known = {v["value"] for v in _VOICES}
    if voice and voice not in known:
        return None, f"voice must be one of {sorted(known)} or empty"

    if kind == "revoice" and voice.startswith("chatterbox:"):
        return None, "Local Chatterbox voices currently support decks, not video re-voicing."
    if kind == "revoice":
        return _validate_revoice(body, voice)

    research = None
    if kind == "research":
        raw = body.get("research") or {}
        if not isinstance(raw, dict):
            return None, "research must be an object"
        subject = str(raw.get("subject") or "").strip()[:200]
        if not subject:
            return None, "research.subject is required"
        days, reason = _int_in(raw.get("days"), 30, 0, 3650, "research.days")
        if days is None:
            return None, reason
        min_views, reason = _int_in(raw.get("minViews"), 0, 0, 10**9, "research.minViews")
        if min_views is None:
            return None, reason
        max_videos, reason = _int_in(raw.get("maxVideos"), 12, 1, 30, "research.maxVideos")
        if max_videos is None:
            return None, reason
        research = {
            "subject": subject,
            "queries": _lines(raw.get("queries"), limit=6),
            "mustInclude": _lines(raw.get("mustInclude"), limit=10, size=60),
            "days": days,
            "minViews": min_views,
            "maxVideos": max_videos,
        }

    podcast = None
    if kind == "podcast":
        raw = body.get("podcast") or {}
        if not isinstance(raw, dict):
            return None, "podcast must be an object"
        url = str(raw.get("url") or "").strip()[:500]
        show = str(raw.get("show") or "").strip()[:500]
        feed = str(raw.get("feed") or "").strip()[:500]
        if not (url or show or feed):
            return None, "podcast needs one of url, show or feed"
        subject = str(raw.get("subject") or "").strip()[:200]
        latest, reason = _int_in(raw.get("latest"), 0, 0, 500, "podcast.latest")
        if latest is None:
            return None, reason
        max_eps, reason = _int_in(raw.get("maxEpisodes"), 6, 1, 20, "podcast.maxEpisodes")
        if max_eps is None:
            return None, reason
        podcast = {
            "url": url,
            "show": show,
            "feed": feed,
            "subject": subject,
            "mustInclude": _lines(raw.get("mustInclude"), limit=10, size=60),
            "latest": latest,
            "maxEpisodes": max_eps,
            "noWhisper": bool(raw.get("noWhisper", False)),
        }

    sources = body.get("sources") or {}
    if not isinstance(sources, dict):
        return None, "sources must be an object"
    documents = [str(x) for x in (sources.get("documents") or []) if str(x).strip()]
    repos = [str(x) for x in (sources.get("repos") or []) if str(x).strip()]
    urls = [str(x) for x in (sources.get("urls") or []) if str(x).strip()]
    topic = str(sources.get("topic") or "").strip()
    if not (documents or repos or urls or topic or research or podcast):
        return None, "at least one source is required (documents, repos, urls, or topic)"

    slides = body.get("slides") or {}
    if not isinstance(slides, dict):
        return None, "slides must be an object"
    try:
        count = int(slides.get("count", 10))
    except (TypeError, ValueError):
        return None, "slides.count must be an integer"
    if not (1 <= count <= 60):
        return None, "slides.count must be between 1 and 60"
    mode = str(slides.get("mode", "exact"))
    if mode not in ("exact", "range"):
        mode = "exact"

    theme = normalize_theme(body.get("theme", "light"))
    if theme not in _VALID_THEMES:
        return None, f"theme must be one of {list(_VALID_THEMES)}"

    style = str(body.get("narrationStyle", "descriptive"))
    if style not in _VALID_STYLES:
        return None, f"narrationStyle must be one of {list(_VALID_STYLES)}"

    outputs = [str(o) for o in (body.get("outputs") or ["html"]) if str(o) in _VALID_OUTPUTS]
    if not outputs:
        outputs = ["html"]

    video_in = body.get("video") or {}
    if not isinstance(video_in, dict):
        video_in = {}
    video = {
        "enabled": bool(video_in.get("enabled", False)),
        "width": int(video_in.get("width", 1920) or 1920),
        "height": int(video_in.get("height", 1080) or 1080),
        "fps": int(video_in.get("fps", 30) or 30),
    }

    brief: dict[str, Any] = {
        "schemaVersion": 1,
        "kind": kind,
        "title": str(body.get("title", "")).strip(),
        "sources": {"documents": documents, "repos": repos, "urls": urls, "topic": topic},
        "slides": {"count": count, "mode": mode},
        "audience": str(body.get("audience", "mixed")).strip() or "mixed",
        "voice": voice,
        "narrationStyle": style,
        "theme": theme,
        "outputs": outputs,
        "video": video,
    }
    if research is not None:
        brief["research"] = research
    if podcast is not None:
        brief["podcast"] = podcast
    if len(json.dumps(brief)) > _MAX_BRIEF_BYTES:
        return None, "brief is too large"
    return brief, ""


def _validate_revoice(body: dict[str, Any], voice: str) -> tuple[dict[str, Any] | None, str]:
    raw = body.get("recording") or {}
    if not isinstance(raw, dict):
        return None, "recording must be an object"
    path, reason = _video_path(raw.get("path"))
    if path is None:
        return None, reason
    brief: dict[str, Any] = {
        "schemaVersion": 1,
        "kind": "revoice",
        "title": str(body.get("title", "")).strip()[:200],
        "voice": voice or _VOICES[0]["value"],  # William: the male default
        "recording": {
            "path": str(path),
            "prompt": "".join(ch for ch in str(raw.get("prompt") or "") if ch not in _SHELL_UNSAFE).strip()[:300],
            "review": bool(raw.get("review", False)),
        },
    }
    return brief, ""


def _status_contract(job_id: str, out_dir: Path) -> str:
    return (
        f"Work under the output dir {out_dir} and update job status by calling the "
        f"backend as you go (queued -> rendering -> done|failed), posting the produced "
        "file paths.\n\n"
        "Job-status PATCH (use execute_bash + the app secret; APP="
        "~/.kiro/crew/apps/presentation-forge):\n"
        '  curl -s -X PATCH "http://127.0.0.1:$KIROCREW_GATEWAY_PORT'
        f'/api/apps/presentation-forge/job/{job_id}" \\\n'
        '    -H "X-App-Secret: $(cat $APP/.app_secret)" -H "Content-Type: application/json" \\\n'
        '    -d \'{"status":"rendering"}\'\n'
        "(If the gateway port/secret call is unavailable, still render the files under the "
        "output dir — the page also detects outputs by scanning that dir.)\n\n"
    )


_RENDER_STEP = (
    "Render per outputs[] and video using the command shapes in "
    "skills/presentation-forge-toolkit/SKILL.md. Write outputs into the output dir above. "
    "For PPTX, use the same theme as the HTML (custom is supported) and reuse the HTML narration with --audio-from out/deck.html. "
    "For video, run the ffmpeg presence-check first and default to --tts html (reuse the "
    "audio already embedded in deck.html — no network). "
    "For a chatterbox:heart or chatterbox:michael brief voice, read references/local-narration.md; "
    "use scripts/narrate_deck.py in the optional local MLX runtime to generate both tracks "
    "at expression 0.8 and cfg_weight 0.3. Pass --audio-manifest narration/narration.json "
    "and --narration-voice heart or michael to render_html.py. Never silently substitute "
    "another engine. Report a missing runtime as a blocker.\n"
)
_DECK_STEP = (
    "When supplied an approved PowerPoint, first read references/approved-reference.md. "
    "An exact reproduction preserves source order, content and notes through reference playback; "
    "a request for inspiration uses its visual hierarchy while retaining free compositions. "
    "For new authored decks, first write storyboard.json: each slide needs its message, visual relationship, composition, "
    "and why it differs from its neighbours. Read references/visual-storytelling.md. "
    "Use the scene layout for authored compositions and editable architecture diagrams beyond the catalogue. "
    "Run tools/deck_audit.py on deck.json, review its advisory warnings, then inspect a rendered contact sheet. "
    "Different layout names do not establish visual diversity. "
    "Author deck.json with exactly slides.count slides. Set the top-level narrator block from "
    "the audience + narrationStyle mapping (persona, tone, pacing, voice) and write narration at "
    "the mapped word depth (standard 40-60 / technical 100-180). Follow references/narration.md "
    "or references/technical-narration.md accordingly.\n"
)


def _seed_prompt(brief: dict[str, Any], job_id: str, out_dir: Path) -> str:
    """The prompt the front-end sends into the presentation-forge-<jobId> slot.

    Embeds the brief verbatim, names the output dir, and states the job-status
    PATCH contract (UI-DESIGN.md §5). The audience->persona/tone/depth and
    narrationStyle->mode mappings live in the toolkit skill / agent prompt; this
    only points the agent at them.
    """
    kind = brief.get("kind", "deck")
    contract = _status_contract(job_id, out_dir)
    tail = f"BRIEF:\n{json.dumps(brief, indent=2)}\n"
    if kind == "research":
        return (
            "You are building an ANALYSIS deck from YouTube videos about the subject in the "
            "intake brief below (JSON). " + contract + "STEPS:\n"
            "1. Collect transcripts with youtube_research.py (toolkit skill §2a), into "
            f"{out_dir}/research: --subject = research.subject, one --query per research.queries[], "
            "one --must-include per research.mustInclude[], --days research.days (omit when 0), "
            "--min-views research.minViews, --max-videos research.maxVideos. "
            f"Then copy research/sources.md to {out_dir}/sources.md. If it finds no transcript "
            "(exit 2), widen once (drop --must-include, double --days), else PATCH failed.\n"
            "2. Read sources.md and every transcript; analyse following "
            "references/youtube-research.md (themes, who says what, critical voices, claims vs "
            "shown evidence, short quotes with timestamps).\n"
            "3. " + _DECK_STEP.replace("Author deck.json", f"Author {out_dir}/deck.json")
            + "   Cite sources (channel + video title) in each finding slide's notes and end with a sources table.\n"
            "4. " + _RENDER_STEP +
            "5. On success, PATCH status=done with the output file paths (deck.html/deck.pptx/deck.mp4, "
            "sources.md); on failure PATCH status=failed with the error. Keep chat output short.\n\n"
            + tail
        )
    if kind == "podcast":
        return (
            "You are building an ANALYSIS deck from a PODCAST about the subject in the "
            "intake brief below (JSON). " + contract + "STEPS:\n"
            "1. Collect transcripts with podcast_research.py (toolkit skill §2c), into "
            f"{out_dir}/research. Use podcast.url for one episode (deep-dive), or podcast.show / "
            "podcast.feed for a whole show (holistic). Pass --subject = podcast.subject, one "
            "--must-include per podcast.mustInclude[], --latest podcast.latest (omit when 0), "
            "--max-episodes podcast.maxEpisodes, and --no-whisper when podcast.noWhisper is true. "
            f"Then copy research/sources.md to {out_dir}/sources.md. If it finds no transcript "
            "(exit 2), widen once (drop --must-include, raise --latest, allow Whisper), else PATCH failed.\n"
            "2. Read sources.md and every transcript; analyse following "
            "references/podcast-research.md. DECIDE THE MODE BY EPISODE COUNT: many episodes = survey "
            "themes across them; 1-4 episodes = enrich the specialist or unclear terms with web_search "
            "before building, so the deck explains rather than just repeats.\n"
            "3. " + _DECK_STEP.replace("Author deck.json", f"Author {out_dir}/deck.json")
            + "   Cite sources (show + episode title, with timestamps) in each finding slide's notes "
            "and end with a sources table.\n"
            "4. " + _RENDER_STEP +
            "5. On success, PATCH status=done with the output file paths (deck.html/deck.pptx/deck.mp4, "
            "sources.md); on failure PATCH status=failed with the error. Keep chat output short.\n\n"
            + tail
        )
    if kind == "revoice":
        rec = brief.get("recording") or {}
        suffix = Path(rec.get("path", "x.mov")).suffix or ".mov"
        review = (
            "6. REVIEW REQUESTED: PATCH status=review, show the rewritten blocks in chat, and wait for "
            "the user's go before rendering. Apply any edits they ask for.\n"
            if rec.get("review") else
            "6. No review requested: continue straight to rendering.\n"
        )
        return (
            "You are RE-VOICING a screen recording: the user's voice is replaced by a clear neural "
            "voice reading their words rewritten in simple English, re-timed screen by screen. "
            + contract + "STEPS (toolkit skill §2b, references/retime-narration.md):\n"
            f"1. Link the recording into the job dir so caches stay out of the user's folder: "
            f"ln \"{rec.get('path')}\" \"{out_dir}/source{suffix}\" 2>/dev/null || "
            f"cp \"{rec.get('path')}\" \"{out_dir}/source{suffix}\"\n"
            "2. ffmpeg presence-check (§3). Make sure Whisper is installed (§2b) — if it is not, tell the "
            "user in one line that a ~2 GB one-time install starts, then install it.\n"
            f"3. retime_narration.py plan --input \"{out_dir}/source{suffix}\" --out \"{out_dir}/script.retime.txt\""
            + (f" --prompt \"{rec.get('prompt')}\"" if rec.get("prompt") else "") + "\n"
            "4. Rewrite the text under every header (rules: references/retime-narration.md). Each block is "
            "a PARAGRAPH for one screen or topic (10-40 s); keep the headers CONTIGUOUS (each ends where the "
            "next starts) and never split a sentence across blocks, so the voice flows with no gaps. "
            "REWRITE, do not transcribe: the speaker is often not a native English speaker — turn what they "
            "meant into CORRECT, NATURAL English (grammar, word order, tenses, articles, prepositions, "
            "rebuild strange sentences) that stays SIMPLE: short sentences, common international words, no "
            "slang or idioms. Drop fillers and spoken glue (uh, so, you know, basically, anyway, and so on, "
            "as you can see, obviously). Keep the speaker's topics and their order. Grab a frame at each "
            "block start (ffmpeg -ss) and fix misheard names from the screen and the product docs/code; "
            "complete a vague sentence only with a fact you verified. Spell out acronyms on first use "
            "(AI-DLC = AI-Driven Development Life Cycle). Mark retakes with `cut`; cut a long silent end. "
            "If the recording is long (> ~6 min) or covers several topics, propose a SERIES (topic, source "
            "range, length) and render each part with --range START-END, named revoiced-1-<slug>.mp4, "
            "revoiced-2-<slug>.mp4, ... with its own first and last sentence.\n"
            "5. render --dry-run with --voice from the brief; fix every WARN line (add/remove words, cut spans).\n"
            + review +
            f"7. render --voice <brief.voice> --output \"{out_dir}/revoiced.mp4\"; spot-check a few frames "
            "(the screen must show what the voice says) and check there is no silence over 0.7 s "
            "(ffmpeg silencedetect=noise=-40dB:d=0.7).\n"
            "8. On success, PATCH status=done with revoiced.mp4 and script.retime.txt; on failure "
            "PATCH status=failed with the error. Keep chat output short.\n\n"
            + tail
        )
    return (
        "You are rendering a presentation from the intake brief below (JSON). " + contract +
        "STEPS:\n"
        "1. Ingest sources: read documents[], glob+read repos[], web_fetch urls[], use topic as context.\n"
        "2. " + _DECK_STEP +
        "3. " + _RENDER_STEP +
        "4. On success, PATCH status=done with the output file paths (deck.html/deck.pptx/deck.mp4); "
        "on failure PATCH status=failed with the error. Keep chat output short — the page streams this slot.\n\n"
        + tail
    )


# ---------------------------------------------------------------------------
# Handlers
# ---------------------------------------------------------------------------

async def _create_brief(request: web.Request, ctx: AppContext) -> web.Response:
    """POST /brief — validate + persist a job, write its seed prompt.

    Returns {jobId, slotKey, seedPrompt, outDir}. The FRONT-END uses slotKey +
    seedPrompt to launch the agent via POST /api/chat?ws=1 (the documented
    external-app dispatch path — apps have no direct slot-creation SDK).
    """
    body = await _json_body(request)
    if body is None:
        return web.json_response({"error": "body must be a JSON object", "code": "body_not_object"}, status=400)
    if body.get("kind") == "demo":
        return await demo.create(request, ctx, body)
    if body.get("kind") == "episode":
        return await podcast.create(request, ctx, body)
    brief, reason = await asyncio.to_thread(_validate_brief, body)
    if brief is None:
        return web.json_response({"error": reason, "code": "invalid_brief"}, status=400)

    job_id = _new_job_id()
    brief["jobId"] = job_id
    out_dir = _job_out_dir(job_id)
    slot_key = f"{APP_NAME}-{job_id}"
    seed = _seed_prompt(brief, job_id, out_dir)

    def _persist() -> None:
        out_dir.mkdir(parents=True, exist_ok=True)
        doc = _read_state()
        jobs = doc.setdefault("jobs", {})
        kind = brief.get("kind", "deck")
        if kind == "research":
            fallback = "YouTube: " + brief["research"]["subject"][:70]
        elif kind == "revoice":
            fallback = "Re-voice: " + Path(brief["recording"]["path"]).name[:70]
        else:
            fallback = brief["sources"]["topic"][:80] or "Untitled deck"
        jobs[job_id] = {
            "jobId": job_id,
            "kind": kind,
            "title": brief["title"] or fallback,
            "status": "queued",
            "brief": brief,
            "slotKey": slot_key,
            "outDir": str(out_dir),
            "outputs": [],
            "error": "",
            "createdAt": _now_iso(),
            "updatedAt": _now_iso(),
        }
        _write_state(doc)
        (out_dir.parent / "seed-prompt.txt").write_text(seed, encoding="utf-8")

    await asyncio.to_thread(_persist)
    return web.json_response(
        {"jobId": job_id, "slotKey": slot_key, "outDir": str(out_dir), "seedPrompt": seed}
    )


async def _get_state(request: web.Request, ctx: AppContext) -> web.Response:
    """GET /state — all job records, newest first, plus a live output scan.

    Reconciles each job's ``outputs`` from a scan of its out/ dir on read, so a
    deck the agent rendered but never PATCHed still shows up as done. That makes
    the page work even if the agent's status PATCH never fires.
    """
    def _build() -> dict[str, Any]:
        doc = _read_state()
        jobs = list((doc.get("jobs") or {}).values())
        for job in jobs:
            found = _scan_outputs(Path(job.get("outDir", "")))
            if found:
                job["outputs"] = found
                if job.get("status") in ("queued", "rendering", "") and _has_primary(found):
                    job["status"] = "done"
        jobs.sort(key=lambda j: j.get("createdAt", ""), reverse=True)
        return {"jobs": jobs}

    result = await asyncio.to_thread(_build)
    result["jobs"].extend(await asyncio.to_thread(demo.list_jobs))
    result["jobs"].extend(await asyncio.to_thread(podcast.list_jobs))
    result["jobs"].sort(key=lambda j: j.get("createdAt", ""), reverse=True)
    return web.json_response(result)


# What a job can produce, in display order. Only the PRIMARY files mark a job done
# on scan: sources.md / script.retime.txt appear before the real result exists.
_OUTPUT_FILES = ("deck.html", "deck.pptx", "deck.mp4", "revoiced.mp4", "sources.md", "script.retime.txt")
_PRIMARY_OUTPUTS = {"deck.html", "deck.pptx", "deck.mp4", "revoiced.mp4"}
# A long recording re-voiced as a series: revoiced-1-basics.mp4, revoiced-2-apps.mp4, ...
_SERIES_GLOBS = ("revoiced-*.mp4", "revoiced-*.retime.txt")


def _has_primary(found: list[dict[str, Any]]) -> bool:
    return any(o["file"] in _PRIMARY_OUTPUTS or (o["file"].startswith("revoiced-") and o["file"].endswith(".mp4"))
               for o in found)


def _scan_outputs(out_dir: Path) -> list[dict[str, Any]]:
    if not out_dir or not out_dir.is_dir():
        return []
    found: list[dict[str, Any]] = []
    for name in _OUTPUT_FILES:
        p = out_dir / name
        if p.is_file():
            found.append({"file": name, "bytes": p.stat().st_size})
    for pattern in _SERIES_GLOBS:
        for p in sorted(out_dir.glob(pattern)):
            if p.is_file() and _SAFE_FILE_RE.match(p.name):
                found.append({"file": p.name, "bytes": p.stat().st_size})
    return found


async def _get_job(request: web.Request, ctx: AppContext) -> web.Response:
    """GET/PATCH /job/{id}. GET returns one job (with an output scan); PATCH lets
    the agent update status + outputs.
    """
    job_id = request.match_info.get("id", "")
    if not _SAFE_JOB_ID_RE.match(job_id):
        return web.json_response({"error": "bad job id", "code": "bad_job_id"}, status=400)

    if request.method == "GET":
        background = await asyncio.to_thread(lambda: demo.list_jobs() + podcast.list_jobs())
        demo_job = next((j for j in background if j["jobId"] == job_id), None)
        if demo_job is not None:
            return web.json_response({"job": demo_job})

    if request.method == "PATCH":
        body = await _json_body(request)
        if body is None:
            return web.json_response({"error": "body must be a JSON object", "code": "body_not_object"}, status=400)

        def _apply() -> dict[str, Any] | None:
            doc = _read_state()
            job = (doc.get("jobs") or {}).get(job_id)
            if job is None:
                return None
            status = str(body.get("status", "")).strip()
            if status in ("queued", "rendering", "review", "done", "failed"):
                job["status"] = status
            if "error" in body:
                job["error"] = str(body.get("error", ""))[:2000]
            if isinstance(body.get("outputs"), list):
                # accept either ["/abs/deck.html"] or [{"file":...}]; normalize to scan shape
                job["outputs"] = _scan_outputs(Path(job.get("outDir", ""))) or job.get("outputs", [])
            job["updatedAt"] = _now_iso()
            _write_state(doc)
            return job

        job = await asyncio.to_thread(_apply)
        if job is None:
            return web.json_response({"error": "unknown job", "code": "unknown_job"}, status=404)
        return web.json_response({"job": job})

    def _read() -> dict[str, Any] | None:
        doc = _read_state()
        job = (doc.get("jobs") or {}).get(job_id)
        if job is None:
            return None
        found = _scan_outputs(Path(job.get("outDir", "")))
        if found:
            job["outputs"] = found
            if job.get("status") in ("queued", "rendering", "") and _has_primary(found):
                job["status"] = "done"
        return job

    job = await asyncio.to_thread(_read)
    if job is None:
        return web.json_response({"error": "unknown job", "code": "unknown_job"}, status=404)
    return web.json_response({"job": job})


async def _list_voices(request: web.Request, ctx: AppContext) -> web.Response:
    """GET /voices — local deck voices plus legacy online re-voice choices."""
    return web.json_response({"voices": _VOICES})


def _recent_recordings() -> list[dict[str, Any]]:
    """Video files at the top of ~/Desktop, ~/Movies, ~/Downloads, newest first.

    File names and sizes only — the re-voice tab offers them as a pick list so the
    user does not have to type a path. Nothing is opened or read.
    """
    items: list[dict[str, Any]] = []
    home = Path.home()
    for folder in _RECORDING_DIRS:
        base = home / folder
        try:
            entries = list(base.iterdir())
        except OSError:
            continue
        for p in entries:
            if p.name.startswith(".") or p.suffix.lower() not in _VIDEO_SUFFIXES:
                continue
            try:
                if not p.is_file():
                    continue
                st = p.stat()
            except OSError:
                continue
            items.append({
                "path": str(p),
                "name": p.name,
                "folder": folder,
                "bytes": st.st_size,
                "modified": datetime.fromtimestamp(st.st_mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            })
    items.sort(key=lambda x: x["modified"], reverse=True)
    return items[:_MAX_RECORDINGS]


async def _list_recordings(request: web.Request, ctx: AppContext) -> web.Response:
    """GET /recordings — recent screen recordings for the re-voice tab."""
    return web.json_response({"recordings": await asyncio.to_thread(_recent_recordings)})


_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".mp4": "video/mp4",
    ".md": "text/plain; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".json": "application/json",
    ".vtt": "text/vtt; charset=utf-8",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
}


async def _serve_output(request: web.Request, ctx: AppContext) -> web.StreamResponse:
    """GET /output/{id}/{file} — serve one artifact from THAT job's out/ dir only.

    A scoped static handler: the job id and file name are both allow-listed, and
    the resolved path is re-checked to sit inside the job's out/ dir after
    realpath, so a crafted file name cannot escape it.
    """
    job_id = request.match_info.get("id", "")
    fname = request.match_info.get("file", "")
    if not _SAFE_JOB_ID_RE.match(job_id) or not _SAFE_FILE_RE.match(fname):
        return web.json_response({"error": "bad path", "code": "bad_path"}, status=400)

    out_dir = _job_out_dir(job_id).resolve()
    target = (out_dir / fname).resolve()
    if out_dir not in target.parents and target != out_dir:
        return web.json_response({"error": "not found", "code": "not_found"}, status=404)
    if not target.is_file():
        return web.json_response({"error": "not found", "code": "not_found"}, status=404)
    ctype = _CONTENT_TYPES.get(target.suffix.lower(), "application/octet-stream")
    return web.FileResponse(target, headers={"Content-Type": ctype, "Cache-Control": "no-store"})


async def _improve_wording(request: web.Request, ctx: AppContext) -> web.Response:
    """POST /wording {text} — copy-edit one prose field without saving or publishing.

    Uses the app's own tool-free copy editor (backend/wording.py), not the
    dashboard task-prompt optimizer, so the rewrite is wording-only and
    meaning-preserving. Never saves, submits or publishes anything.
    """
    body = await _json_body(request)
    if body is None:
        return web.json_response({"ok": False, "error": "bad request"}, status=400)
    from .wording import improve_wording
    result = await improve_wording(body.get("text"), ctx)
    return web.json_response(result, status=200 if result.get("ok") else 400)


# ---------------------------------------------------------------------------
# Registration (external-app contract: return list[AppRoute])
# ---------------------------------------------------------------------------

def register_routes(ctx: AppContext) -> list[AppRoute]:
    """Return this app's routes. Paths are relative to /api/apps/presentation-forge."""
    return [
        AppRoute("POST", "/brief", _create_brief),
        AppRoute("GET", "/demo/runtime", demo.runtime),
        AppRoute("POST", "/demo/setup", demo.setup),
        AppRoute("POST", "/demo/login", demo.login),
        AppRoute("POST", "/demo/retry/{id}", demo.retry),
        AppRoute("GET", "/state", _get_state),
        AppRoute("GET", "/job/{id}", _get_job),
        AppRoute("PATCH", "/job/{id}", _get_job),
        AppRoute("GET", "/voices", _list_voices),
        AppRoute("GET", "/recordings", _list_recordings),
        AppRoute("GET", "/output/{id}/{file}", _serve_output),
        AppRoute("GET", "/podcast/voices", podcast.list_voices),
        AppRoute("POST", "/podcast/voices", podcast.add_voice),
        AppRoute("DELETE", "/podcast/voices/{id}", podcast.delete_voice),
        AppRoute("GET", "/podcast/voices/{id}/sample", podcast.voice_sample),
        AppRoute("POST", "/episode/retry/{id}", podcast.retry),
        AppRoute("POST", "/wording", _improve_wording),
    ]


async def shutdown(ctx: AppContext) -> None:
    """Cancel background demo and podcast work when the gateway stops."""
    await demo.shutdown(ctx)
    await podcast.shutdown(ctx)
