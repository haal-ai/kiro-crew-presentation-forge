"""podcast_research.py — find podcast episodes about a subject and collect their transcripts,
so an agent can analyse what is said and turn the analysis into a deck.

This is the podcast twin of youtube_research.py. It writes the SAME output shape, so the
analysis + deck steps are identical. The difference is the source: a podcast is audio on a
public RSS feed, not captions on a web page. Spotify itself is DRM and cannot be downloaded,
so a Spotify show/episode URL is RESOLVED to the show's public RSS feed (Apple iTunes search
API, public, no key), and everything after that works from the feed.

Transcript, cheapest source first:
    1. an RSS <podcast:transcript> tag (free, instant) when the publisher provides one;
    2. a transcript URL in the show notes (e.g. "Transcript: https://...");
    3. download the episode MP3 and run OpenAI Whisper locally (no API, no cloud).

Usage:
    # One episode you name (any Spotify / Apple / RSS episode URL, or an RSS feed + title match)
    python podcast_research.py --url https://open.spotify.com/episode/XXXX --out research/garry-tan

    # Research a whole show on a subject: match episode titles / notes, keep the best N
    python podcast_research.py --show https://open.spotify.com/show/YYYY \\
        --subject "AI agents" --must-include agent --max-episodes 6 --out research/ai-agents

    # Give the RSS feed straight away (skips the Spotify->RSS resolve)
    python podcast_research.py --feed https://rss2.flightcast.com/zzz.xml --latest 3 --out research/latest

Outputs (in --out, same names as youtube_research.py):
    episodes.jsonl          one line per checked episode: id, url, title, show, date, duration,
                            status (OK / NO-TRANSCRIPT / SKIPPED: reason), words, transcript_source
    transcripts/<id>.txt    header + transcript in ~30 s paragraphs "[M:SS] text"
    sources.md              table of the episodes that have a transcript (cite these in the deck)

Network: TLS uses the OS trust store (truststore) so a corporate proxy with its own root CA
works WITHOUT turning verification off. --insecure turns it off and is a last resort.

Requirements: requests, truststore (both already in the forge venv). Whisper + ffmpeg are
needed ONLY for episodes with no text transcript; the tool says so and skips Whisper with
--no-whisper.
"""
from __future__ import annotations

import argparse
import html
import json
import re
import ssl
import subprocess
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

_ITUNES_SEARCH = "https://itunes.apple.com/search"
_ITUNES_LOOKUP = "https://itunes.apple.com/lookup"
_PODCAST_NS = "https://podcastindex.org/namespace/1.0"
_ITUNES_NS = "http://www.itunes.com/dtds/podcast-1.0.dtd"


# ===========================================================================
# Pure helpers (no network — unit-testable)
# ===========================================================================

def spotify_kind(url: str) -> tuple[str, str] | None:
    """('show'|'episode', id) from a Spotify open.spotify.com URL, else None."""
    m = re.search(r"open\.spotify\.com/(show|episode)/([A-Za-z0-9]+)", url)
    return (m.group(1), m.group(2)) if m else None


def is_feed_url(url: str) -> bool:
    return bool(re.search(r"\.(xml|rss)(\?|$)", url)) or "/rss" in url or "feeds." in url


def fmt_clock(seconds: float) -> str:
    total = int(seconds or 0)
    hours, rest = divmod(total, 3600)
    minutes, sec = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{sec:02d}" if hours else f"{minutes}:{sec:02d}"


def slug_id(text: str) -> str:
    """Short stable id from an episode guid/title for file names."""
    s = re.sub(r"[^A-Za-z0-9]+", "-", (text or "").strip()).strip("-").lower()
    return (s[:48] or "episode")


def strip_html(text: str) -> str:
    text = text or ""
    # Drop <script>/<style> blocks and @font-face / :root CSS before tag removal.
    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", text)
    text = re.sub(r"(?is)@font-face\s*\{.*?\}", " ", text)
    text = re.sub(r"(?is):root\s*\{.*?\}", " ", text)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def clean_transcript_text(text: str) -> str:
    """Trim site boilerplate: start at a 'Transcript' marker, stop at common footers."""
    m = re.search(r"\bTranscript\b", text)
    if m and m.start() < len(text) * 0.6:
        text = text[m.end():].lstrip(" :\u2014-")
    for stop in ("Thanks for reading!", "Subscribe for free", "Discussion about this post",
                 "Ready for more?", "Comments Restacks"):
        i = text.find(stop)
        if i > 400:
            text = text[:i]
    return text.strip()


