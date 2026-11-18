"""Tests for the pure timing logic in retime_narration.py (run: pytest tools/)."""
from __future__ import annotations

import pytest

import retime_narration as rt


def test_time_round_trip():
    assert rt.parse_time("12.4") == pytest.approx(12.4)
    assert rt.parse_time("1:02.50") == pytest.approx(62.5)
    assert rt.parse_time("1:00:03.25") == pytest.approx(3603.25)
    assert rt.fmt_ts(62.5) == "1:02.50"
    assert rt.fmt_ts(59.999) == "1:00.00"
    assert rt.fmt_ts(3603.25) == "1:00:03.25"


def test_parse_script_attributes_and_kinds():
    text = """# comment
[0:01.00-0:04.00]
First line.
Second line.

[0:04.00-0:06.00 voice=female]
Other voice.

[0:06.00-0:08.00 cut]

[0:08.00-0:09.00]

[0:09.00-0:10.00 wav=C:/My Videos/clip one.wav]
"""
    blocks = rt.parse_script(text)
    assert [b.start for b in blocks] == [1.0, 4.0, 6.0, 8.0, 9.0]
    assert blocks[0].text == "First line. Second line."
    assert blocks[1].voice == "female"
    assert blocks[2].cut and not blocks[2].silent
    assert blocks[3].silent
    assert blocks[4].wav == "C:/My Videos/clip one.wav" and not blocks[4].silent


def test_parse_script_errors():
    with pytest.raises(ValueError, match="before the first"):
        rt.parse_script("hello\n[0:01-0:02]\nx")
    with pytest.raises(ValueError, match="overlap"):
        rt.parse_script("[0:01-0:05]\na\n[0:03-0:06]\nb")
    with pytest.raises(ValueError, match="Unknown header attribute"):
        rt.parse_script("[0:01-0:05 fast]\na")
    # a tiny overlap is clipped, not an error
    blocks = rt.parse_script("[0:01-0:05.03]\na\n[0:05-0:06]\nb")
    assert blocks[1].start == pytest.approx(5.03)


def _w(word, start, end):
    return {"word": word, "start": start, "end": end}


def test_words_to_beats_splits_on_pause_and_sentence():
    words = [
        _w(" So", 0.0, 0.3), _w(" here", 0.35, 0.7), _w(" I", 0.75, 0.9), _w(" open", 0.95, 1.4),
        _w(" the", 1.45, 1.6), _w(" chat.", 1.65, 2.2),          # sentence end, 2.2 s long
        _w(" Then", 2.3, 2.6), _w(" I", 2.65, 2.8),
        _w(" type", 4.0, 4.4),                                     # 1.2 s pause
    ]
    beats = rt.words_to_beats(words)
    assert [b.text for b in beats] == ["So here I open the chat.", "Then I", "type"]
    assert (beats[0].start, beats[0].end) == (0.0, 2.2)


def test_still_spans_and_split():
    # 10 fps: steps 0-1 moving, 2-9 still (0.8 s), 10 moving, 11-12 still (0.2 s, too short)
    counts = [50, 50] + [0] * 8 + [80] + [0] * 2
    stills = rt.still_spans(counts, fps=10, min_px=12, min_dur=0.4)
    assert stills == [(pytest.approx(0.2), pytest.approx(1.0))]
    pieces = rt.split_span(0.0, 1.3, stills)
    assert [(round(a, 2), round(b, 2), s) for a, b, s in pieces] == [
        (0.0, 0.2, False), (0.2, 1.0, True), (1.0, 1.3, False)]


CFG = rt.RetimeConfig(lead=0.0, tail=0.0)


def test_uniform_speed_without_stills():
    moving_out, still_out, hold = rt.solve_speech(10.0, 0.0, 5.0, CFG)
    assert (moving_out, still_out, hold) == (pytest.approx(5.0), 0.0, 0.0)


def test_no_change_when_voice_matches():
    moving_out, still_out, _ = rt.solve_speech(4.0, 4.0, 8.0, CFG)
    assert moving_out == pytest.approx(4.0) and still_out == pytest.approx(4.0)


def test_still_parts_shrink_more():
    moving_out, still_out, _ = rt.solve_speech(4.0, 4.0, 5.0, CFG)
    r_move, r_still = 4.0 / moving_out, 4.0 / still_out
    assert moving_out + still_out == pytest.approx(5.0)
    assert r_still == pytest.approx(r_move ** CFG.still_bias)
    assert r_move < 1.6 < r_still


def test_overflow_when_voice_too_short():
    moving_out, still_out, hold = rt.solve_speech(10.0, 0.0, 2.0, CFG)
    assert moving_out == pytest.approx(10.0 / CFG.max_speed)   # capped at max speed
    assert hold == 0.0


