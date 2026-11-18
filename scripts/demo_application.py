#!/usr/bin/env python3
"""Record a real application demo and narrate it locally. Heavy work stays out of the gateway."""
from __future__ import annotations
import argparse, hashlib, json, math, os, re, subprocess, sys, time
from pathlib import Path
from urllib.parse import urlparse, unquote

MODEL = "mlx-community/chatterbox-multilingual-v3"
ROOT = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(ROOT))
from backend.portable_assets import voice_reference
VOICES = ROOT / "assets" / "demo-voices"
ACTIONS = {"click", "fill", "press", "select", "wait", "goto", "expect"}
FORBIDDEN = re.compile(r"\b(delete|remove|purchase|pay|publish|send|terminate|reset|logout)\b", re.I)

def write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(path)

def run(args, timeout=180):
    p = subprocess.run([str(a) for a in args], capture_output=True, text=True, timeout=timeout)
    if p.returncode:
        raise RuntimeError(p.stderr[-2500:] or p.stdout[-2500:])
    return p.stdout

def target_url(value):
    p = urlparse(value)
    if p.scheme not in {"http", "https", "file"} or p.username or p.password:
        raise ValueError("Use an application http(s) URL or a local exported HTML file; do not put credentials in the URL.")
    if p.scheme == "file" and (p.netloc not in {"", "localhost"} or not Path(unquote(p.path)).is_file()):
        raise ValueError("Local application file not found.")
    if p.scheme != "file" and not p.hostname:
        raise ValueError("Application URL needs a host.")
    return value

def validate_plan(plan):
    beats = plan.get("beats")
    if not isinstance(beats, list) or not 1 <= len(beats) <= 24:
        raise ValueError("A demo needs 1–24 beats.")
    for b in beats:
        if b.get("speaker") not in {"Heart", "Michael"}:
            raise ValueError("Speakers must be Heart or Michael.")
        if not isinstance(b.get("text"), str) or not 1 <= len(b["text"].split()) <= 100:
            raise ValueError("Each beat needs 1–100 spoken words.")
        pause = b.get("pause", 1.5)
        if isinstance(pause, bool) or not isinstance(pause, (int, float)) or not math.isfinite(pause) or not 0.5 <= pause <= 8:
            raise ValueError("Observation pauses must be 0.5–8 seconds.")
        actions = b.get("actions", [])
        if not isinstance(actions, list) or len(actions) > 12:
            raise ValueError("Each beat allows at most 12 actions.")
        for a in actions:
            if not isinstance(a, dict) or a.get("type") not in ACTIONS:
                raise ValueError("Unsupported browser action.")
            if a["type"] != "goto" and a["type"] != "wait" and not (a.get("selector") or (a.get("role") and a.get("name"))):
                raise ValueError("Actions need a CSS selector or accessible role and name.")
            if a["type"] == "press" and a.get("key") not in {"Tab", "Escape", "ArrowDown", "ArrowUp", "ArrowLeft", "ArrowRight", "Space"}:
                raise ValueError("Only navigation keys are supported; use an explicit click for buttons.")
            if a["type"] == "wait" and (not isinstance(a.get("seconds", 1), (int, float)) or not 0 <= a.get("seconds", 1) <= 10):
                raise ValueError("Wait must be 0–10 seconds.")
    return plan

def safe_navigation(initial, dest):
    target_url(dest)
    a, b = urlparse(initial), urlparse(dest)
    if a.scheme == "file":
        base = Path(unquote(a.path)).resolve().parent
        p = Path(unquote(b.path)).resolve()
        if b.scheme != "file" or (p != base and base not in p.parents):
            raise ValueError("Demo navigation must remain inside the selected export.")
    elif (a.scheme, a.netloc) != (b.scheme, b.netloc):
        raise ValueError("Demo navigation must stay in the selected application's origin.")
    return dest

def act(page, action, initial):
    kind = action["type"]
    if kind == "goto":
        page.goto(safe_navigation(initial, action["url"]), wait_until="domcontentloaded")
        return
    if kind == "wait":
        page.wait_for_timeout(action.get("seconds", 1) * 1000)
        return
    loc = page.locator(action["selector"]) if action.get("selector") else page.get_by_role(action["role"], name=action["name"], exact=True)
    loc.wait_for(state="visible", timeout=10000)
    if kind == "expect":
        if action.get("text") and action["text"] not in loc.inner_text():
            raise ValueError("Expected visible result was not found.")
        return
    if kind == "click":
        label = (loc.inner_text() or "") + " " + (loc.get_attribute("aria-label") or "")
        if FORBIDDEN.search(label):
            raise ValueError("This action changes or sends important data. Use a safe demonstration screen instead.")
        loc.scroll_into_view_if_needed()
        box = loc.bounding_box()
        if box:
            page.mouse.move(box["x"] + box["width"]/2, box["y"] + box["height"]/2, steps=15)
        loc.click(timeout=10000)
    elif kind == "fill":
        loc.fill(str(action.get("value", "")))
    elif kind == "select":
        loc.select_option(str(action["value"]))
    elif kind == "press":
        loc.press(action["key"])
    safe_navigation(initial, page.url)

