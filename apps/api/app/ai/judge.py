"""독립 심판 (ADR-010 ④ Judge): 번역기와 **다른 호출**로 결과를 근거와 대조한다.

규칙 기반 검증(app/ai/verify.py)은 뜻풀이·잔존·임베딩 코사인만 본다. 지어낸 뜻(fabrication)은 규칙으로 못 잡는다 —
근거(사전 뜻·말뭉치 사용례)와 출력을 함께 보여 주고 "근거에 없는 구체적 뜻을 붙였는가"를 LLM에 묻는다.
심판 호출이 실패하면 None (번역을 막지 않는다). 호출은 app/ai/llm.py 경유.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any

from app.ai.llm import LLM, LLMError
from app.ai.prompts import render
from app.settings import get_settings

log = logging.getLogger("alss.judge")
VERDICTS = ("pass", "revise", "unknown")


@dataclass
class JudgeResult:
    verdict: str = "pass"
    score: float = 0.0
    fabricated: bool = False
    meaning_preserved: bool = True
    leftover: list[str] = field(default_factory=list)
    gloss: bool = False
    register_ok: bool = True
    fix: str = ""

    @property
    def passed(self) -> bool:
        return self.verdict == "pass" and not self.fabricated and self.meaning_preserved and not self.gloss

    def to_record(self) -> dict[str, Any]:
        return {
            "verdict": self.verdict,
            "score": round(self.score, 3),
            "fabricated": self.fabricated,
            "meaning_preserved": self.meaning_preserved,
            "leftover": self.leftover[:5],
            "gloss": self.gloss,
            "register_ok": self.register_ok,
            "fix": self.fix[:160],
        }

    def feedback(self) -> str:
        notes = []
        if self.fabricated:
            notes.append(
                "근거에 없는 뜻을 지어냈습니다. 근거(사전 뜻·사용례)에 있는 뜻만 쓰고, "
                "모르는 표현은 그대로 두고 resolution에 '모름'으로."
            )
        if not self.meaning_preserved:
            notes.append("원래 하려는 말에서 벗어났습니다. 대상·사실·감정의 방향을 입력 그대로.")
        if self.leftover:
            notes.append(f"출발 집단 표현({', '.join(self.leftover[:3])})이 남았습니다.")
        if self.gloss:
            notes.append("설명문이었습니다. 그 집단의 한 문장으로.")
        if not self.register_ok:
            notes.append("듣는 집단·상황에 맞는 어조가 아닙니다.")
        if self.fix:
            notes.append(f"지시: {self.fix}")
        return "\n\n심판 결과 — 이전 출력은 실패했습니다: " + " ".join(notes) + " 같은 JSON 형식으로 다시."


def parse(raw: Any) -> JudgeResult:
    if not isinstance(raw, dict):
        return JudgeResult(verdict="pass", score=0.5)
    r = JudgeResult()
    v = str(raw.get("verdict") or "pass").strip().lower()
    r.verdict = v if v in VERDICTS else "pass"
    try:
        r.score = max(0.0, min(1.0, float(raw.get("score", 0.0))))
    except (TypeError, ValueError):
        r.score = 0.0
    r.fabricated = raw.get("fabricated") is True
    r.meaning_preserved = raw.get("meaning_preserved") is not False
    r.leftover = [str(x) for x in (raw.get("leftover") or []) if isinstance(x, str) and x.strip()][:5]
    r.gloss = raw.get("gloss") is True
    r.register_ok = raw.get("register_ok") is not False
    r.fix = " ".join(str(raw.get("fix") or "").split())[:200]
    if r.fabricated and r.verdict == "pass":
        r.verdict = "revise"
    return r


async def judge(
    llm: LLM,
    *,
    text: str,
    candidate: dict[str, Any],
    grounding: str,
    src_label: str,
    tgt_label: str,
    chips: str,
    usage: dict[str, int] | None = None,
) -> JudgeResult | None:
    s = get_settings()
    if not s.JUDGE_ENABLED or not llm.enabled:
        return None
    shown = {
        k: candidate.get(k)
        for k in ("phrase", "meaning", "mood", "context_hint", "resolution", "known")
        if k in candidate
    }
    prompt = render(
        "judge",
        src_group_labels=src_label,
        tgt_group_labels=tgt_label,
        chips=chips or "(미지정)",
        grounding=grounding or "(근거 없음 — 사전에도 말뭉치에도 없는 말)",
        text=text,
        candidate=json.dumps(shown, ensure_ascii=False),
    )
    try:
        raw = await llm.complete_json(
            prompt,
            name="judge",
            timeout=s.LLM_TIMEOUT_S,
            temperature=0.0,
            max_tokens=s.JUDGE_MAX_TOKENS,
            usage=usage,
        )
    except LLMError as e:
        log.info(json.dumps({"event": "judge", "ok": False, "reason": type(e).__name__}))
        return None
    r = parse(raw)
    log.info(json.dumps({"event": "judge", "ok": True, **r.to_record()}, ensure_ascii=False))
    return r
