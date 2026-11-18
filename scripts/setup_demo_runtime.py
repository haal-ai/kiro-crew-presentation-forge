#!/usr/bin/env python3
"""Prepare the optional local demo runtime, independently of the deck renderer."""
from pathlib import Path
import platform, shutil, subprocess, sys, os
ROOT=Path(__file__).resolve().parents[1]
def run(args):
    subprocess.run([str(a) for a in args],check=True,timeout=600,env=dict(os.environ,NODE_USE_SYSTEM_CA="1"))
if __name__=="__main__":
    if platform.system()!="Darwin" or platform.machine()!="arm64":
        raise SystemExit("Local Chatterbox narration currently needs an Apple Silicon Mac.")
    env=ROOT/"data/demo-runtime/.venv"
    uv=shutil.which("uv")
    if not (env/"bin/python").is_file():
        run([uv,"venv","--python","3.12",env] if uv else [sys.executable,"-m","venv",env])
    py=env/"bin/python"
    req=ROOT/"scripts/requirements-demo.txt"
    run([uv,"pip","install","--python",py,"-r",req] if uv else [py,"-m","pip","install","-r",req])
    if not Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome").is_file():
        run([py,"-m","playwright","install","chromium"])
    run([py,"-m","playwright","install","ffmpeg"])
    run([py,"-c","import mlx_audio,numpy,scipy; from playwright.sync_api import sync_playwright"])
    (env.parent/"ready.json").write_text('{"ready":true}\n')
    print("Local demo runtime ready.",flush=True)
