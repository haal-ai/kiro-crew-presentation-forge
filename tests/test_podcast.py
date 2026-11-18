"""Focused tests for the Create a podcast feature (no models are loaded)."""
import asyncio
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("make_podcast", ROOT / "scripts/make_podcast.py")
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)
sys.path.insert(0, str(ROOT))
from backend import podcast  # noqa: E402


def episode(**over):
    ep = {"format": "interview", "minutes": 3,
          "speakers": [{"voice": "heart", "name": "Heart"}, {"voice": "michael", "name": "Michael"}],
          "sources": {"topic": "Local models for banks"}}
    ep.update(over)
    return {"kind": "episode", "episode": ep}


class TextTests(unittest.TestCase):
    def test_numbers_compare_with_words(self):
        self.assertEqual(tool.norm_words("Kimi 2.3"), tool.norm_words("Kimi two point three"))
        self.assertEqual(tool.norm_words("80 to 90 %"), tool.norm_words("eighty to ninety percent"))
        self.assertEqual(tool.norm_words("1,000 users"), ["one", "thousand", "users"])
        self.assertEqual(tool.int_words(2026), ["two", "thousand", "twenty", "six"])

    def test_score_ignores_invented_tail_but_not_missing_words(self):
        self.assertEqual(tool.score("What did your tests show?", "What did your tests show? Thank you. Bye."), 1.0)
        self.assertLess(tool.score("They stopped indexing and use fast text search instead.", "They stopped."), 0.5)

    def test_short_sentences_are_joined_and_long_ones_split(self):
        self.assertEqual(tool.split_sentences("Partly. Others do routing too."), ["Partly. Others do routing too."])
        long = ", ".join(["one two three four five six"] * 10) + "."
        chunks = tool.split_sentences(long)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(c.split()) <= tool.MAX_CHUNK_WORDS + 6 for c in chunks))

    def test_trim_removes_silence_and_late_babble(self):
        import numpy as np
        sr = 24000
        speech = np.sin(np.linspace(0, 400 * np.pi, sr)).astype(np.float32) * 0.5
        silence = np.zeros(sr, np.float32)
        blip = speech[: int(0.2 * sr)]
        out = tool.trim(np.concatenate([silence, speech, silence, blip, silence]), sr)
        self.assertLess(len(out) / sr, 1.3)


class ScriptTests(unittest.TestCase):
    req = {"minutes": 1, "speakers": [{"id": "s1"}, {"id": "s2"}]}

    def script(self, turns):
        return {"turns": turns}

    def test_valid_script(self):
        words = " ".join(["word"] * 70)
        tool.validate_script(self.script([{"speaker": "s1", "text": words}, {"speaker": "s2", "text": words}]), self.req)

    def test_rejects_unknown_silent_or_long_speakers(self):
        words = " ".join(["word"] * 70)
        bad = [
            [{"speaker": "s3", "text": words}],
            [{"speaker": "s1", "text": words + " " + words}],
            [{"speaker": "s1", "text": words}, {"speaker": "s1", "text": words}],
            [{"speaker": "s1", "text": ""}, {"speaker": "s2", "text": words}],
            [{"speaker": "s1", "text": "Too short."}, {"speaker": "s2", "text": "Far too short."}],
        ]
        for turns in bad:
            with self.assertRaises(ValueError):
                tool.validate_script(self.script(turns), self.req)


