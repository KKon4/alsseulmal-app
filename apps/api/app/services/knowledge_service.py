"""지식DB (ADR-010 §5): 사전·말뭉치에 없는 표현을 Claude가 최신 정보로 조사해 축적하고, 다음 요청은 여기서 먼저 답한다.

흐름: 번역 중 낯선 표현(사전에 없음) → llm_knowledge 조회(캐시) →
없으면 Claude 조사(`research`, 브리지 '<model>-web'로 웹 검색 허용) → 저장 → 프롬프트 근거로 사용
(basis '지식DB').
없으면 Claude 조사(`research`, 브리지 `<model>-web`로 웹 검색 허용) → 저장 → 프롬프트 근거(basis 지식DB).
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.llm import LLM, LLMError
from app.ai.prompts import render
from app.models import LlmKnowledge
from app.settings import get_settings

log = logging.getLogger("alss.knowledge")
_WS = re.compile(r"\s+")
REGISTERS = ("감탄", "칭찬", "농담", "거절", "불만", "중립", "비하", "친근", "자조")
GROUPS = (
    "gen10",
    "gen20",
    "gen30",
    "gen40",
    "gen50",
    "org_dev",
    "org_sales",
    "org_plan",
    "org_new",
    "lang_en_genz",
    "lang_ja",
)


def key_of(surface: str) -> str:
    return _WS.sub("", surface).lower()[:80]


@dataclass
class Knowledge:
    surface: str
    known: bool
    meaning: str = ""
    nuance: str = ""
    origin: str = ""
    era: str = ""
    register: str = "중립"
    polarity: int = 0
    group_hint: str = ""
    examples: list[str] = field(default_factory=list)
    sources: list[dict[str, str]] = field(default_factory=list)
    confidence: float = 0.0
    model: str = ""
    web_used: bool = False
    fresh: bool = False  # 이번 요청에서 새로 조사했는가
    note: str = ""

    def prompt_block(self) -> str:
        if not self.known:
            return f"- [{self.surface}] AI 조사 결과: 확인된 뜻 없음" + (f" ({self.note})" if self.note else "")
        lines = [
            f"- [{self.surface}] AI 조사 뜻: {self.meaning} (확신 {self.confidence:.2f}, 출처 {len(self.sources)}개)"
        ]
        if self.nuance:
            lines.append(f"  어감: {self.nuance}")
        if self.origin:
            lines.append(f"  유래: {self.origin}" + (f" · {self.era}" if self.era else ""))
        for e in self.examples[:2]:
            lines.append(f"  · {e}")
        return "\n".join(lines)

    def to_record(self) -> dict[str, Any]:
        return {
            "known": self.known,
            "confidence": round(self.confidence, 2),
            "sources": len(self.sources),
            "fresh": self.fresh,
        }

    def as_draft(self) -> dict[str, Any]:
        """사전 승격용 초안 (mining_service.promote_candidate 규약)."""
        return {
            "meaning": self.meaning[:60],
            "register": self.register,
            "polarity": self.polarity,
            "variants": [],
            "lemma": self.surface,
            "pos": "구" if " " in self.surface else "명사",
            "nuance": self.nuance[:80],
            "origin": self.origin[:120],
            "era": self.era[:24],
            "group_hint": self.group_hint,
            "example_sents": [],
            "confidence": round(self.confidence, 3),
            "evidence_used": [{"text": e} for e in self.examples[:3]],
            "model": "claude-cli",
            "source": "research",
        }


def _from_row(r: LlmKnowledge) -> Knowledge:
    return Knowledge(
        surface=r.surface,
        known=r.known,
        meaning=r.meaning,
        nuance=r.nuance,
        origin=r.origin,
        era=r.era,
        register=r.register,
        polarity=r.polarity,
        group_hint=r.group_hint,
        examples=[str(x) for x in (r.examples or [])],
        sources=[x for x in (r.sources or []) if isinstance(x, dict)],
        confidence=float(r.confidence or 0),
        model=r.model,
        web_used=r.web_used,
    )


async def lookup(db: AsyncSession, surfaces: list[str]) -> dict[str, Knowledge]:
    """지식DB 조회 (키 = 공백 제거·소문자). known=false 결과는 TTL이 지나면 없는 것으로 본다."""
    keys = {key_of(s_): s_ for s_ in surfaces if key_of(s_)}
    if not keys:
        return {}
    rows = list((await db.execute(select(LlmKnowledge).where(LlmKnowledge.key.in_(list(keys))))).scalars())
    ttl = timedelta(days=get_settings().RESEARCH_TTL_DAYS)
    now = datetime.now(UTC)
    out: dict[str, Knowledge] = {}
    for r in rows:
        if not r.known and r.updated_at and now - r.updated_at > ttl:
            continue
        r.hits, r.last_used_at = (r.hits or 0) + 1, now
        out[keys[r.key]] = _from_row(r)
    return out


def parse(surface: str, raw: Any, *, model: str, web: bool) -> Knowledge:
    if not isinstance(raw, dict):
        return Knowledge(surface, False, model=model, web_used=web, fresh=True)
    if raw.get("is_slur") is True or raw.get("is_derogatory") is True:
        return Knowledge(surface, False, model=model, web_used=web, fresh=True, note="멸칭·비하 표현")
    try:
        conf = max(0.0, min(1.0, float(raw.get("confidence", 0.0))))
    except (TypeError, ValueError):
        conf = 0.0
    meaning = " ".join(str(raw.get("meaning") or "").split())[:80]
    known = raw.get("known") is True and len(meaning) >= 2
    register = str(raw.get("register") or "중립").strip()
    try:
        polarity = max(-1, min(1, int(raw.get("polarity") or 0)))
    except (TypeError, ValueError):
        polarity = 0
    gh = str(raw.get("group_hint") or "").strip()
    sources = []
    for s_ in raw.get("sources") or []:
        if isinstance(s_, dict) and str(s_.get("url") or "").startswith("http"):
            sources.append({"title": str(s_.get("title") or "")[:80], "url": str(s_["url"])[:300]})
    return Knowledge(
        surface=surface,
        known=known,
        meaning=meaning if known else "",
        nuance=" ".join(str(raw.get("nuance") or "").split())[:120],
        origin=" ".join(str(raw.get("origin") or "").split())[:160],
        era=" ".join(str(raw.get("era") or "").split())[:24],
        register=register if register in REGISTERS else "중립",
        polarity=polarity,
        group_hint=gh if gh in GROUPS else "",
        examples=[" ".join(str(e).split())[:140] for e in (raw.get("examples") or []) if str(e).strip()][:3],
        sources=sources[:5],
        confidence=conf if known else 0.0,
        model=model,
        web_used=web,
        fresh=True,
        note=" ".join(str(raw.get("note") or "").split())[:120],
    )


async def research(
    llm: LLM, surface: str, *, context: str, src_label: str, usage: dict[str, int] | None = None
) -> Knowledge | None:
    """Claude에게 조사 1회. 브리지(claude_cli)면 '<model>-web'로 웹 검색을 허용한다. 실패하면 None (번역은 모름으로)."""
    s = get_settings()
    if not s.RESEARCH_ENABLED or not llm.enabled:
        return None
    web = bool(s.RESEARCH_WEB and llm.provider == "claude_cli")
    model = f"{llm.model}-web" if web else None
    prompt = render("research", surface=surface, context=context, src_label=src_label or "(미지정)")
    try:
        raw = await llm.complete_json(
            prompt,
            name="research",
            timeout=s.RESEARCH_TIMEOUT_S,
            temperature=0.0,
            max_tokens=700,
            usage=usage,
            model=model,
        )
    except LLMError as e:
        log.info(json.dumps({"event": "research", "ok": False, "reason": type(e).__name__}))
        return None
    k = parse(surface, raw, model=model or llm.model, web=web)
    log.info(
        json.dumps({"event": "research", "ok": True, "known": k.known, "conf": k.confidence, "sources": len(k.sources)})
    )
    return k


async def store(db: AsyncSession, k: Knowledge) -> LlmKnowledge:
    key = key_of(k.surface)
    row = (await db.execute(select(LlmKnowledge).where(LlmKnowledge.key == key))).scalar_one_or_none()
    if row is None:
        row = LlmKnowledge(key=key, surface=k.surface[:80])
        db.add(row)
    row.known, row.meaning, row.nuance, row.origin, row.era = k.known, k.meaning, k.nuance, k.origin, k.era
    row.register, row.polarity, row.group_hint = k.register, k.polarity, k.group_hint
    row.examples, row.sources, row.confidence = k.examples, k.sources, k.confidence
    row.model, row.web_used, row.updated_at = k.model, k.web_used, datetime.now(UTC)
    await db.flush()
    return row
