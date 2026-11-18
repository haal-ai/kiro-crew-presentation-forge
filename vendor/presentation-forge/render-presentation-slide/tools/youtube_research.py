"""youtube_research.py — find YouTube videos about a subject and collect their transcripts,
so an agent can analyse what people say and turn the analysis into a deck.

Usage:
    # Search a subject (several phrasings help), keep recent and popular videos
    python youtube_research.py --subject "Kiro IDE" --query "Kiro AWS agentic IDE review" \\
        --days 30 --min-views 1000 --max-videos 12 --out research/kiro-ide

    # Only titles that really are about the subject
    python youtube_research.py --subject "Jev AI" --must-include jev --must-include typesafe \\
        --out research/jev

    # Fixed list of videos (no search)
    python youtube_research.py --url https://www.youtube.com/watch?v=XXXXXXXXXXX --url YYYYYYYYYYY \\
        --out research/picked

Outputs (in --out):
    videos.jsonl            one line per checked video: id, url, title, channel, upload_date, views,
                            duration, query, status (OK / NO-TRANSCRIPT / SKIPPED: reason), words
    transcripts/<id>.txt    header + transcript in ~30 s paragraphs "[M:SS] text"
    sources.md              table of the videos that have a transcript (cite these in the deck)

Only captions are used (uploaded or YouTube auto-captions): nothing is downloaded and no
speech-to-text model is needed. A video without captions is reported as NO-TRANSCRIPT.

Network: TLS is checked against the operating system's trust store (truststore), so a
corporate proxy that installs its own root CA works WITHOUT turning verification off.
--insecure turns verification off and is a last resort.

Requirements: pip install -r requirements-research.txt (yt-dlp, youtube-transcript-api, truststore)
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import ssl
import sys
import urllib.parse
import urllib.request
from pathlib import Path

# Player clients that work without a GVS PO token (the iOS client needs one since 2025).
_YT_PLAYER_CLIENTS = ["android_vr", "web_creator"]
# YouTube search filters "videos only, uploaded within ..." (the sort-by-date filter is
# no longer honoured by YouTube, the upload-date filters are).
_UPLOAD_FILTERS = [(1, "EgQIAhAB"), (7, "EgQIAxAB"), (31, "EgQIBBAB"), (366, "EgQIBRAB")]


def upload_filter(days: int) -> str | None:
    """Smallest YouTube upload-date search filter that covers *days* (None: no filter)."""
    for limit, sp in _UPLOAD_FILTERS:
        if days and days <= limit:
            return sp
    return None


# ===========================================================================
# Pure helpers (covered by test_youtube_research.py)
# ===========================================================================

_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_URL_ID_RE = re.compile(
    r"(?:youtube\.com/(?:watch\?(?:.*&)?v=|embed/|shorts/|live/)|youtu\.be/)([A-Za-z0-9_-]{11})"
)


def extract_video_id(text: str) -> str | None:
    """Return the 11-character video id from a YouTube URL or a bare id."""
    text = text.strip()
    if _ID_RE.match(text):
        return text
    match = _URL_ID_RE.search(text)
    return match.group(1) if match else None


def lang_candidates(language: str) -> list[str]:
    """Prioritised caption language codes, e.g. 'en' -> ['en', 'en-US', 'en-GB', 'en-AU']."""
    base = language.split("-")[0]
    out = [language]
    if base != language:
        out.append(base)
    for region in ("US", "GB", "AU"):
        code = f"{base}-{region}"
        if code not in out:
            out.append(code)
    return out


def fmt_clock(seconds: float) -> str:
    total = int(seconds)
    hours, rest = divmod(total, 3600)
    minutes, sec = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{sec:02d}" if hours else f"{minutes}:{sec:02d}"


def fmt_date(yyyymmdd: str | None) -> str:
    if not yyyymmdd or len(yyyymmdd) != 8:
        return "?"
    return f"{yyyymmdd[:4]}-{yyyymmdd[4:6]}-{yyyymmdd[6:]}"


def parse_json3(data: dict) -> list[dict]:
    """YouTube json3 caption track -> ``[{"start", "end", "text"}]``."""
    segments: list[dict] = []
    for event in data.get("events", []):
        text = "".join(seg.get("utf8", "") for seg in event.get("segs", []) or []).strip()
        if not text:
            continue
        start = event.get("tStartMs", 0) / 1000.0
        segments.append({"start": start, "end": start + event.get("dDurationMs", 2000) / 1000.0, "text": text})
    return segments


def group_paragraphs(segments: list[dict], seconds: float = 30.0) -> list[tuple[float, str]]:
    """Join short caption pieces into paragraphs of about *seconds* each."""
    paragraphs: list[tuple[float, str]] = []
    start: float | None = None
    words: list[str] = []
    for seg in segments:
        text = re.sub(r"\s+", " ", seg["text"].replace("\n", " ")).strip()
        if not text or text in ("[Music]", "[Applause]"):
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


def format_transcript(meta: dict, segments: list[dict]) -> str:
    lines = [
        f"# {meta.get('title') or meta['id']}",
        f"channel: {meta.get('channel') or '?'} | date: {fmt_date(meta.get('upload_date'))} | "
        f"views: {meta.get('view_count') if meta.get('view_count') is not None else '?'} | "
        f"length: {fmt_clock(meta.get('duration') or 0)}",
        f"url: {meta['url']}",
        "",
    ]
    lines += [f"[{fmt_clock(start)}] {text}" for start, text in group_paragraphs(segments)]
    return "\n".join(lines) + "\n"


def check_filters(
    meta: dict,
    *,
    since: str | None = None,
    min_views: int = 0,
    min_duration: int = 0,
    max_duration: int = 0,
    must_include: list[str] | None = None,
) -> str | None:
    """Return a skip reason, or None when the video passes. Unknown values pass."""
    title = (meta.get("title") or "").lower()
    if must_include and not any(word.lower() in title for word in must_include):
        return "title has none of --must-include"
    duration = meta.get("duration")
    if duration is not None:
        if min_duration and duration < min_duration:
            return f"shorter than {min_duration}s"
        if max_duration and duration > max_duration:
            return f"longer than {max_duration}s"
    views = meta.get("view_count")
    if views is not None and views < min_views:
        return f"fewer than {min_views} views"
    upload = meta.get("upload_date")
    if since and upload and upload < since:
        return f"published before {fmt_date(since)}"
    return None


def sources_markdown(rows: list[dict], subject: str) -> str:
    lines = [
        f"# Sources — {subject}",
        "",
        "| # | Title | Channel | Date | Views | Length | Link |",
        "|---|---|---|---|---|---|---|",
    ]
    for i, row in enumerate(rows, 1):
        title = (row.get("title") or row["id"]).replace("|", "/")
        views = f"{row['view_count']:,}" if isinstance(row.get("view_count"), int) else "?"
        lines.append(
            f"| {i} | {title} | {(row.get('channel') or '?').replace('|', '/')} | {fmt_date(row.get('upload_date'))} "
            f"| {views} | {fmt_clock(row.get('duration') or 0)} | [watch]({row['url']}) |"
        )
    return "\n".join(lines) + "\n"


# ===========================================================================
# Network
# ===========================================================================

class Net:
    """TLS + yt-dlp settings shared by every request."""

    def __init__(self, insecure: bool) -> None:
        self.insecure = insecure
        if insecure:
            print("WARNING: --insecure: TLS certificates are NOT checked.", file=sys.stderr)
            self.ssl_context = ssl.create_default_context()
            self.ssl_context.check_hostname = False
            self.ssl_context.verify_mode = ssl.CERT_NONE
        else:
            try:
                import truststore  # type: ignore

                truststore.inject_into_ssl()  # OS trust store for ssl, urllib, requests, yt-dlp
            except ImportError:
                print("NOTE: truststore not installed; using Python's own CA list. Behind a company "
                      "proxy, pip install truststore.", file=sys.stderr)
            self.ssl_context = ssl.create_default_context()

    def ydl_opts(self, **extra) -> dict:
        opts = {
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
            "noplaylist": True,
            "extractor_args": {"youtube": {"player_client": _YT_PLAYER_CLIENTS}},
        }
        if self.insecure:
            opts["nocheckcertificate"] = True
        opts.update(extra)
        return opts

    def http_session(self):
        import requests

        session = requests.Session()
        if self.insecure:
            import urllib3

            urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
            session.verify = False
        return session

    def get_json(self, url: str) -> dict:
        with urllib.request.urlopen(url, context=self.ssl_context, timeout=30) as resp:
            return json.loads(resp.read())


def _yt_dlp():
    try:
        import yt_dlp  # type: ignore
    except ImportError:
        print("ERROR: yt-dlp not installed. pip install -r requirements-research.txt", file=sys.stderr)
        sys.exit(1)
    return yt_dlp


def search(net: Net, queries: list[str], per_query: int, days: int = 0) -> list[dict]:
    """Flat YouTube search; returns de-duplicated candidates in result order.

    Always runs a relevance search. With *days* it also runs YouTube's upload-date
    filtered search (today / week / month / year), so recent videos are not crowded
    out by older popular ones; those results are marked ``recent``.
    """
    yt_dlp = _yt_dlp()
    sp = upload_filter(days)
    seen: dict[str, dict] = {}
    with yt_dlp.YoutubeDL(net.ydl_opts(extract_flat="in_playlist", playlistend=per_query)) as ydl:
        for query in queries:
            targets = [f"ytsearch{per_query}:{query}"]
            if sp:
                targets.append("https://www.youtube.com/results?"
                               + urllib.parse.urlencode({"search_query": query, "sp": sp}))
            for target in targets:
                try:
                    info = ydl.extract_info(target, download=False)
                except Exception as exc:  # noqa: BLE001 — one failed query must not stop the run
                    print(f"[search] '{query}' failed: {str(exc)[:200]}", file=sys.stderr)
                    continue
                entries = [e for e in (info or {}).get("entries") or [] if e and e.get("id")]
                recent = target.startswith("http")
                print(f"[search] '{query}' ({'recent' if recent else 'relevance'}): {len(entries)} result(s)")
                for entry in entries[:per_query]:
                    if len(entry["id"]) != 11:  # skip channels / playlists
                        continue
                    if entry["id"] in seen:
                        seen[entry["id"]]["recent"] |= recent
                        continue
                    seen[entry["id"]] = {
                        "id": entry["id"],
                        "url": f"https://www.youtube.com/watch?v={entry['id']}",
                        "title": entry.get("title"),
                        "channel": entry.get("channel") or entry.get("uploader"),
                        "view_count": entry.get("view_count"),
                        "duration": int(entry["duration"]) if entry.get("duration") else None,
                        "query": query,
                        "recent": recent,
                    }
    return list(seen.values())


def video_info(net: Net, url: str) -> dict | None:
    """Full metadata for one video (adds upload_date and caption track lists)."""
    yt_dlp = _yt_dlp()
    try:
        with yt_dlp.YoutubeDL(net.ydl_opts()) as ydl:
            return ydl.extract_info(url, download=False)
    except Exception as exc:  # noqa: BLE001 — private / removed / age-gated videos
        print(f"  metadata failed: {str(exc)[:200]}", file=sys.stderr)
        return None


def fetch_captions(net: Net, video_id: str, info: dict | None, language: str) -> tuple[list[dict], str] | None:
    """Return (segments, source). Tries youtube-transcript-api, then the yt-dlp json3 tracks."""
    langs = lang_candidates(language)
    try:
        from youtube_transcript_api import YouTubeTranscriptApi  # type: ignore

        fetched = YouTubeTranscriptApi(http_client=net.http_session()).fetch(video_id, languages=langs)
        segments = [{"start": float(s.start), "end": float(s.start) + float(s.duration), "text": str(s.text)}
                    for s in fetched]
        if segments:
            return segments, "transcript-api"
    except ImportError:
        pass
    except Exception as exc:  # noqa: BLE001 — fall back to yt-dlp tracks
        print(f"  transcript-api: {type(exc).__name__}", file=sys.stderr)

    if not info:
        return None
    for pool in ("subtitles", "automatic_captions"):  # uploaded captions first
        tracks = info.get(pool) or {}
        for lang in langs:
            for track in tracks.get(lang, []):
                if track.get("ext") != "json3" or not track.get("url"):
                    continue
                try:
                    segments = parse_json3(net.get_json(track["url"]))
                except Exception as exc:  # noqa: BLE001
                    print(f"  {pool} {lang}: {type(exc).__name__}", file=sys.stderr)
                    continue
                if segments:
                    return segments, f"yt-dlp {pool} {lang}"
    return None


# ===========================================================================
# Main
# ===========================================================================

def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--subject", help="What the research is about (also the main search query)")
    parser.add_argument("--query", action="append", default=[], help="Extra search query (repeatable)")
    parser.add_argument("--url", action="append", default=[], help="Video URL or id to include (repeatable)")
    parser.add_argument("--out", required=True, help="Output folder")
    parser.add_argument("--days", type=int, default=0, help="Only videos published in the last N days")
    parser.add_argument("--min-views", type=int, default=0)
    parser.add_argument("--min-duration", type=int, default=120, help="Seconds; skips Shorts (default 120)")
    parser.add_argument("--max-duration", type=int, default=0, help="Seconds; 0 = no limit")
    parser.add_argument("--must-include", action="append", default=[],
                        help="Title must contain one of these words (repeatable, case-insensitive)")
    parser.add_argument("--per-query", type=int, default=20, help="Search results per query (default 20)")
    parser.add_argument("--max-videos", type=int, default=12, help="Stop after this many transcripts")
    parser.add_argument("--sort", choices=["views", "relevance"], default="views",
                        help="Order in which candidates are checked (default: most viewed first)")
    parser.add_argument("--language", default="en", help="Caption language (default en)")
    parser.add_argument("--insecure", action="store_true", help="Do not check TLS certificates (last resort)")
    args = parser.parse_args()

    if not args.subject and not args.url:
        parser.error("give --subject (search) or at least one --url")

    out = Path(args.out).expanduser().resolve()
    (out / "transcripts").mkdir(parents=True, exist_ok=True)
    net = Net(args.insecure)
    since = (dt.date.today() - dt.timedelta(days=args.days)).strftime("%Y%m%d") if args.days else None
    filters = dict(since=since, min_views=args.min_views, min_duration=args.min_duration,
                   max_duration=args.max_duration, must_include=args.must_include)

    candidates: list[dict] = []
    for item in args.url:
        vid = extract_video_id(item)
        if not vid:
            print(f"[input] not a YouTube video: {item}", file=sys.stderr)
            continue
        candidates.append({"id": vid, "url": f"https://www.youtube.com/watch?v={vid}", "query": "--url"})
    explicit = {c["id"] for c in candidates}
    if args.subject:
        queries = [args.subject] + [q for q in args.query if q != args.subject]
        found = [c for c in search(net, queries, args.per_query, days=args.days)
                 if c["id"] not in explicit]
        if args.sort == "views":
            found.sort(key=lambda c: c.get("view_count") or 0, reverse=True)
        if args.days:  # upload-date-filtered results first; they are likely to pass --days
            found.sort(key=lambda c: not c.get("recent"))
        candidates += found

    budget = len(explicit) + args.max_videos * 3  # bound the slow per-video metadata calls
    lookups = 0
    rows: list[dict] = []
    kept: list[dict] = []
    index = out / "videos.jsonl"
    index.write_text("", encoding="utf-8")
    for cand in candidates:
        if len(kept) >= args.max_videos + len(explicit) or lookups >= budget:
            break
        is_explicit = cand["id"] in explicit
        row = dict(cand)
        reason = None if is_explicit else check_filters(row, **filters)  # cheap pre-filter on search data
        info = None
        if reason is None:
            print(f"[video] {cand['id']} {cand.get('title') or ''}")
            lookups += 1
            info = video_info(net, cand["url"])
            if info:
                row.update({
                    "title": info.get("title") or row.get("title"),
                    "channel": info.get("channel") or info.get("uploader") or row.get("channel"),
                    "upload_date": info.get("upload_date"),
                    "view_count": info.get("view_count", row.get("view_count")),
                    "duration": int(info["duration"]) if info.get("duration") else row.get("duration"),
                })
            if not is_explicit:
                reason = check_filters(row, **filters)
        if reason:
            row["status"] = f"SKIPPED: {reason}"
            if lookups and info is not None:
                print(f"  -> {row['status']}")
        else:
            path = out / "transcripts" / f"{cand['id']}.txt"
            got = None if path.exists() else fetch_captions(net, cand["id"], info, args.language)
            if path.exists():
                row["status"], row["caption_source"] = "OK", "cached"
            elif got:
                segments, source = got
                path.write_text(format_transcript(row, segments), encoding="utf-8")
                row["status"], row["caption_source"] = "OK", source
            else:
                row["status"] = "NO-TRANSCRIPT"
            if row["status"] == "OK":
                row["words"] = len(path.read_text(encoding="utf-8").split())
                kept.append(row)
            print(f"  -> {row['status']}" + (f" ({row['words']} words)" if row.get("words") else ""))
        rows.append(row)
        with index.open("a", encoding="utf-8") as fh:  # incremental: a crash keeps earlier rows
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    (out / "sources.md").write_text(sources_markdown(kept, args.subject or "selected videos"), encoding="utf-8")
    print(f"\n[done] {len(kept)} transcript(s), {len(rows)} video(s) checked -> {out}")
    print(f"       read {out / 'sources.md'} and {out / 'transcripts'}/*.txt for the analysis")
    if not kept:
        sys.exit(2)


if __name__ == "__main__":
    main()
