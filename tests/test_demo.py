"""Focused validation and failure-path tests for application demos."""
import asyncio, importlib.util, json, os, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, AsyncMock
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("demo_tool",ROOT/"scripts/demo_application.py")
tool=importlib.util.module_from_spec(spec);spec.loader.exec_module(tool)
import sys
sys.path.insert(0,str(ROOT))
from backend import demo

class ValidationTests(unittest.TestCase):
    def test_expression_floor_and_finite_values(self):
        for n in [0.5,float("nan"),float("inf"),1.01]:
            with self.assertRaises(ValueError):
                demo.validate({"demo":{"url":"http://localhost:8000","goal":"Explain the learner","expression":n}})
        self.assertEqual(demo.validate({"demo":{"url":"http://localhost:8000","goal":"Explain the learner"}})["expression"],0.8)

    def test_no_credentials_or_home_wide_source(self):
        for body in [
            {"url":"https://user:password@example.com","goal":"Explain"},
            {"url":"https://example.com","goal":"Explain","source":str(Path.home())},
            {"url":"javascript:alert(1)","goal":"Explain"},
        ]:
            with self.assertRaises(ValueError): demo.validate({"demo":body})

    def test_navigation_stays_in_application(self):
        self.assertEqual(tool.safe_navigation("http://localhost:8000/app","http://localhost:8000/help"),"http://localhost:8000/help")
        with self.assertRaises(ValueError): tool.safe_navigation("http://localhost:8000/app","https://example.com")
        with self.assertRaises(ValueError): tool.safe_navigation("file:///demo/course/watch.html","file:///demo/private.html")

    def test_only_supported_actions_and_keys(self):
        for action in [{"type":"eval","code":"arbitrary"},{"type":"press","selector":"body","key":"Enter"},{"type":"wait","seconds":60}]:
            with self.assertRaises(ValueError):
                tool.validate_plan({"beats":[{"speaker":"Heart","text":"A short explanation.","actions":[action]}]})
        tool.validate_plan({"beats":[{"speaker":"Michael","text":"What happens next?","actions":[{"type":"click","role":"button","name":"Explain"}]}]})

    def test_destructive_button_is_not_clicked(self):
        class Locator:
            def wait_for(self,**kw): pass
            def inner_text(self): return "Delete project"
            def get_attribute(self,name): return None
            def click(self,**kw): raise AssertionError("Must not click")
        page=SimpleNamespace(locator=lambda s:Locator())
        with self.assertRaises(ValueError): tool.act(page,{"type":"click","selector":"#delete"},"https://example.com")

class BackgroundFailureTests(unittest.IsolatedAsyncioTestCase):
    async def test_failed_probe_does_not_spawn_or_mark_done(self):
        parent=Path(os.environ.get("PF_DEMO_TEST_ROOT",str(ROOT/"data/demo-runtime/tests")))
        parent.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=parent) as td:
            out=Path(td)/"out";out.mkdir()
            job={"jobId":"pf_20261019_120000_abcd","outDir":str(out),"brief":{"demo":{"url":"http://localhost","expression":0.8}},"status":"queued","outputs":[]}
            spawn=SimpleNamespace(run=AsyncMock(),is_done=lambda sid:True)
            with patch.object(demo,"JOBS",Path(td)),patch.object(demo,"command",AsyncMock(side_effect=RuntimeError("Sign in required"))):
                await demo.execute(SimpleNamespace(spawn=spawn),job)
            self.assertEqual(job["status"],"failed")
            self.assertIn("Sign in required",job["error"])
            spawn.run.assert_not_awaited()
            self.assertEqual(job["outputs"],[])

    async def test_interrupted_job_is_visible_as_retryable_failure(self):
        parent=Path(os.environ.get("PF_DEMO_TEST_ROOT",str(ROOT/"data/demo-runtime/tests")))
        parent.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=parent) as td:
            job={"jobId":"pf_20261019_120000_abcd","status":"rendering"}
            with patch.object(demo,"JOBS",Path(td)):
                demo.save(job)
                loaded=demo.list_jobs()
            self.assertEqual(loaded[0]["status"],"failed")
            self.assertIn("interrupted",loaded[0]["error"])

if __name__=="__main__":
    unittest.main()
