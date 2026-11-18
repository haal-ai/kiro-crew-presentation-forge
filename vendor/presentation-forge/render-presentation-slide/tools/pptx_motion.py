"""pptx_motion.py — slide transitions and entrance animations for the PPTX renderer.

The HTML deck reveals steps one by one and moves between slides smoothly; PowerPoint
can do the same natively:

* transitions: Fade (default) or Morph (PowerPoint 2019+/365, with a Fade fallback for
  older readers through mc:AlternateContent);
* entrance animations: a Fade-in per revealed object (card, step, column …), either
  started automatically one after the other when the slide opens (``auto``), on each
  click (``click``), or spread across the slide's narration when audio is embedded.

The timing tree is written AFTER saving (together with any narration audio), because
a slide has a single ``<p:timing>`` that must hold both the audio start and the
animation sequence.
"""
from __future__ import annotations

import re

P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
_MC_NS = "http://schemas.openxmlformats.org/markup-compatibility/2006"
_P159_NS = "http://schemas.microsoft.com/office/powerpoint/2015/09/main"

TRANSITIONS = ("fade", "morph", "none")
ANIMATE_MODES = ("auto", "click", "none")


def transition_xml(kind: str, adv_ms: int | None = None) -> str:
    """The ``<p:transition>`` element (or its AlternateContent wrapper for Morph)."""
    adv = f' advClick="1" advTm="{adv_ms}"' if adv_ms else ""
    fade = f'<p:transition xmlns:p="{P_NS}" spd="med"{adv}><p:fade/></p:transition>'
    if kind == "fade":
        return fade
    if kind == "morph":
        return (
            f'<mc:AlternateContent xmlns:mc="{_MC_NS}">'
            f'<mc:Choice xmlns:p159="{_P159_NS}" Requires="p159">'
            f'<p:transition xmlns:p="{P_NS}" spd="slow"{adv}><p159:morph option="byObject"/></p:transition>'
            f'</mc:Choice><mc:Fallback>{fade}</mc:Fallback></mc:AlternateContent>'
        )
    return f'<p:transition xmlns:p="{P_NS}"{adv}/>' if adv_ms else ""


def add_adv_time(slide_xml: str, adv_ms: int) -> str:
    """Make every transition of a slide auto-advance after *adv_ms* (narrated decks)."""
    def fix(m: re.Match) -> str:
        tag = m.group(0)
        if "advTm=" in tag:
            return tag
        return tag.replace("<p:transition", f'<p:transition advClick="1" advTm="{adv_ms}"', 1)
    return re.sub(r"<p:transition\b[^>]*?/?>", fix, slide_xml)


class _Ids:
    def __init__(self) -> None:
        self.n = 2  # 1 = tmRoot, 2 = mainSeq

    def next(self) -> int:
        self.n += 1
        return self.n


def _fade_in(ids: _Ids, spid: int, node_type: str, fade_ms: int) -> str:
    return (
        f'<p:par><p:cTn id="{ids.next()}" presetID="10" presetClass="entr" presetSubtype="0" '
        f'fill="hold" grpId="0" nodeType="{node_type}"><p:stCondLst><p:cond delay="0"/></p:stCondLst>'
        f'<p:childTnLst>'
        f'<p:set><p:cBhvr><p:cTn id="{ids.next()}" dur="1" fill="hold"><p:stCondLst>'
        f'<p:cond delay="0"/></p:stCondLst></p:cTn><p:tgtEl><p:spTgt spid="{spid}"/></p:tgtEl>'
        f'<p:attrNameLst><p:attrName>style.visibility</p:attrName></p:attrNameLst></p:cBhvr>'
        f'<p:to><p:strVal val="visible"/></p:to></p:set>'
        f'<p:animEffect transition="in" filter="fade"><p:cBhvr><p:cTn id="{ids.next()}" dur="{fade_ms}"/>'
        f'<p:tgtEl><p:spTgt spid="{spid}"/></p:tgtEl></p:cBhvr></p:animEffect>'
        f'</p:childTnLst></p:cTn></p:par>'
    )


def _audio_call(ids: _Ids, spid: int) -> str:
    return (
        f'<p:par><p:cTn id="{ids.next()}" presetID="1" presetClass="mediacall" presetSubtype="0" '
        f'fill="hold" nodeType="afterEffect"><p:stCondLst><p:cond delay="0"/></p:stCondLst>'
        f'<p:childTnLst><p:cmd type="call" cmd="playFrom(0.0)"><p:cBhvr>'
        f'<p:cTn id="{ids.next()}" dur="1" fill="hold"/><p:tgtEl><p:spTgt spid="{spid}"/></p:tgtEl>'
        f'</p:cBhvr></p:cmd></p:childTnLst></p:cTn></p:par>'
    )


def _sub_group(ids: _Ids, delay_ms: int, inner: str) -> str:
    return (f'<p:par><p:cTn id="{ids.next()}" fill="hold"><p:stCondLst><p:cond delay="{delay_ms}"/>'
            f'</p:stCondLst><p:childTnLst>{inner}</p:childTnLst></p:cTn></p:par>')


