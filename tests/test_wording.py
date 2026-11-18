"""Failure-path and preservation tests for the app-owned wording editor."""
import asyncio
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend import wording


class _Spawn:
    """A fake app spawn SDK that runs the 'agent' inline by writing a result file.

    `responder(text)` returns the string the agent writes to the out file; a
    responder returning None writes no file (simulates a run that produced
    nothing). `done_after` controls how many is_done polls report not-done first.
    """

    def __init__(self, responder, done_after=0):
        self._responder = responder
        self._done_after = done_after
        self._polls = 0
        self._out = None

    async def run(self, task, agent="", *, silent=False, model=""):
        assert agent == wording.AGENT_NAME
        body = json.loads(task)
        # The task carries DATA only — text and an out path, no instructions.
        assert set(body) == {"text", "out"}
        self._out = Path(body["out"])
        reply = self._responder(body["text"])
        if reply is not None:
            self._out.write_text(reply, encoding="utf-8")
        return "spawn-1"

    def is_done(self, sid):
        self._polls += 1
        return self._polls > self._done_after


def _ctx(spawn):
    return SimpleNamespace(spawn=spawn)


def _run(coro):
    return asyncio.run(coro)


class WordingTests(unittest.TestCase):
    def setUp(self):
        wording._BUSY = False

    def test_rejects_empty_and_oversized(self):
        ctx = _ctx(_Spawn(lambda t: json.dumps({"text": t})))
        for bad in ["", "   ", "x" * (wording.MAX_TEXT_CHARS + 1)]:
            r = _run(wording.improve_wording(bad, ctx))
            self.assertFalse(r["ok"])

    def test_unavailable_without_spawn(self):
        r = _run(wording.improve_wording("Hello", SimpleNamespace(spawn=None)))
        self.assertFalse(r["ok"])

    def test_successful_edit_returns_changed_text(self):
        spawn = _Spawn(lambda t: json.dumps({"text": "Please review the plan."}))
        r = _run(wording.improve_wording("pls review teh plan", _ctx(spawn)))
        self.assertTrue(r["ok"])
        self.assertTrue(r["changed"])
        self.assertEqual(r["text"], "Please review the plan.")

    def test_long_text_is_not_truncated(self):
        long_in = " ".join(["word%d" % i for i in range(400)]) + " FINAL-SENTINEL."
        # Editor returns the same text verbatim (no word limit, no summary).
        spawn = _Spawn(lambda t: json.dumps({"text": t}))
        r = _run(wording.improve_wording(long_in, _ctx(spawn)))
        self.assertTrue(r["ok"])
        self.assertIn("FINAL-SENTINEL.", r["text"])
        self.assertEqual(len(r["text"].split()), len(long_in.split()))

    def test_literals_must_be_preserved(self):
        # The agent (mis)behaves and alters a path/ID/number — refuse the result.
        src = "Open /etc/hosts and set id 42 then visit https://example.com/docs"
        bad = "Open /etc/passwd and set id 7 then visit https://evil.example/docs"
        spawn = _Spawn(lambda t: json.dumps({"text": bad}))
        r = _run(wording.improve_wording(src, _ctx(spawn)))
        self.assertFalse(r["ok"])
        self.assertIn("untouched", r["error"])

    def test_literals_preserved_when_only_prose_changes(self):
        src = "click teh button at https://example.com/a path /tmp/x id 9"
        good = "Click the button at https://example.com/a path /tmp/x id 9"
        spawn = _Spawn(lambda t: json.dumps({"text": good}))
        r = _run(wording.improve_wording(src, _ctx(spawn)))
        self.assertTrue(r["ok"])
        self.assertEqual(r["text"], good)

    def test_invalid_result_shape_is_refused(self):
        for reply in ['{"text": 123}', '{"other": "x"}', "not json", '{"text": ""}']:
            spawn = _Spawn(lambda t, r=reply: r)
            res = _run(wording.improve_wording("Some text", _ctx(spawn)))
            self.assertFalse(res["ok"])

    def test_no_result_file_fails_closed(self):
        spawn = _Spawn(lambda t: None)  # agent writes nothing
        r = _run(wording.improve_wording("Some text", _ctx(spawn)))
        self.assertFalse(r["ok"])

    def test_single_flight(self):
        wording._BUSY = True
        try:
            r = _run(wording.improve_wording("Some text", _ctx(_Spawn(lambda t: t))))
            self.assertFalse(r["ok"])
            self.assertIn("running", r["error"].lower())
        finally:
            wording._BUSY = False


if __name__ == "__main__":
    unittest.main()