def test_hold_when_voice_too_long():
    moving_out, still_out, hold = rt.solve_speech(2.0, 0.0, 5.0, CFG)
    assert moving_out == pytest.approx(2.0 / CFG.min_speed)
    assert hold == pytest.approx(5.0 - 2.0 / CFG.min_speed)


def _timeline():
    blocks = rt.parse_script(
        "[0:02-0:08]\nA sentence.\n"
        "[0:08-0:12 cut]\n"
        "[0:12-0:14]\n"
        "[0:15-0:20]\nAnother one.\n"
    )
    voice = [3.0, None, None, 6.5]
    stills = [(4.0, 6.0), (16.0, 17.0)]
    cfg = rt.RetimeConfig()
    return blocks, voice, rt.build_timeline(blocks, voice, stills, total=22.0, cfg=cfg), cfg


def test_build_timeline_blocks_last_as_long_as_voice():
    _, voice, tl, cfg = _timeline()
    speech = [p for p in tl.blocks if p.kind == "speech"]
    for plan, vdur in zip(speech, [voice[0], voice[3]]):
        assert plan.out_dur == pytest.approx(cfg.lead + vdur + cfg.tail, abs=1e-6)
        assert plan.warning is None
    assert [p.kind for p in tl.blocks] == ["speech", "cut", "silent", "speech"]
    assert tl.blocks[1].out_dur == 0.0
    assert tl.total_out == pytest.approx(sum(p.out_dur for p in tl.pieces))


def test_warp_is_monotone_and_hits_block_starts():
    _, _, tl, _ = _timeline()
    prev = -1.0
    for i in range(0, 2201):
        t = i / 100
        cur = rt.warp(tl.pieces, t)
        assert cur >= prev - 1e-9
        prev = cur
    for plan in tl.blocks:
        assert rt.warp(tl.pieces, plan.src_start) == pytest.approx(plan.out_start, abs=1e-6)
    assert rt.warp(tl.pieces, 22.0) == pytest.approx(tl.total_out, abs=1e-6)


def test_setpts_expr_matches_warp():
    _, _, tl, _ = _timeline()
    expr = rt.setpts_expr(tl.pieces)
    env = {"clip": lambda x, lo, hi: min(max(x, lo), hi), "gte": lambda a, b: 1.0 if a >= b else 0.0}
    for t in [0.0, 1.0, 2.5, 4.5, 7.99, 9.0, 12.5, 15.0, 16.5, 19.9, 21.0, 22.0]:
        assert eval(expr, env, {"T": t}) == pytest.approx(rt.warp(tl.pieces, t), abs=1e-3)
    assert rt.cut_select_expr(tl.pieces) == "not(between(t,8.0000,12.0000))"


def test_hold_piece_in_expression():
    blocks = rt.parse_script("[0:00-0:02]\nLong text.\n")
    tl = rt.build_timeline(blocks, [6.0], [], total=4.0, cfg=rt.RetimeConfig(lead=0, tail=0))
    holds = [p for p in tl.pieces if p.kind == "hold"]
    assert len(holds) == 1 and holds[0].src_start == 2.0
    assert "gte(T,2.0000)" in rt.setpts_expr(tl.pieces)
    assert tl.blocks[0].warning and "remove" in tl.blocks[0].warning


def test_mix_clips_places_audio():
    import numpy as np

    track = rt.mix_clips([(0.5, np.ones(10, dtype=np.float32) * 0.5)], total=1.0, rate=100)
    assert track[:50].max() == 0.0
    assert track[50:60].min() == pytest.approx(0.5)
    assert track[60:].max() == 0.0


def test_trim_silence_keeps_small_margin():
    import numpy as np

    data = np.zeros(1000, dtype=np.float32)
    data[300:500] = 0.2
    out = rt.trim_silence(data, rate=1000, keep=0.01)
    assert len(out) == 200 + 2 * 10
    assert rt.trim_silence(np.zeros(50), rate=1000).size == 0


def test_resolve_voice_aliases_and_names():
    assert rt.resolve_voice("male") == "en-AU-WilliamMultilingualNeural"
    assert rt.resolve_voice("Female") == "en-US-AvaMultilingualNeural"
    assert rt.resolve_voice("en-GB-SoniaNeural") == "en-GB-SoniaNeural"
    assert rt.resolve_voice("am_adam") is None


# --- long recordings, paragraph blocks, gapless narration, ranges -------------

def _eval_expr(expr: str, t: float, var: str = "T") -> float:
    env = {"clip": lambda x, lo, hi: min(max(x, lo), hi), "gte": lambda a, b: 1.0 if a >= b else 0.0,
           "between": lambda x, lo, hi: 1.0 if lo <= x <= hi else 0.0, "not": lambda x: 0.0 if x else 1.0}
    return eval(expr.replace("not(", "not_("), {**env, "not_": env["not"]}, {var: t})


