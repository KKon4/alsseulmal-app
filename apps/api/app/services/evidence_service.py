"""사전에 없는 표현의 근거 찾기 (ADR-010 ② Ground).

문제: 렉시콘에 없는 말('줴줴이야', '거제 야호', '쩔수')을 만나면 LLM이 철자가 비슷한 다른 말이나
축자 해석으로 **뜻을 지어냈다**.
해법: 탐지(span)에 덮이지 않은 낯선 어절을 골라, (1) 채굴 후보 테이블(term_candidates)과 (2) 말뭉치 600만 문장에서
실제 사용례를 pg_trgm `<%`(word_similarity, GIN 인덱스, 2~4ms)로 찾아 LLM에 **증거로만** 준다.
증거가 없으면 LLM은 '모름'으로 답해야 한다.

낯선 어절의 기준: kiwi 분석 점수가 EVIDENCE_OOV_SCORE 이하(표준어는 -11~-21, 신조어·밈은 -25~-39),
또는 고유명사·외국어·초성 태그, 또는 입력이 짧아(어절 ≤ 3) 전체가 한 표현일 때.
원문은 저장하지 않는다 — 피드백에는 표현(어절)과 말뭉치 문장만 남긴다.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy import text as sql
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.spotter import Span, Tok, get_kiwi, nospace, tokenize
from app.models import TermCandidate
from app.settings import get_settings

log = logging.getLogger("alss.evidence")

_WORD = re.compile(r"\S+")
_LAUGH = re.compile(r"^[ㅋㅎㅠㅜ~!?.…,]+$")
_NUM = re.compile(r"^\d+$")
_FLAG_TAGS = {"NNP", "SL", "SW", "UNK", "XR"}
_STRIP_TAGS_PREFIX = ("J", "E", "VCP", "XS", "S")  # 어절 끝의 조사·어미·접미사·기호는 표현에서 뗀다


@dataclass
class OovToken:
    token: str  # 조사·어미를 뗀 표현 (입력에 쓰인 꼴)
    start: int
    end: int
    score: float  # kiwi 분석 점수 (낮을수록 낯섦)
    reason: str  # score | tag | short_input


@dataclass
class Evidence:
    token: str
    start: int
    end: int
    sents: list[str] = field(default_factory=list)  # 말뭉치 사용례
    count: int = 0  # 말뭉치 건수 (EVIDENCE_COUNT_CAP 상한)
    groups: list[str] = field(default_factory=list)  # 사용례 출처의 주 집단 (상위 2)
    cand: dict[str, Any] | None = None  # term_candidates 요약
    reason: str = ""
    knowledge: Any = None  # knowledge_service.Knowledge — 말뭉치가 부족할 때 Claude 조사 결과(지식DB)

    @property
    def enough(self) -> bool:
        """'말뭉치 추정'을 허용할 만큼 사용례가 있는가."""
        return self.count >= get_settings().EVIDENCE_MIN_FOR_ESTIMATE

    def prompt_block(self, group_labels: dict[str, str]) -> str:
        head = f"- [{self.token}] 말뭉치 사용례 {self.count}건" + (
            "+" if self.count >= get_settings().EVIDENCE_COUNT_CAP else ""
        )
        if self.groups:
            head += " · 주로 " + "·".join(group_labels.get(g, g) for g in self.groups)
        lines = [head]
        if self.cand:
            c = self.cand
            if c.get("meaning"):
                lines.append(f"  채굴 초안 뜻(미검증): {c['meaning']}")
            for g in (c.get("glosses") or [])[:2]:
                lines.append(f"  참고 사전: {g}")
        for s_ in self.sents[: get_settings().EVIDENCE_K]:
            lines.append(f"  · {s_}")
        if self.knowledge is not None:
            lines.append("  " + self.knowledge.prompt_block().replace("\n", "\n  "))
        if not self.sents and not self.cand and not (self.knowledge is not None and self.knowledge.known):
            lines.append("  (사용례 없음 — 모르는 말로 다뤄야 함)")
        return "\n".join(lines)

    def to_record(self, *, with_text: bool = False) -> dict[str, Any]:
        """translations.output.v2.evidence 한 칸 — 건수·출처만. 표현(입력 조각)은 save_original일 때만 (원문 미저장)."""
        d: dict[str, Any] = {
            "count": self.count,
            "groups": self.groups,
            "cand": bool(self.cand),
            "reason": self.reason,
            "token_len": len(self.token),
            "knowledge": self.knowledge.to_record() if self.knowledge is not None else None,
        }
        if with_text:
            d["token"] = self.token
        return d


def _strip_tail(toks: list[Tok], text: str, start: int, end: int) -> tuple[str, int, int]:
    """어절 끝의 조사·어미·접미사·기호를 떼어 표현만 남긴다 ('줴줴이야' → '줴줴', '거제' 그대로)."""
    inside = [t for t in toks if t.start >= start and t.end <= end]
    while inside and inside[-1].tag.startswith(_STRIP_TAGS_PREFIX) and inside[-1].tag not in ("SL", "SN", "SW"):
        inside.pop()
    if not inside:
        return text[start:end], start, end
    e = inside[-1].end
    return text[start:e], start, e


def oov_candidates(text: str, spans: list[Span], *, max_n: int | None = None) -> list[OovToken]:
    """탐지에 덮이지 않은 낯선 어절 (최대 EVIDENCE_MAX_TOKENS). 입력이 짧고 탐지가 없으면 전체를 한 표현으로."""
    s = get_settings()
    max_n = max_n or s.EVIDENCE_MAX_TOKENS
    if not text.strip():
        return []
    toks = tokenize(text)
    kiwi = get_kiwi()
    covered = [(sp.start, sp.end) for sp in spans]
    out: list[OovToken] = []
    words = [(m.start(), m.end()) for m in _WORD.finditer(text)]

    def overlaps(a: int, b: int) -> bool:
        return any(not (b <= cs or a >= ce) for cs, ce in covered)

    for ws, we in words:
        if overlaps(ws, we):
            continue
        raw = text[ws:we]
        if _LAUGH.match(raw) or _NUM.match(raw):
            continue
        token, ts, te = _strip_tail(toks, text, ws, we)
        token = token.strip("\"'“”‘’()[]")
        if len(nospace(token)) < 2:
            continue
        inside = [t for t in toks if t.start >= ts and t.end <= te]
        tags = {t.tag for t in inside}
        try:
            score = float(kiwi.analyze(token, top_n=1)[0][1])
        except Exception:  # noqa: BLE001 — 분석 실패는 낯선 말로 본다
            score = -99.0
        # 표준어 어절은 -11~-21, 신조어·밈·오타는 -25 이하 (글자 수와 거의 무관 — 측정 2026-10-17)
        reason = ""
        if tags & _FLAG_TAGS and not (tags & {"SW"} and len(tags) == 1 and len(token) <= 1):
            reason = "tag"
        elif score <= s.EVIDENCE_OOV_SCORE:
            reason = "score"
        if reason:
            out.append(OovToken(token, ts, te, round(score, 2), reason))
    if not spans and len(words) <= 3 and len(nospace(text)) >= 3:
        whole = " ".join(text.split())
        whole = re.sub(r"[ㅋㅎㅠㅜ~!?.…,]+$", "", whole).strip()
        if whole and all(nospace(whole) != nospace(o.token) for o in out):
            out.insert(0, OovToken(whole, 0, len(text), -99.0, "short_input"))
    out.sort(key=lambda o: (o.reason != "short_input", o.score))
    return out[:max_n]


SENTS_SQL = sql(
    """
    SELECT cs.text, src.group_priors
    FROM corpus_sents cs JOIN corpus_sources src ON src.id = cs.source_id
    WHERE CAST(:tok AS text) <% cs.text AND cs.quality >= 0.3
    ORDER BY word_similarity(CAST(:tok AS text), cs.text) DESC, cs.n_chars ASC
    LIMIT :k
    """
)
COUNT_SQL = sql("SELECT count(*) FROM (SELECT 1 FROM corpus_sents WHERE CAST(:tok AS text) <% text LIMIT :cap) s")


def _top_groups(priors_list: list[dict[str, Any]], axis_of: dict[str, str]) -> list[str]:
    tally: dict[str, float] = {}
    for pri in priors_list:
        gens = {g: float(v) for g, v in (pri or {}).items() if axis_of.get(g) == "gen"}
        if gens:
            g = max(gens.items(), key=lambda kv: kv[1])[0]
            tally[g] = tally.get(g, 0.0) + 1
    return [g for g, _ in sorted(tally.items(), key=lambda kv: -kv[1])[:2]]


async def retrieve(db: AsyncSession, cands: list[OovToken], axis_of: dict[str, str]) -> list[Evidence]:
    """후보 표현마다 채굴 후보 + 말뭉치 사용례.

    표현마다 세이브포인트 — 하나가 실패해도(타임아웃 등) 나머지·번역은 계속.
    """
    s = get_settings()
    out: list[Evidence] = []
    timeout_ms = max(50, int(s.EVIDENCE_TIMEOUT_MS))
    for c in cands:
        ev = Evidence(c.token, c.start, c.end, reason=c.reason)
        try:
            async with db.begin_nested():
                await db.execute(sql(f"SET LOCAL statement_timeout = '{timeout_ms}ms'"))  # 숫자만 들어간다
                await _fill_candidate(db, ev, c)
                rows = (await db.execute(SENTS_SQL, {"tok": c.token, "k": s.EVIDENCE_K})).all()
                seen = {nospace(x) for x in ev.sents}
                priors = []
                for text_, pri in rows:
                    priors.append(pri)
                    if nospace(text_) not in seen:
                        ev.sents.append(str(text_)[:140])
                        seen.add(nospace(text_))
                cnt = (await db.execute(COUNT_SQL, {"tok": c.token, "cap": s.EVIDENCE_COUNT_CAP})).scalar() or 0
                ev.count = max(int(cnt), len(ev.sents))
                ev.groups = _top_groups(priors, axis_of)
        except Exception as e:  # noqa: BLE001 — 증거 검색 실패는 번역을 막지 않는다
            log.warning(
                json.dumps({"event": "evidence", "ok": False, "token_len": len(c.token), "reason": type(e).__name__})
            )
        out.append(ev)
    return out


async def _fill_candidate(db: AsyncSession, ev: Evidence, c: OovToken) -> None:
    """term_candidates에 같은 표현이 있으면 상태·초안 뜻·참고 사전·증거 문장을 붙인다."""
    key = nospace(c.token).lower()
    row = (
        await db.execute(select(TermCandidate).where(TermCandidate.surface == c.token).limit(1))
    ).scalar_one_or_none()
    if row is None:
        rid = (
            await db.execute(
                sql(
                    "SELECT id FROM term_candidates WHERE lower(replace(surface, ' ', '')) = :k "
                    "ORDER BY freq DESC LIMIT 1"
                ),
                {"k": key},
            )
        ).scalar_one_or_none()
        row = await db.get(TermCandidate, rid) if rid is not None else None
    if row is None:
        return
    d = row.draft or {}
    ev.cand = {
        "status": row.status,
        "freq": int(row.freq or 0),
        "meaning": str(d.get("meaning") or "") if row.status in ("drafted", "promoted") else "",
        "glosses": [str(g.get("gloss", ""))[:160] for g in (row.glosses or []) if g.get("gloss")][:2],
    }
    for e in row.evidence or []:
        if isinstance(e, dict) and e.get("text"):
            ev.sents.append(str(e["text"])[:140])


async def feedback(db: AsyncSession, evidences: list[Evidence], skip: set[str] | None = None) -> int:
    """미등록 표현을 후보로 (표현·말뭉치 문장만, 원문 없음). 사용례가 쌓인 기각 후보는 되살린다.

    skip: LLM이 '지식'으로 확실히 안 일반어·고유명사(예 '거제') — 후보로 넣지 않는다.
    """
    n = 0
    for ev in evidences:
        if ev.reason == "short_input" and len(ev.token.split()) > 3:
            continue
        if skip and nospace(ev.token).lower() in skip:
            continue
        # key_terms와 같은 상한(KEY_MAX): 표현 조각만 후보가 된다, 문장은 아니다 (원문 미저장)
        if len(nospace(ev.token)) < 2 or len(ev.token) > 15 or len(ev.token.split()) > 3:
            continue
        try:
            async with db.begin_nested():
                row = (
                    await db.execute(select(TermCandidate).where(TermCandidate.surface == ev.token).limit(1))
                ).scalar_one_or_none()
                sents = [{"text": t} for t in ev.sents[:5]]
                if row is None:
                    db.add(
                        TermCandidate(
                            surface=ev.token,
                            freq=max(1, ev.count),
                            freq_by_source={"user_unknown": 1},
                            evidence=sents,
                            status="new",
                        )
                    )
                else:
                    fbs = dict(row.freq_by_source or {})
                    fbs["user_unknown"] = int(fbs.get("user_unknown", 0)) + 1
                    row.freq_by_source = fbs
                    row.freq = max(int(row.freq or 0), ev.count)
                    if not row.evidence and sents:
                        row.evidence = sents
                    if (
                        row.status == "rejected"
                        and ev.count >= 10
                        and not str(row.reason).startswith(("slur", "derogatory", "blocklist"))
                    ):
                        row.status, row.reason = "new", "revive:user_unknown"
                n += 1
        except Exception as e:  # noqa: BLE001 — 동시 삽입 충돌 등은 피드백만 건너뛴다
            log.info(json.dumps({"event": "evidence_feedback", "ok": False, "reason": type(e).__name__}))
    return n