class ValidationTests(unittest.TestCase):
    def test_defaults_and_roles(self):
        req = podcast.validate(episode())
        self.assertEqual([s["role"] for s in req["speakers"]], ["host", "guest"])
        self.assertEqual(req["speakers"][0]["expression"], 0.8)
        self.assertTrue(Path(req["speakers"][0]["ref"]).is_file())

    def test_private_voice_keeps_its_own_settings(self):
        with tempfile.TemporaryDirectory() as td:
            directory = Path(td)
            (directory / "reference.wav").write_bytes(b"synthetic test fixture")
            (directory / "voices.json").write_text(json.dumps({"voices": [{
                "id": "private-voice", "name": "Example Speaker", "file": "reference.wav",
                "kind": "personal", "expression": 0.6, "cfg": 0.65}]}))
            config = directory / "private.json"
            config.write_text(json.dumps({"presentation_forge": {"voices_dir": td}}))
            with patch.dict(os.environ, {"KIRO_CREW_PRIVATE_CONFIG": str(config)}), patch.object(podcast, "VOICE_DIR", directory / "uploaded"):
                req = podcast.validate(episode(speakers=[{"voice": "private-voice", "name": "Example Speaker"}]))
                self.assertEqual(req["format"], "solo")
                self.assertEqual((req["speakers"][0]["expression"], req["speakers"][0]["cfg"]), (0.6, 0.65))

    def test_rejects_bad_requests(self):
        five = [{"voice": v} for v in ("heart", "michael", "emma", "george", "bella")]
        for ep in [
            episode(speakers=[]), episode(speakers=five),
            episode(speakers=[{"voice": "heart"}, {"voice": "heart", "name": "Other"}]),
            episode(speakers=[{"voice": "heart", "name": "Sam"}, {"voice": "michael", "name": "sam"}]),
            episode(speakers=[{"voice": "nobody"}]),
            episode(minutes=0), episode(minutes=21), episode(expression=0.5),
            episode(sources={}),
            episode(sources={"urls": ["https://user:pw@example.com"]}),
            episode(sources={"repos": [str(Path.home())]}),
            episode(sources={"documents": ["/etc/hosts"]}),
        ]:
            with self.assertRaises(ValueError):
                podcast.validate(ep)

    def test_builtin_catalogue_files_exist(self):
        ids = {v["id"] for v in podcast.builtin_voices()}
        self.assertEqual(ids, {"heart", "michael", "emma", "bella", "george", "eric"})
        for v in podcast.builtin_voices():
            self.assertTrue(Path(v["ref"]).is_file(), v["id"])
            self.assertNotIn("ref", podcast.public(v))


class VoiceSafetyTests(unittest.TestCase):
    def test_remove_only_inside_voice_folder(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            good = base / "v_abcdef12"
            good.mkdir()
            (good / "reference.wav").write_bytes(b"x")
            outside = base / "keep"
            outside.mkdir()
            (outside / "file.txt").write_text("keep")
            with patch.object(podcast, "VOICE_DIR", base):
                podcast._remove_voice_folder(outside)
                podcast._remove_voice_folder(good)
            self.assertFalse(good.exists())
            self.assertTrue((outside / "file.txt").is_file())


class BackgroundFailureTests(unittest.IsolatedAsyncioTestCase):
    async def test_author_error_fails_without_rendering(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "pf_20261021_120000_abcd" / "out"
            out.mkdir(parents=True)
            req = podcast.validate(episode())
            (out / "request.json").write_text(json.dumps(req))

            async def fake_run(*a, **k):
                (out / "author-error.txt").write_text("No source could be read.")
                return "run1"

            spawn = SimpleNamespace(run=fake_run, is_done=lambda sid: True)
            job = {"jobId": "pf_20261021_120000_abcd", "outDir": str(out), "brief": {"episode": req},
                   "status": "queued", "outputs": []}
            render = AsyncMock()
            with patch.object(podcast, "JOBS", Path(td)), patch.object(podcast.demo, "command", render):
                await podcast.execute(SimpleNamespace(spawn=spawn), job)
            self.assertEqual(job["status"], "failed")
            self.assertIn("No source", job["error"])
            render.assert_not_awaited()

    async def test_invalid_script_gets_one_correction_then_fails(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "pf_20261021_120000_abcd" / "out"
            out.mkdir(parents=True)
            req = podcast.validate(episode())
            (out / "request.json").write_text(json.dumps(req))
            calls = []

            async def fake_run(prompt, **k):
                calls.append(prompt)
                (out / "podcast-script.json").write_text(json.dumps({"turns": [{"speaker": "s1", "text": "Hi there all."}]}))
                return "run" + str(len(calls))

            spawn = SimpleNamespace(run=fake_run, is_done=lambda sid: True)
            job = {"jobId": "pf_20261021_120000_abcd", "outDir": str(out), "brief": {"episode": req},
                   "status": "queued", "outputs": []}
            render = AsyncMock()
            with patch.object(podcast, "JOBS", Path(td)), patch.object(podcast.demo, "command", render):
                await podcast.execute(SimpleNamespace(spawn=spawn), job)
            self.assertEqual(len(calls), 2)
            self.assertIn("REJECTED", calls[1])
            self.assertEqual(job["status"], "failed")
            render.assert_not_awaited()

    def test_interrupted_job_is_retryable(self):
        with tempfile.TemporaryDirectory() as td:
            with patch.object(podcast, "JOBS", Path(td)):
                podcast.save({"jobId": "pf_20261021_120000_abcd", "status": "rendering", "outDir": td})
                jobs = podcast.list_jobs()
            self.assertEqual(jobs[0]["status"], "failed")
            self.assertIn("interrupted", jobs[0]["error"])


if __name__ == "__main__":
    unittest.main()