def find_transcript_url(notes: str) -> str | None:
    """A 'Transcript: https://...' link in show notes, if any."""
    m = re.search(r"transcript[:\s]+(https?://\S+)", notes or "", re.I)
    if m:
        return m.group(1).rstrip(".,);")
    return None


def group_paragraphs(segments: list[dict], seconds: float = 30.0) -> list[tuple[float, str]]:
    """Join short pieces into ~*seconds* paragraphs. Segment: {'start', 'text'}."""
    paragraphs: list[tuple[float, str]] = []
    start: float | None = None
    words: list[str] = []
    for seg in segments:
        text = re.sub(r"\s+", " ", str(seg.get("text", "")).replace("\n", " ")).strip()
        if not text:
            continue
        if start is None:
            start = seg["start"]
        elif seg["start"] - start >= seconds:
            paragraphs.append((start, " ".join(words)))
            start, words = seg["start"], []
        words.append(text)
    if start is not None and words:
        paragraphs.append((start, " ".join(words)))
    return paragraphs


def format_transcript(meta: dict, segments: list[dict] | None, plain: str | None, source: str) -> str:
    lines = [
        f"# {meta.get('title') or meta['id']}",
        f"show: {meta.get('show') or '?'} | date: {meta.get('date') or '?'} | "
        f"length: {fmt_clock(meta.get('duration') or 0)} | source: {source}",
        f"url: {meta.get('url') or '?'}",
        "",
    ]
    if segments:
        lines += [f"[{fmt_clock(start)}] {text}" for start, text in group_paragraphs(segments)]
    elif plain:
        # No timestamps available (plain-text transcript / show notes): wrap into paragraphs.
        for para in re.split(r"\n\s*\n", plain.strip()):
            para = re.sub(r"\s+", " ", para).strip()
            if para:
                lines.append(para)
                lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def check_filters(meta: dict, *, min_duration: int = 0, max_duration: int = 0,
                  must_include: list[str] | None = None) -> str | None:
    title = (meta.get("title") or "").lower()
    notes = (meta.get("notes") or "").lower()
    if must_include and not any(w.lower() in title or w.lower() in notes for w in must_include):
        return "title/notes have none of --must-include"
    dur = meta.get("duration")
    if dur is not None:
        if min_duration and dur < min_duration:
            return f"shorter than {min_duration}s"
        if max_duration and dur > max_duration:
            return f"longer than {max_duration}s"
    return None


def sources_markdown(rows: list[dict], subject: str) -> str:
    lines = [
        f"# Sources — {subject}",
        "",
        "| # | Episode | Show | Date | Length | Transcript | Link |",
        "|---|---|---|---|---|---|---|",
    ]
    for i, r in enumerate(rows, 1):
        title = (r.get("title") or r["id"]).replace("|", "/")
        lines.append(
            f"| {i} | {title} | {(r.get('show') or '?').replace('|', '/')} | {r.get('date') or '?'} "
            f"| {fmt_clock(r.get('duration') or 0)} | {r.get('transcript_source') or '?'} "
            f"| [listen]({r.get('url') or '#'}) |"
        )
    return "\n".join(lines) + "\n"


# ===========================================================================
# Network
# ===========================================================================

class Net:
    def __init__(self, insecure: bool) -> None:
        self.insecure = insecure
        if insecure:
            print("WARNING: --insecure: TLS certificates are NOT checked.", file=sys.stderr)
            self.ctx = ssl.create_default_context()
            self.ctx.check_hostname = False
            self.ctx.verify_mode = ssl.CERT_NONE
        else:
            try:
                import truststore  # type: ignore
                truststore.inject_into_ssl()
            except ImportError:
                print("NOTE: truststore not installed; using Python's own CA list.", file=sys.stderr)
            self.ctx = ssl.create_default_context()

    def _open(self, url: str, timeout: int = 60):
        req = urllib.request.Request(url, headers={"User-Agent": "podcast-research/1.0"})
        return urllib.request.urlopen(req, context=self.ctx, timeout=timeout)

    def get_text(self, url: str) -> str:
        with self._open(url) as resp:
            return resp.read().decode("utf-8", "replace")

    def get_json(self, url: str) -> dict:
        with self._open(url) as resp:
            return json.loads(resp.read())

    def download(self, url: str, dest: Path) -> None:
        with self._open(url, timeout=600) as resp, dest.open("wb") as fh:
            while chunk := resp.read(1 << 16):
                fh.write(chunk)