def timing_xml(
    reveal: list[tuple[int, bool]],
    audio: tuple[int, int] | None = None,
    mode: str = "auto",
    stagger_ms: int = 450,
    fade_ms: int = 500,
) -> str:
    """Build the slide ``<p:timing>``.

    reveal: ``[(shape_id, has_text_body), …]`` in reveal order.
    audio:  ``(audio_shape_id, duration_ms)`` when narration is embedded.
    mode:   ``auto`` — effects start on their own one after the other (spread across the
            narration when there is audio); ``click`` — one effect per click.
    """
    if mode == "none":
        reveal = []
    if not reveal and not audio:
        return ""
    ids = _Ids()
    groups: list[str] = []

    auto_items = reveal if (mode == "auto") else []
    click_items = reveal if (mode == "click") else []

    if audio or auto_items:
        inner_ids = ids.next()  # the click-group cTn, started by the slide itself (onBegin)
        subs: list[str] = []
        if audio:
            subs.append(_sub_group(ids, 0, _audio_call(ids, audio[0])))
        if auto_items:
            if audio:
                # first item soon after the voice starts, the rest spread over the narration
                span = max(stagger_ms * len(auto_items), int(audio[1] * 0.7))
                step = span // max(1, len(auto_items))
                start = 300
            else:
                step, start = stagger_ms, 250
            for k, (spid, _) in enumerate(auto_items):
                subs.append(_sub_group(ids, start + k * step,
                                       _fade_in(ids, spid, "afterEffect", fade_ms)))
        groups.append(
            f'<p:par><p:cTn id="{inner_ids}" fill="hold"><p:stCondLst><p:cond delay="indefinite"/>'
            f'<p:cond evt="onBegin" delay="0"><p:tn val="2"/></p:cond></p:stCondLst>'
            f'<p:childTnLst>{"".join(subs)}</p:childTnLst></p:cTn></p:par>'
        )
    for spid, _ in click_items:
        gid = ids.next()
        groups.append(
            f'<p:par><p:cTn id="{gid}" fill="hold"><p:stCondLst><p:cond delay="indefinite"/></p:stCondLst>'
            f'<p:childTnLst>{_sub_group(ids, 0, _fade_in(ids, spid, "clickEffect", fade_ms))}'
            f'</p:childTnLst></p:cTn></p:par>'
        )

    media = ""
    if audio:
        media = (
            f'<p:audio isNarration="1"><p:cMediaNode vol="80000" showWhenStopped="0">'
            f'<p:cTn id="{ids.next()}" fill="hold" display="0"><p:stCondLst><p:cond delay="indefinite"/>'
            f'</p:stCondLst><p:endCondLst><p:cond evt="onStopAudio" delay="0"><p:tgtEl><p:sldTgt/>'
            f'</p:tgtEl></p:cond></p:endCondLst></p:cTn><p:tgtEl><p:spTgt spid="{audio[0]}"/></p:tgtEl>'
            f'</p:cMediaNode></p:audio>'
        )
    builds = "".join(f'<p:bldP spid="{spid}" grpId="0" animBg="1"/>' for spid, has_text in reveal if has_text)
    if audio:
        builds += f'<p:bldP spid="{audio[0]}" grpId="0" uiExpand="1" build="p"/>'
    return (
        f'<p:timing xmlns:p="{P_NS}"><p:tnLst><p:par>'
        f'<p:cTn id="1" dur="indefinite" restart="whenNotActive" nodeType="tmRoot"><p:childTnLst>'
        f'<p:seq concurrent="1" nextAc="seek"><p:cTn id="2" dur="indefinite" nodeType="mainSeq">'
        f'<p:childTnLst>{"".join(groups)}</p:childTnLst></p:cTn>'
        f'<p:prevCondLst><p:cond evt="onPrev" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond></p:prevCondLst>'
        f'<p:nextCondLst><p:cond evt="onNext" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond></p:nextCondLst>'
        f'</p:seq>{media}</p:childTnLst></p:cTn></p:par></p:tnLst>'
        + (f'<p:bldLst>{builds}</p:bldLst>' if builds else "")
        + '</p:timing>'
    )


def put_timing(slide_xml: str, timing: str) -> str:
    """Replace (or add) the slide's ``<p:timing>``; it must come after the transition."""
    slide_xml = re.sub(r"<p:timing\b.*?</p:timing>", "", slide_xml, flags=re.S)
    if not timing:
        return slide_xml
    end_csld = max(slide_xml.rfind("</p:cSld>"), slide_xml.rfind("<p:cSld/>"))
    m = re.compile(r"<p:extLst\b").search(slide_xml, max(0, end_csld))
    if m:
        return slide_xml[:m.start()] + timing + slide_xml[m.start():]
    return slide_xml.replace("</p:sld>", timing + "</p:sld>")