def test_balanced_sum_shape():
    assert rt.balanced_sum([]) == "0"
    assert rt.balanced_sum(["a"]) == "a"
    assert rt.balanced_sum(["a", "b", "c", "d"]) == "((a+b)+(c+d))"


def test_long_timeline_expression_is_balanced_and_matches_warp():
    # 300 blocks -> hundreds of pieces: a flat 'a+b+...' fails in ffmpeg past ~100 terms
    text = "".join(f"[{rt.fmt_ts(i * 3.0)}-{rt.fmt_ts(i * 3.0 + 2.5)}]\nSentence {i}.\n" for i in range(300))
    blocks = rt.parse_script(text)
    stills = [(i * 3.0 + 1.0, i * 3.0 + 1.6) for i in range(300)]
    tl = rt.build_timeline(blocks, [1.5] * 300, stills, total=900.0, cfg=rt.RetimeConfig())
    expr = rt.setpts_expr(tl.pieces)
    depth = max_depth = 0
    for ch in expr:
        depth += ch == "("
        depth -= ch == ")"
        max_depth = max(max_depth, depth)
    assert len(tl.pieces) > 600 and max_depth < 20
    for t in [0.0, 1.2, 100.3, 450.0, 899.9]:
        assert _eval_expr(expr, t) == pytest.approx(rt.warp(tl.pieces, t), abs=1e-3)


def test_cut_select_expr_balanced_for_many_cuts():
    text = "".join(f"[{rt.fmt_ts(i * 2.0)}-{rt.fmt_ts(i * 2.0 + 1.0)} cut]\n" for i in range(150))
    tl = rt.build_timeline(rt.parse_script(text), [None] * 150, [], total=300.0, cfg=rt.RetimeConfig())
    expr = rt.cut_select_expr(tl.pieces)
    assert _eval_expr(expr, 0.5, "t") == 0.0 and _eval_expr(expr, 1.5, "t") == 1.0


def _beat(start, end, text):
    return rt.Block(start, end, text)


def test_beats_to_paragraphs_groups_contiguous_and_keeps_sentences_whole():
    beats = [
        _beat(1.0, 4.0, "Here is the dashboard."),
        _beat(4.5, 9.0, "It shows my sessions."),
        _beat(9.3, 12.0, "Then I can install and enable"),      # sentence goes on after a pause
        _beat(14.0, 15.0, "different applications."),
        _beat(18.5, 24.0, "Now the schedules."),                 # long pause: new screen
        _beat(24.2, 30.0, "They run on their own."),
    ]
    paras = rt.beats_to_paragraphs(beats, target=10.0, max_len=40.0, long_pause=1.5)
    assert [p.text for p in paras] == [
        "Here is the dashboard. It shows my sessions. Then I can install and enable different applications.",
        "Now the schedules. They run on their own.",
    ]
    assert paras[0].start == 0.0 and paras[0].end == 18.5 and paras[1].end == 30.0


def test_beats_to_paragraphs_caps_length():
    beats = [_beat(i * 5.0, i * 5.0 + 4.8, f"Sentence {i}.") for i in range(20)]
    paras = rt.beats_to_paragraphs(beats, target=20.0, max_len=40.0)
    assert len(paras) > 1 and all(p.end - p.start <= 40.0 + 5.0 for p in paras)
    for prev, nxt in zip(paras, paras[1:]):
        assert prev.end == nxt.start


def test_close_gaps_extends_voiced_blocks_only():
    blocks = rt.parse_script("[0:01-0:04]\nA.\n[0:06-0:08 cut]\n[0:09-0:10]\n[0:12-0:15]\nB.\n")
    rt.close_gaps(blocks)
    assert [(b.start, b.end) for b in blocks] == [(1.0, 6.0), (6.0, 8.0), (9.0, 10.0), (12.0, 15.0)]


def test_apply_range_keeps_one_part_of_the_source():
    blocks = rt.parse_script("[0:00-0:10]\nIntro.\n[0:10-0:20]\nPart one.\n[0:20-0:30]\nPart two.\n")
    kept = rt.apply_range(blocks, 12.0, 25.0, total=40.0)
    assert [(b.start, b.end, b.cut, b.text) for b in kept] == [
        (0.0, 12.0, True, ""), (12.0, 20.0, False, "Part one."), (20.0, 25.0, False, "Part two."),
        (25.0, 40.0, True, "")]
    with pytest.raises(ValueError):
        rt.apply_range(blocks, 30.0, 10.0, total=40.0)