# ===========================================================================
# Resolve Spotify -> RSS feed
# ===========================================================================

def _og_title(net: Net, spotify_url: str) -> str | None:
    """Scrape the og:title / og:description from a Spotify page (title to search Apple with)."""
    try:
        page = net.get_text(spotify_url)
    except Exception as exc:  # noqa: BLE001
        print(f"  spotify page fetch failed: {str(exc)[:120]}", file=sys.stderr)
        return None
    for prop in ("og:title", "twitter:title"):
        m = re.search(rf'<meta[^>]+property="{prop}"[^>]+content="([^"]+)"', page) \
            or re.search(rf'<meta[^>]+name="{prop}"[^>]+content="([^"]+)"', page)
        if m:
            return html.unescape(m.group(1))
    return None


def resolve_feed(net: Net, *, show_url: str | None, episode_url: str | None,
                 feed_url: str | None, show_name: str | None) -> tuple[str, str | None]:
    """Return (feed_url, wanted_episode_title). Resolves Spotify via Apple search."""
    if feed_url:
        return feed_url, None
    name = show_name
    wanted_title = None
    target = show_url or episode_url
    if target:
        og = _og_title(net, target)
        if og and spotify_kind(target) and spotify_kind(target)[0] == "episode":
            wanted_title = og  # episode page og:title is the episode title
            # the og:description / page also names the show, but the episode title is enough
        if not name:
            # Use the og:title as the Apple search term (show name for a show, episode for an episode).
            name = og
    if not name:
        raise SystemExit("could not determine the show; pass --show-name or --feed")
    data = net.get_json(f"{_ITUNES_SEARCH}?{urllib.parse.urlencode({'term': name, 'entity': 'podcast', 'limit': 5})}")
    results = data.get("results") or []
    if not results:
        raise SystemExit(f"Apple search found no podcast for '{name}' — pass --feed with the RSS URL")
    feed = results[0].get("feedUrl")
    print(f"[resolve] '{name}' -> {results[0].get('collectionName')} | {feed}")
    if not feed:
        raise SystemExit("Apple result had no feedUrl — pass --feed with the RSS URL")
    return feed, wanted_title


# ===========================================================================
# Parse the RSS feed
# ===========================================================================

def _dur_seconds(text: str | None) -> int | None:
    if not text:
        return None
    text = text.strip()
    if text.isdigit():
        return int(text)
    parts = text.split(":")
    try:
        parts = [int(p) for p in parts]
    except ValueError:
        return None
    sec = 0
    for p in parts:
        sec = sec * 60 + p
    return sec


def parse_feed(xml_text: str) -> tuple[str, list[dict]]:
    """Return (show_title, episodes[]). Each episode: id,title,notes,date,duration,audio_url,transcript_url."""
    root = ET.fromstring(xml_text)
    channel = root.find("channel") or root
    show_title = (channel.findtext("title") or "").strip()
    episodes: list[dict] = []
    for item in channel.findall("item"):
        title = (item.findtext("title") or "").strip()
        guid = (item.findtext("guid") or title).strip()
        notes = strip_html(item.findtext("description") or
                           item.findtext(f"{{{_ITUNES_NS}}}summary") or "")
        enc = item.find("enclosure")
        audio = enc.get("url") if enc is not None else None
        date = (item.findtext("pubDate") or "").strip()
        dur = _dur_seconds(item.findtext(f"{{{_ITUNES_NS}}}duration"))
        # <podcast:transcript> tag (preferred free transcript)
        t_url = None
        for tr in item.findall(f"{{{_PODCAST_NS}}}transcript"):
            if tr.get("url"):
                t_url = tr.get("url")
                break
        episodes.append({
            "id": slug_id(guid),
            "title": title,
            "notes": notes,
            "date": _short_date(date),
            "duration": dur,
            "audio_url": audio,
            "transcript_url": t_url or find_transcript_url(notes),
            "url": _episode_link(item) or audio,
        })
    return show_title, episodes


def _episode_link(item) -> str | None:
    link = (item.findtext("link") or "").strip()
    return link or None