def browser_context(p, profile, video=None, headed=False):
    options = dict(headless=not headed, viewport={"width":1440,"height":1000}, accept_downloads=False)
    if video:
        options.update(record_video_dir=str(video), record_video_size={"width":1440,"height":1000})
    if Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome").is_file():
        options["channel"]="chrome"
    context = p.chromium.launch_persistent_context(str(profile), **options)
    context.set_default_timeout(10000)
    return context

def source_index(folder):
    if not folder:
        return []
    root = Path(folder).resolve()
    found = []
    for base, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in {".git", ".venv", "node_modules", "data", "dist", "build", "__pycache__"}]
        if len(Path(base).relative_to(root).parts) >= 4:
            dirs[:] = []
        for name in sorted(files):
            p = Path(base)/name
            if p.suffix in {".py", ".js", ".mjs", ".tsx", ".ts", ".md", ".html"} and not p.is_symlink():
                found.append(str(p))
            if len(found) >= 1500:
                return found
    return found

def probe(request, out, profile, actions=None):
    from playwright.sync_api import sync_playwright
    req = json.loads(Path(request).read_text())
    with sync_playwright() as p:
        context = browser_context(p, profile)
        page = context.new_page()
        try:
            page.goto(target_url(req["url"]), wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(700)
            for action in actions or []:
                validate_plan({"beats":[{"speaker":"Heart","text":"Inspect","actions":[action]}]})
                act(page, action, req["url"])
            data = page.evaluate("""() => ({
                title:document.title, url:location.href, text:document.body.innerText.slice(0,24000),
                controls:[...document.querySelectorAll('button,a,input,textarea,select,[role="button"]')].slice(0,200).map(e=>({
                    tag:e.tagName.toLowerCase(),id:e.id,role:e.getAttribute('role'),label:e.getAttribute('aria-label'),
                    text:(e.innerText||e.placeholder||'').slice(0,180),type:e.type,href:e.getAttribute('href')
                }))
            })""")
            data["source_files"] = source_index(req.get("source"))
            page.screenshot(path=str(out/"inspection.png"))
            write(out/"inspection.json", data)
        finally:
            context.close()

def synthesize(plan, out, expression):
    import numpy as np
    import mlx.core as mx
    from scipy.io import wavfile
    from mlx_audio.tts.utils import load_model
    model = load_model(MODEL)
    for i,b in enumerate(plan["beats"]):
        key = hashlib.sha256(json.dumps([b["text"],b["speaker"],expression,MODEL]).encode()).hexdigest()
        dest = out/f"voice-{i:02d}.wav"
        cache = out/f"voice-{i:02d}.json"
        if dest.is_file() and cache.is_file() and json.loads(cache.read_text()).get("key") == key:
            continue
        sr,a = wavfile.read(voice_reference(VOICES, b["speaker"].lower()))
        ref = mx.array(a.astype(np.float32)/32768)
        mx.random.seed(42+i)
        results = list(model.generate(text=b["text"], audio_prompt=ref,audio_prompt_sr=sr,
                       lang_code="en", exaggeration=expression,cfg_weight=0.3,max_new_tokens=1600,verbose=False))
        a = np.concatenate([np.array(r.audio).reshape(-1) for r in results])
        if not len(a) or not np.isfinite(a).all():
            raise ValueError("Speech generation returned invalid audio.")
        a *= min(0.1/max(float(np.sqrt(np.mean(a*a))),1e-8),0.89/max(float(np.max(np.abs(a))),1e-8))
        wavfile.write(dest, results[0].sample_rate,(a*32767).astype(np.int16))
        write(cache,{"key":key,"duration":len(a)/results[0].sample_rate})
        print("Narration",i+1,"/",len(plan["beats"]),flush=True)

def stamp(t, comma=False):
    ms=round(t*1000)
    return f"{ms//3600000:02}:{ms//60000%60:02}:{ms//1000%60:02}{',' if comma else '.'}{ms%1000:03}"

def render(request, plan_path, out, profile, expression):
    import numpy as np
    from scipy.io import wavfile
    from playwright.sync_api import sync_playwright
    if not 0.8 <= expression <= 1 or not math.isfinite(expression):
        raise ValueError("Expression must be between 0.8 and 1.")
    req=json.loads(Path(request).read_text())
    plan=validate_plan(json.loads(Path(plan_path).read_text()))
    synthesize(plan,out,expression)
    timing=[]; errors=[]
    with sync_playwright() as p:
        context=browser_context(p,profile,out/"capture")
        page=context.new_page()
        page.on("pageerror",lambda e: errors.append(str(e)[:1000]))
        page.on("dialog",lambda d:d.dismiss())
        try:
            page.goto(target_url(req["url"]),wait_until="domcontentloaded",timeout=30000)
            page.wait_for_timeout(500)
            t0=time.monotonic()
            for i,b in enumerate(plan["beats"]):
                for action in b.get("actions",[]):
                    act(page,action,req["url"])
                start=time.monotonic()-t0
                sr,a=wavfile.read(out/f"voice-{i:02d}.wav")
                duration=len(a)/sr
                timing.append({**b,"start":start,"speech_duration":duration})
                page.screenshot(path=str(out/f"beat-{i:02d}.png"))
                page.wait_for_timeout((duration+b.get("pause",1.5))*1000)
                print("Captured",i+1,"/",len(plan["beats"]),flush=True)
            total=time.monotonic()-t0
            video=page.video
        finally:
            context.close()
        raw=Path(video.path())
    if errors:
        raise ValueError("Application errors during capture: "+"; ".join(errors[:3]))
    rate=24000
    mix=np.zeros(round(total*rate),np.float32)
    for i,b in enumerate(timing):
        sr,a=wavfile.read(out/f"voice-{i:02d}.wav")
        if sr != rate: raise ValueError("Unexpected narration sample rate.")
        start=round(b["start"]*rate)
        mix[start:start+len(a)] = a.astype(np.float32)/32768
    wavfile.write(out/"narration.wav",rate,(mix*32767).astype(np.int16))
    raw_duration=float(run(["ffprobe","-v","error","-show_entries","format=duration","-of","csv=p=0",raw]).strip())
    pending=out/"demo.pending.mp4"
    run(["ffmpeg","-hide_banner","-nostdin","-y","-ss",max(0,raw_duration-total),"-i",raw,
         "-i",out/"narration.wav","-map","0:v:0","-map","1:a:0","-t",total,"-c:v","libx264",
         "-preset","fast","-crf","20","-pix_fmt","yuv420p","-c:a","aac","-b:a","160k","-movflags","+faststart",pending],300)
    run(["ffmpeg","-v","error","-nostdin","-i",pending,"-f","null","-"],120)
    cues=[f"{i+1}\n{stamp(b['start'])} --> {stamp(b['start']+b['speech_duration'])}\n{b['speaker']}: {b['text']}" for i,b in enumerate(timing)]
    (out/"captions.vtt").write_text("WEBVTT\n\n"+"\n\n".join(cues)+"\n")
    (out/"script.txt").write_text("\n\n".join(f"{b['speaker']}: {b['text']}" for b in timing))
    write(out/"capture-report.json",{"duration":total,"beats":timing,"errors":errors,"expression":expression,"video_source":str(raw)})
    pending.replace(out/"demo.mp4")
    print("DONE",out/"demo.mp4",flush=True)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command",choices=["probe","render","login","validate"])
    parser.add_argument("--request",type=Path)
    parser.add_argument("--plan",type=Path)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--profile",type=Path)
    parser.add_argument("--actions",type=Path)
    parser.add_argument("--expression",type=float,default=0.8)
    args=parser.parse_args()
    args.out.mkdir(parents=True,exist_ok=True)
    profile=args.profile or ROOT/"data"/"demo-browser"
    if args.command=="validate":
        validate_plan(json.loads(args.plan.read_text())); print("Plan valid"); return
    if args.command=="probe":
        probe(args.request,args.out,profile,json.loads(args.actions.read_text()) if args.actions else None)
    elif args.command=="render":
        render(args.request,args.plan,args.out,profile,args.expression)
    else:
        from playwright.sync_api import sync_playwright
        req=json.loads(args.request.read_text())
        with sync_playwright() as p:
            context=browser_context(p,profile,headed=True)
            page=context.new_page();page.goto(target_url(req["url"]),timeout=30000)
            try:
                while context.pages: page.wait_for_timeout(500)
            except Exception:
                pass
            finally:
                context.close()
if __name__=="__main__":
    main()
