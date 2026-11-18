"""Tests for the pure helpers in youtube_research.py (no network; run: pytest tools/)."""
from __future__ import annotations

import youtube_research as yr


def test_extract_video_id_formats():
    vid = "dQw4w9WgXcQ"
    for text in [
        vid,
        f"https://www.youtube.com/watch?v={vid}",
        f"https://www.youtube.com/watch?feature=share&v={vid}&t=30",
        f"https://youtu.be/{vid}?si=abc",
        f"https://www.youtube.com/shorts/{vid}",
        f"https://www.youtube.com/embed/{vid}",
        f"https://www.youtube.com/live/{vid}",
    ]:
        assert yr.extract_video_id(text) == vid, text
    assert yr.extract_video_id("https://vimeo.com/123") is None
    assert yr.extract_video_id("too-short") is None


def test_lang_candidates():
    assert yr.lang_candidates("en") == ["en", "en-US", "en-GB", "en-AU"]
    assert yr.lang_candidates("en-GB") == ["en-GB", "en", "en-US", "en-AU"]


def test_upload_filter_picks_smallest_window():
    assert yr.upload_filter(0) is None
    assert yr.upload_filter(1) == "EgQIAhAB"     # today
    assert yr.upload_filter(5) == "EgQIAxAB"     # this week
    assert yr.upload_filter(30) == "EgQIBBAB"    # this month
    assert yr.upload_filter(200) == "EgQIBRAB"   # this year
    assert yr.upload_filter(800) is None


def test_parse_json3_skips_empty_events():
    data = {"events": [
        {"tStartMs": 0, "dDurationMs": 1500, "segs": [{"utf8": "hello "}, {"utf8": "world"}]},
        {"tStartMs": 1500, "segs": [{"utf8": "\n"}]},
        {"tStartMs": 2000},
    ]}
    assert yr.parse_json3(data) == [{"start": 0.0, "end": 1.5, "text": "hello world"}]


def test_group_paragraphs_every_30s_and_drops_noise():
    segments = [{"start": float(t), "text": f"w{t}"} for t in range(0, 70, 10)]
    segments.insert(1, {"start": 5.0, "text": "[Music]"})
    paras = yr.group_paragraphs(segments, seconds=30)
    assert paras == [(0.0, "w0 w10 w20"), (30.0, "w30 w40 w50"), (60.0, "w60")]


def test_check_filters():
    meta = {"title": "Kiro IDE review", "duration": 600, "view_count": 5000, "upload_date": "20260920"}
    assert yr.check_filters(meta) is None
    assert yr.check_filters(meta, must_include=["cursor"]) == "title has none of --must-include"
    assert yr.check_filters(meta, must_include=["KIRO"]) is None
    assert "shorter" in yr.check_filters({**meta, "duration": 50}, min_duration=120)
    assert "longer" in yr.check_filters(meta, max_duration=300)
    assert "views" in yr.check_filters(meta, min_views=10_000)
    assert "published before" in yr.check_filters(meta, since="20261001")
    # unknown values pass (they are checked again after the metadata call)
    assert yr.check_filters({"title": "Kiro"}, min_views=10, since="20260101", min_duration=60) is None


def test_format_transcript_and_sources():
    meta = {"id": "dQw4w9WgXcQ", "url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            "title": "A | B", "channel": "Chan", "upload_date": "20260102", "view_count": 1234, "duration": 75}
    text = yr.format_transcript(meta, [{"start": 0.0, "text": "hi"}, {"start": 31.0, "text": "there"}])
    assert text.splitlines()[:5] == [
        "# A | B",
        "channel: Chan | date: 2026-01-02 | views: 1234 | length: 1:15",
        "url: https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "",
        "[0:00] hi",
    ]
    table = yr.sources_markdown([meta], "Subject")
    assert "| 1 | A / B | Chan | 2026-01-02 | 1,234 | 1:15 | [watch](https://www.youtube.com/watch?v=dQw4w9WgXcQ) |" in table
