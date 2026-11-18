"""App-owned copy editing for a single prose field.

Presentation Forge's "Improve wording" and dictation cleanup must NOT use the
dashboard task-prompt optimizer (/api/optimizer/optimize): that endpoint is a
task-prompt expander — it may add scope or constraints and caps rewrites near
250 words — so it cannot promise the wording-only, meaning-preserving behaviour
the voice-entry contract requires.

This module spawns a dedicated, tool-free copy-editor agent whose entire rewrite
instruction lives in its OWN prompt (agents/presentation-forge-wording.json);
the input text travels only as DATA. The agent writes its result to a file in a
per-request scratch dir — the same file-handoff mechanism demo.py/podcast.py use,
since the app spawn SDK exposes run()+is_done() but no result-text reader.

No retrieval, no job writes, no posting. One wording run at a time.
"""
from __future__ import annotations

import asyncio
import json
import re
import secrets
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

AGENT_NAME = "presentation-forge-wording"
MAX_TEXT_CHARS = 20000
TIMEOUT_SECS = 120
_POLL_SECS = 1.0
_BUSY = False

# Technical literals are immutable even if a model disregards its instructions:
# fenced/inline code, URLs, filesystem paths, and any token containing a digit
# (IDs, versions, numbers). The edited text must contain exactly the same
# multiset of them, or the edit is refused rather than silently applied.
_LITERAL = re.compile(
    r"```[\s\S]*?```|`[^`\n]+`|https?://[^\s<>\"']+|"
    r"(?<![\w/])(?:~?/|[A-Za-z]:\\)[^\s<>\"']+|\b[\w.-]*\d[\w.-]*\b"
)


def _literals(text: str) -> Counter:
    return Counter(m.group().rstrip(".,;:!?)") for m in _LITERAL.finditer(text))


async def improve_wording(text: Any, ctx: Any) -> dict[str, Any]:
    """Return {ok, changed, text} for an edited field, failing closed.

    Fails closed (ok=False, original text untouched by the caller) on empty or
    oversized input, a busy editor, a missing spawn capability, a timeout, an
    incomplete/invalid result, or any change to the preserved technical literals.
    """
    global _BUSY
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT_CHARS:
        return {"ok": False, "error": "Enter between 1 and 20000 characters."}
    if _BUSY:
        return {"ok": False, "error": "Another wording improvement is running. Try again shortly."}
    spawn = getattr(ctx, "spawn", None)
    if spawn is None:
        return {"ok": False, "error": "Wording improvement is unavailable. Enable the app's background-worker permission."}
    _BUSY = True
    work_dir: Path | None = None
    try:
        work_dir = Path(tempfile.mkdtemp(prefix="pf_wording_"))
        out_path = work_dir / ("result_" + secrets.token_hex(4) + ".json")
        # The agent reads this JSON as DATA; every rewrite rule lives in its own
        # prompt, never in a free-form instruction field here.
        task = json.dumps({"text": text, "out": str(out_path)}, ensure_ascii=False)

        sid = await spawn.run(task, agent=AGENT_NAME, silent=True)

        deadline = asyncio.get_event_loop().time() + TIMEOUT_SECS
        while not await asyncio.to_thread(spawn.is_done, sid):
            if asyncio.get_event_loop().time() > deadline:
                raise TimeoutError("wording run exceeded its time budget")
            await asyncio.sleep(_POLL_SECS)

        if not await asyncio.to_thread(out_path.is_file):
            raise ValueError("no result produced")
        raw = await asyncio.to_thread(out_path.read_text, "utf-8")
        if len(raw) > MAX_TEXT_CHARS * 6 + 1000:
            raise ValueError("oversized result")
        result = json.loads(raw)
        if not isinstance(result, dict) or set(result) != {"text"}:
            raise ValueError("invalid result shape")
        edited = result["text"]
        if not isinstance(edited, str) or not edited.strip() or len(edited) > MAX_TEXT_CHARS * 2:
            raise ValueError("invalid edited text")
        # Refuse a rewrite that dropped or altered any technical literal rather
        # than silently corrupting a path, ID, number or URL.
        if _literals(edited) != _literals(text):
            raise ValueError("text preservation failed")
        return {"ok": True, "changed": edited != text, "text": edited}
    except Exception:
        # Neither model output nor input is echoed into the error.
        return {"ok": False, "error": "Could not safely improve wording. Your text is untouched."}
    finally:
        _BUSY = False
        if work_dir is not None:
            try:
                for p in work_dir.iterdir():
                    p.unlink(missing_ok=True)
                work_dir.rmdir()
            except OSError:
                pass
