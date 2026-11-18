"""The worker's prompt and resources resolve below the current user's home."""
import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]


def test_shipped_worker_resolves_in_another_home(tmp_path, monkeypatch):
    home = tmp_path / "colleague home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    agent = json.loads((ROOT / "agents/presentation-forge.json").read_text())
    # The host prompt loader calls Path(...).expanduser(); its resource loader
    # evaluates file:// globs against Path.home().
    prompt = Path(agent["prompt"].removeprefix("file://")).expanduser()
    assert prompt.is_relative_to(home)
    for resource in agent["resources"]:
        relative = resource.removeprefix("file://")
        assert not Path(relative).is_absolute()
        target = home / relative
        suffix = str(target.relative_to(home / ".kiro/crew/apps/presentation-forge"))
        assert (ROOT / suffix).is_file(), suffix
    prompt_suffix = prompt.relative_to(home / ".kiro/crew/apps/presentation-forge")
    assert (ROOT / prompt_suffix).is_file()


def test_renderer_updates_without_replacing_persisted_data(tmp_path):
    installed = tmp_path / "presentation-forge"
    old = installed / "data/vendor/presentation-forge/render-presentation-slide/tools/render_html.py"
    old.parent.mkdir(parents=True)
    old.write_text("old renderer")
    shutil.copytree(ROOT / "vendor", installed / "vendor")
    shutil.copytree(ROOT / "skills", installed / "skills")
    current = installed / "vendor/presentation-forge/render-presentation-slide/tools/render_html.py"
    assert current.read_bytes() == (ROOT / "vendor/presentation-forge/render-presentation-slide/tools/render_html.py").read_bytes()
    assert old.read_text() == "old renderer"
    agent = json.loads((ROOT / "agents/presentation-forge.json").read_text())
    for resource in [agent["prompt"], *agent["resources"]]:
        suffix = resource.removeprefix("file://").removeprefix("~/.kiro/crew/apps/presentation-forge/").removeprefix(".kiro/crew/apps/presentation-forge/")
        assert (installed / suffix).is_file()