def _short_date(pub: str) -> str:
    m = re.search(r"(\d{1,2})\s+(\w{3})\s+(\d{4})", pub)
    if m:
        months = {m: i for i, m in enumerate(
            ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}
        mon = months.get(m.group(2)[:3], 0)
        return f"{m.group(3)}-{mon:02d}-{int(m.group(1)):02d}" if mon else pub[:16]
    return pub[:16]


# ===========================================================================
# Transcript sources
# ===========================================================================

def _parse_vtt_srt(text: str) -> list[dict]:
    """Parse WebVTT / SRT cue text into {'start','text'} segments."""
    segs: list[dict] = []
    blocks = re.split(r"\n\s*\n", text)
    ts = re.compile(r"(\d{1,2}):(\d{2}):(\d{2})[.,](\d{3})")
    for b in blocks:
        times = ts.findall(b)
        if not times:
            continue
        h, mnt, s, ms = times[0]
        start = int(h) * 3600 + int(mnt) * 60 + int(s) + int(ms) / 1000
        body = "\n".join(ln for ln in b.splitlines()
                         if "-->" not in ln and not ln.strip().isdigit() and not ln.startswith("WEBVTT"))
        body = body.strip()
        if body:
            segs.append({"start": start, "text": body})
    return segs


def _parse_json_transcript(text: str) -> list[dict] | None:
    try:
        data = json.loads(text)
    except Exception:  # noqa: BLE001
        return None
    segs = data.get("segments") if isinstance(data, dict) else None
    if not isinstance(segs, list):
        return None
    out = []
    for s in segs:
        if "startTime" in s or "start" in s:
            start = s.get("startTime", s.get("start"))
            if isinstance(start, str) and start.endswith("s"):
                start = float(start[:-1])
            out.append({"start": float(start or 0), "text": s.get("body") or s.get("text") or ""})
    return out or None


def fetch_text_transcript(net: Net, url: str) -> tuple[list[dict] | None, str | None, str] | None:
    """Return (segments, plain_text, source). Handles vtt/srt/json/plain-html."""
    try:
        raw = net.get_text(url)
    except Exception as exc:  # noqa: BLE001
        print(f"  transcript url failed: {str(exc)[:120]}", file=sys.stderr)
        return None
    low = url.lower()
    if low.endswith((".vtt", ".srt")) or "WEBVTT" in raw[:64] or "-->" in raw[:2000]:
        segs = _parse_vtt_srt(raw)
        if segs:
            return segs, None, "rss-transcript(vtt/srt)"
    if low.endswith(".json") or raw.lstrip().startswith("{"):
        segs = _parse_json_transcript(raw)
        if segs:
            return segs, None, "rss-transcript(json)"
    plain = strip_html(raw)
    if len(plain) > 400:  # a real transcript page, not a stub
        return None, clean_transcript_text(plain), "web-transcript"
    return None


def whisper_transcribe(net: Net, episode: dict, workdir: Path, model_name: str) -> tuple[list[dict], str] | None:
    """Download the MP3 and run local Whisper. Returns (segments, source)."""
    audio = episode.get("audio_url")
    if not audio:
        return None
    try:
        import whisper  # type: ignore
    except ImportError:
        print("  whisper not installed; cannot transcribe audio", file=sys.stderr)
        return None
    mp3 = workdir / f"{episode['id']}.mp3"
    if not mp3.exists():
        print(f"  downloading audio ({fmt_clock(episode.get('duration') or 0)}) ...")
        try:
            net.download(audio, mp3)
        except Exception as exc:  # noqa: BLE001
            print(f"  audio download failed: {str(exc)[:120]}", file=sys.stderr)
            return None
    print(f"  transcribing with Whisper '{model_name}' (local, no cloud) ...")
    model = whisper.load_model(model_name)
    result = model.transcribe(str(mp3), verbose=False)
    segs = [{"start": float(s["start"]), "text": s["text"].strip()} for s in result.get("segments", [])]
    return (segs, f"whisper-{model_name}") if segs else None


# ===========================================================================
# Main
# ===========================================================================

def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = p.add_argument_group("source (give one)")
    src.add_argument("--url", help="A single episode URL (Spotify / Apple / RSS episode page)")
    src.add_argument("--show", help="A show URL (Spotify / Apple) to research across episodes")
    src.add_argument("--feed", help="RSS feed URL directly (skips the Spotify->RSS resolve)")
    src.add_argument("--show-name", help="Show name to search Apple with, if a URL cannot be scraped")
    p.add_argument("--out", required=True, help="Output folder")
    p.add_argument("--subject", help="What the research is about (used in sources.md and the deck)")
    p.add_argument("--must-include", action="append", default=[],
                   help="Episode title/notes must contain one of these (repeatable, case-insensitive)")
    p.add_argument("--latest", type=int, default=0, help="Only the N most recent episodes")
    p.add_argument("--min-duration", type=int, default=0, help="Seconds")
    p.add_argument("--max-duration", type=int, default=0, help="Seconds; 0 = no limit")
    p.add_argument("--max-episodes", type=int, default=6, help="Stop after this many transcripts (default 6)")
    p.add_argument("--whisper-model", default="base", help="Whisper model: tiny/base/small/medium (default base)")
    p.add_argument("--no-whisper", action="store_true", help="Never transcribe audio; text transcripts only")
    p.add_argument("--insecure", action="store_true", help="Do not check TLS certificates (last resort)")
    args = p.parse_args()

    if not (args.url or args.show or args.feed):
        p.error("give --url (one episode), --show (research a show) or --feed (RSS URL)")

    out = Path(args.out).expanduser().resolve()
    (out / "transcripts").mkdir(parents=True, exist_ok=True)
    audio_dir = out / "audio"
    net = Net(args.insecure)

    feed_url, wanted_title = resolve_feed(
        net, show_url=args.show, episode_url=args.url, feed_url=args.feed, show_name=args.show_name)
    show_title, episodes = parse_feed(net.get_text(feed_url))
    print(f"[feed] {show_title}: {len(episodes)} episode(s)")

    # Choose which episodes to process.
    if wanted_title:
        norm = re.sub(r"\s+", " ", wanted_title.lower()).strip()
        picked = [e for e in episodes if norm in re.sub(r"\s+", " ", e["title"].lower())] or \
                 [e for e in episodes if any(w in e["title"].lower() for w in norm.split()[:3])]
        if not picked:
            raise SystemExit(f"episode '{wanted_title}' not found in the feed — pass --feed + --must-include")
        episodes = picked[:1]
    else:
        if args.must_include:
            episodes = [e for e in episodes if check_filters(e, must_include=args.must_include) is None]
        if args.latest:
            episodes = episodes[:args.latest]

    rows: list[dict] = []
    kept: list[dict] = []
    index = out / "episodes.jsonl"
    index.write_text("", encoding="utf-8")

    for ep in episodes:
        if len(kept) >= args.max_episodes:
            break
        for k in ("show",):
            ep.setdefault(k, show_title)
        ep["show"] = show_title
        reason = check_filters(ep, min_duration=args.min_duration, max_duration=args.max_duration)
        row = {k: ep.get(k) for k in ("id", "title", "show", "date", "duration", "url")}
        if reason:
            row["status"] = f"SKIPPED: {reason}"
            print(f"[skip] {ep['title'][:50]} -> {reason}")
            rows.append(row)
            _append(index, row)
            continue

        print(f"[episode] {ep['title'][:60]}")
        path = out / "transcripts" / f"{ep['id']}.txt"
        segments = plain = None
        source = None
        if path.exists():
            source = "cached"
        else:
            if ep.get("transcript_url"):
                got = fetch_text_transcript(net, ep["transcript_url"])
                if got:
                    segments, plain, source = got
            if segments is None and plain is None and not args.no_whisper:
                audio_dir.mkdir(exist_ok=True)
                got = whisper_transcribe(net, ep, audio_dir, args.whisper_model)
                if got:
                    segments, source = got
            if segments is None and plain is None and ep.get("notes") and len(ep["notes"]) > 300:
                plain, source = ep["notes"], "show-notes"  # last resort: structured notes

        if source == "cached":
            row["status"], row["transcript_source"] = "OK", "cached"
        elif segments or plain:
            path.write_text(format_transcript(ep, segments, plain, source), encoding="utf-8")
            row["status"], row["transcript_source"] = "OK", source
        else:
            row["status"] = "NO-TRANSCRIPT"

        if row["status"] == "OK":
            row["words"] = len(path.read_text(encoding="utf-8").split())
            kept.append(row)
        print(f"  -> {row['status']}" + (f" ({row.get('words')} words, {row.get('transcript_source')})"
                                          if row.get("words") else ""))
        rows.append(row)
        _append(index, row)

    (out / "sources.md").write_text(
        sources_markdown(kept, args.subject or show_title or "selected episodes"), encoding="utf-8")
    print(f"\n[done] {len(kept)} transcript(s), {len(rows)} episode(s) checked -> {out}")
    print(f"       read {out / 'sources.md'} and {out / 'transcripts'}/*.txt")
    if not kept:
        sys.exit(2)


def _append(index: Path, row: dict) -> None:
    with index.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
