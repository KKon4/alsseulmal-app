"""번역 파이프라인 v2 (개발명세서 6.1 + ADR-008).

정규화 → ① Spot(렉시콘 인덱스) → ② Sense 선택 → ③ Plan(상대 표현 후보) → ④ Retrieve(말투 예문·증거)
→ ⑤ Generate(슬롯 계획 프롬프트, 스트리밍) → ⑥ Verify/Rerank → ⑦ 확신도 v2 → 기록 → ⑧ 피드백(term_candidates)
LLM 없음·예산 초과·검증 전부 실패 → 템플릿 치환(span을 상대 표현으로 바꿔 끼움)이 '사전 경로'.

순서(사전 → RAG → LLM)는 바꾸지 않는다. LLM 호출은 app/ai/llm.py를 통해서만.
JSON 응답(translate)과 SSE(translate_stream)는 prepare / finalize를 공유한다.
공개 계약(경로·필드·SSE 이벤트·answered_by)은 v1 그대로.
"""

import asyncio
import hashlib
import json
import logging
import re
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy import text as sql
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai import judge as judge_mod
from app.ai import verify
from app.ai.confidence import Breakdown, confidence_v2, corrected_cos, resolve_score
from app.ai.embed import Embedder
from app.ai.llm import LLM, LLMError, LLMTimeout, LLMUnavailable, parse_json
from app.ai.prompts import render
from app.ai.spotter import LexiconIndex, Span
from app.ai.stream_extract import PhraseExtractor
from app.models import Group, TermCandidate, Translation
from app.schemas import MOODS, ApiError, SourceRef, TranslateResult
from app.services import (
    budget,
    evidence_service,
    group_service,
    knowledge_service,
    learn_service,
    lexicon_service,
    plan_service,
    sense_service,
    style_rag,
)
from app.services.dict_service import DictHit
from app.services.evidence_service import Evidence
from app.services.plan_service import Slot, build_from_spans
from app.services.sense_service import Resolved
from app.services.style_rag import StyleBundle
from app.services.textnorm import core, normalize, nospace
from app.settings import get_settings

log = logging.getLogger("alss.translate")

CHIP_KEYS = ("relation", "situation", "mood")
BASES = ("사전", "말뭉치", "지식DB", "지식", "모름")
UNKNOWN_HINT = (
    "사전·말뭉치에 없는 말이에요 — 오타이거나 아주 새로운 표현일 수 있어요. 커뮤니티에 물어보면 사전에 올라가요"
)
SEEN_HINT = (
    "말뭉치에 {n}건 보이지만 뜻이 확정되지 않은 표현이에요(밈·추임새일 수 있어요) — 커뮤니티에 물어보면 사전에 올라가요"
)
_GUESS = re.compile(r"추정|불명확|분명하지 않|확실하지 않|알 수 없")


@dataclass
class Owner:
    """번역 기록의 주인. 원문은 save_original일 때만 남긴다."""

    user_id: int | None = None
    trial_token: str | None = None
    device_id: str | None = None
    save_original: bool = False


@dataclass
class Outcome:
    result: TranslateResult
    error: ApiError | None = None
    llm_called: bool = False
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class Prep:
    raw_text: str
    text: str
    src: list[str]
    tgt: list[str]
    mode: str
    groups: dict[str, Group]
    lang_codes: set[str]
    index: LexiconIndex
    spans: list[Span]
    resolved: list[Resolved]
    slots: list[Slot]
    hits: list[DictHit]
    exact: Slot | None
    dict_only: bool
    budget_blocked: bool
    chips: dict[str, str] = field(default_factory=dict)
    langs: set[str] = field(default_factory=lambda: {"ko"})  # 탐지에 켠 렉시콘 언어 (입력·출력 재탐지 공통)
    style: StyleBundle = field(default_factory=StyleBundle)
    evidence: list[Evidence] = field(default_factory=list)  # ② 사전에 없는 표현의 말뭉치 근거 (ADR-010)
    qvec: list[float] | None = None
    prompt: str = ""
    grounding: str = ""  # 심판에게 주는 근거 요약 (슬롯 뜻 + 사용례 건수)
    src_label: str = ""
    tgt_label: str = ""
    cache_key: str = ""
    timings: dict[str, int] = field(default_factory=dict)
    t0: float = field(default_factory=time.monotonic)

    @property
    def kor_tgts(self) -> list[str]:
        return [g for g in self.tgt if g not in self.lang_codes]

    @property
    def lang_tgts(self) -> list[str]:
        return [g for g in self.tgt if g in self.lang_codes]

    def verify_ctx(
        self, term_groups: dict[int, set[str]] | None = None, ignored: set[int] | None = None
    ) -> verify.VerifyContext:
        """ignored: LLM이 '이 문장에선 그 뜻이 아니다'라고 한 슬롯의 term_id — 검증 기준(뜻·잔존·뜻풀이)에서 뺀다."""
        slots = [sl for sl in self.slots if sl.resolved.sense.term_id not in (ignored or set())]
        return verify.VerifyContext(
            self.text, slots, self.kor_tgts, self.tgt, self.lang_codes, term_groups or {}, self.langs, ignored or set()
        )

    def ignored_ids(self, out: dict[str, Any]) -> set[int]:
        """LLM ignored_terms(입력에 쓰인 꼴) → 슬롯 term_id.

        탐지가 틀린 일반어('다음 경기'의 '다음')를 큰 LLM이 걸러낸다.
        """
        names = [nospace(x).lower() for x in out.get("ignored_terms") or [] if nospace(x)]
        ids: set[int] = set()
        for sl in self.slots:
            span, head = nospace(sl.resolved.span.text).lower(), nospace(sl.surface).lower()
            if any(n in span or span in n or n == head for n in names):
                ids.add(sl.resolved.sense.term_id)
        return ids


def _mood(v: Any, register: str = "") -> str:
    """LLM이 'A|B|C'처럼 열거형을 그대로 베끼는 경우가 있어 첫 유효 값을 고른다."""
    for cand in str(v or "").replace("/", "|").split("|") + [register]:
        c = cand.strip()
        if c in MOODS:
            return c
    return "중립"


# key_terms는 '표현' 조각이어야 한다. 문장 통째(원문)는 사전·카드로 흘러가면 안 된다 (원문 미저장 규칙, QA-2)
KEY_MAX_CHARS = 15
KEY_MAX_WORDS = 3


def _contains_original(value: str, text: str) -> bool:
    c = core(text)
    return len(c) >= 6 and c in core(value)


def strip_original(out: dict[str, Any], text: str) -> dict[str, Any]:
    """LLM 출력에서 입력 문장 통째가 들어간 부분을 걷어낸다."""
    c = core(text)
    keys = []
    for k in out.get("key_terms") or []:
        k = " ".join(str(k).split())
        kc = core(k)
        if not kc or len(k) > KEY_MAX_CHARS or len(k.split()) > KEY_MAX_WORDS:
            continue
        if len(c) >= 6 and len(kc) >= 0.6 * len(c):  # 긴 입력의 대부분(=문장 통째)은 표현이 아니다
            continue
        keys.append(k)
    out["key_terms"] = keys
    out["used_terms"] = [u for u in out.get("used_terms") or [] if not _contains_original(u, text)]
    for f in ("meaning", "context_hint"):
        if _contains_original(out.get(f) or "", text):
            out[f] = ""
    return out


def _sanitize(out: dict[str, Any], tgt_groups: list[str], lang_codes: set[str]) -> dict[str, Any]:
    foreign_raw = out.get("foreign") or {}
    allowed = [g for g in tgt_groups if g in lang_codes]
    kor = [g for g in tgt_groups if g not in lang_codes]
    foreign: dict[str, str] = {}
    if isinstance(foreign_raw, dict) and kor:
        for k, v in foreign_raw.items():
            if isinstance(v, str) and v.strip() and v.strip() != "...":
                key = k if k in allowed else (allowed[0] if len(allowed) == 1 else None)
                if key:
                    foreign[key] = v.strip()
    register = str(out.get("register") or "").strip()
    if "|" in register or register == "...":
        register = ""
    return {
        "phrase": str(out.get("phrase") or "").strip(),
        "meaning": str(out.get("meaning") or "").strip(),
        "mood": _mood(out.get("mood"), register),
        "register": register,
        "foreign": foreign,
        "context_hint": str(out.get("context_hint") or "").strip(),
        "used_terms": [str(x) for x in (out.get("used_terms") or []) if isinstance(x, str)][:8],
        "key_terms": [str(x) for x in (out.get("key_terms") or []) if isinstance(x, str) and x.strip()][:3],
        "ignored_terms": [str(x) for x in (out.get("ignored_terms") or []) if isinstance(x, str) and x.strip()][:5],
        "known": None if out.get("known") is None else bool(out.get("known")),
        "resolution": _clean_resolution(out.get("resolution")),
    }


def _clean_resolution(raw: Any) -> list[dict[str, Any]]:
    """LLM의 표현별 해석 [{expr, meaning, basis, confidence}] — 기록·심판·확신도에 쓴다."""
    out: list[dict[str, Any]] = []
    if not isinstance(raw, list):
        return out
    for it in raw[:8]:
        if not isinstance(it, dict):
            continue
        basis = str(it.get("basis") or "").strip()
        try:
            conf = max(0.0, min(1.0, float(it.get("confidence", 0.5))))
        except (TypeError, ValueError):
            conf = 0.5
        out.append(
            {
                "expr": " ".join(str(it.get("expr") or "").split())[:40],
                "meaning": " ".join(str(it.get("meaning") or "").split())[:80],
                "basis": basis if basis in BASES else "모름",
                "confidence": round(conf, 2),
            }
        )
    return out


def _grounded_basis(out: dict[str, Any], prep: Prep) -> str:
    """출력의 근거 등급: 사전(슬롯) > 말뭉치(사용례 ≥ EVIDENCE_MIN_FOR_ESTIMATE) > 지식 > 모름.

    resolution이 없는 응답(옛 형식)은 '지식'으로 본다 — 모름 판정은 LLM이 명시(known=false·basis 모름)했거나
    뜻에 '추정·불명확'이라고 썼을 때만.
    """
    bases = {r["basis"] for r in out.get("resolution") or []}
    if prep.resolved:  # 사전(후보 포함)에 있는 표현은 '모름'이 아니다 — LLM이 known=false라 해도 사전 뜻으로 옮긴다
        return "사전"
    if out.get("known") is False:
        return "모름"
    if bases and bases <= {"모름"}:
        return "모름"
    if "말뭉치" in bases or ("지식" not in bases and "사전" not in bases and any(e.enough for e in prep.evidence)):
        return "말뭉치"
    if "지식DB" in bases or any(e.knowledge is not None and e.knowledge.known for e in prep.evidence):
        return "지식DB"
    # 근거가 전혀 없는 낯선 말(사용례 0·조사 없음·사전 없음): LLM이 '지식'이라 해도 아주 확실할 때만 믿는다
    # (심판·조사가 시간 초과로 빠졌을 때의 안전망)
    no_evidence = all(e.count == 0 and not (e.knowledge and e.knowledge.known) for e in prep.evidence)
    if prep.evidence and out.get("resolution") and no_evidence:  # resolution이 없는 옛 형식 응답은 그대로 '지식'
        claims = [r["confidence"] for r in out.get("resolution") or [] if r["basis"] != "모름" and r["meaning"]]
        return "지식" if max(claims or [0.0]) >= get_settings().KNOWLEDGE_ONLY_MIN_CONF else "모름"
    return "지식"


def _apply_grounding(out: dict[str, Any], prep: Prep) -> dict[str, Any]:
    """근거 등급에 따라 솔직하게: 모름 → 입력 그대로 + 안내, 말뭉치 추정 → 안내 접두. (확신도 상한은 _breakdown)"""
    basis = _grounded_basis(out, prep)
    if basis != "모름" and not prep.resolved and _GUESS.search(out.get("meaning") or ""):
        basis = "모름"  # LLM이 '추정·불명확'이라 쓴 뜻은 뜻이 아니다 (안전망)
    out["_basis"] = basis
    if basis == "사전" and out.get("known") is False:
        out["known"] = None  # 사전 표현을 LLM이 모른다고 한 경우: 사전 뜻을 따르고, 미검증이면 안내만
        if not out.get("meaning"):
            _fill_meaning(out, prep)
        if not any(r.sense.verified for r in prep.resolved):
            note = "사전 후보(아직 검증 전) 뜻으로 옮겼어요"
            out["context_hint"] = note + (" · " + out["context_hint"] if out.get("context_hint") else "")
    if basis == "모름":
        out["known"] = False
        out["phrase"] = out.get("phrase") or prep.text
        out["meaning"] = ""
        out["context_hint"] = _unknown_hint(prep)
    elif basis == "말뭉치":
        n = max([e.count for e in prep.evidence] or [0])
        prefix = f"말뭉치 {n}{'+' if n >= get_settings().EVIDENCE_COUNT_CAP else ''}개 문장으로 추정한 뜻이에요"
        if not (out.get("context_hint") or "").startswith("말뭉치"):
            out["context_hint"] = prefix + (" · " + out["context_hint"] if out.get("context_hint") else "")
    elif basis == "지식DB":
        ks = [e.knowledge for e in prep.evidence if e.knowledge is not None and e.knowledge.known]
        n_src = sum(len(k.sources) for k in ks)
        prefix = f"AI가 최신 정보로 조사한 뜻이에요(출처 {n_src}개)" if n_src else "AI가 조사한 뜻이에요(출처 미확인)"
        if not (out.get("context_hint") or "").startswith("AI가"):
            out["context_hint"] = prefix + (" · " + out["context_hint"] if out.get("context_hint") else "")
    return out


def _unknown_hint(prep: Prep) -> str:
    """사용례가 꽤 있는데 뜻을 못 정한 말(밈·추임새)과 아예 없는 말을 구분해 안내한다."""
    s = get_settings()
    n = max([e.count for e in prep.evidence] or [0])
    if n >= s.EVIDENCE_MIN_FOR_ESTIMATE:
        return SEEN_HINT.format(n=f"{n}{'+' if n >= s.EVIDENCE_COUNT_CAP else ''}")
    return UNKNOWN_HINT


def _unknown_answer(prep: Prep, out: dict[str, Any]) -> dict[str, Any]:
    """심판이 '근거 없음(지어냄)'으로 판정 → 모르는 말로 솔직하게 (뜻을 지어낸 문장을 내보내지 않는다)."""
    o = dict(out)
    o["known"] = False
    o["phrase"] = prep.text
    o["meaning"] = ""
    o["context_hint"] = _unknown_hint(prep)
    o["resolution"] = [{"expr": e.token, "meaning": "", "basis": "모름", "confidence": 0.0} for e in prep.evidence]
    o["_basis"] = "모름"
    return o


def _clean_chips(chips: dict[str, str | None] | None) -> dict[str, str]:
    out: dict[str, str] = {}
    for k in CHIP_KEYS:
        v = " ".join(str((chips or {}).get(k) or "").split())[:20]
        if v:
            out[k] = v
    return out


def _exact_slot(text: str, slots: list[Slot], kor_tgts: list[str], lang_tgts: list[str]) -> Slot | None:
    """문장 전체(웃음·문장부호 제외)가 span 하나 + 그 sense가 verified + 상대 집단 검증 등가 표현이 있으면 그 슬롯."""
    c = core(text)
    for sl in slots:
        if core(sl.resolved.span.text) != c or not sl.resolved.sense.verified:
            continue
        if kor_tgts and sl.verified_phrases(kor_tgts):
            return sl
        if not kor_tgts and any(sl.foreign.get(g) for g in lang_tgts):
            return sl
    return None


async def _embed_all(
    embedder: Embedder, text: str, cands: dict[int, list[sense_service.SenseCand]]
) -> tuple[list[float] | None, dict[int, list[float]]]:
    """문장 + 후보 sense 뜻을 임베딩 1회(배치)로. 실패하면 둘 다 없음 (RAG·문맥 가중 생략, QA-1)."""
    if not embedder.enabled:
        return None, {}
    senses = [c for cs in cands.values() for c in cs]
    try:
        vecs = await embedder.embed([text] + [c.short_meaning for c in senses], kind="query")
    except Exception as e:  # noqa: BLE001 — 임베딩 타임아웃·오류 → RAG만 건너뛰고 계속
        log.warning(json.dumps({"event": "embed", "ok": False, "reason": type(e).__name__}))
        return None, {}
    return vecs[0], {c.sense_id: v for c, v in zip(senses, vecs[1:], strict=True)}


def _ms(t: float) -> int:
    return int((time.monotonic() - t) * 1000)


async def prepare(
    db: AsyncSession,
    text_raw: str,
    src: list[str],
    tgt: list[str],
    mode: str,
    *,
    llm: LLM,
    embedder: Embedder,
    chips: dict[str, str | None] | None = None,
) -> Prep:
    s = get_settings()
    stage = s.PIPELINE_STAGE
    groups = await group_service.by_code(db)
    unknown = [c for c in src + tgt if c not in groups]
    if unknown:
        raise ValueError(f"알 수 없는 집단: {', '.join(unknown)}")
    lang_codes = {c for c, g in groups.items() if g.axis == "lang"}
    kor_tgts = [g for g in tgt if g not in lang_codes]
    lang_tgts = [g for g in tgt if g in lang_codes]
    text, _emojis = normalize(text_raw)  # 정규화
    if not core(text):  # 이모티콘·웃음만 → 번역할 말이 없음
        raise ValueError("번역할 말을 입력해 주세요 (이모티콘·웃음만은 번역할 수 없어요)")
    timings: dict[str, int] = {}

    t = time.monotonic()  # ① Spot — 전 집단, deprecated 제외 (집단은 ②에서 가중)
    index = await lexicon_service.get_index(db)
    langs = lexicon_service.spot_langs(groups, src + tgt)
    spans = index.spot(text, langs=langs) if stage != "llm" else []
    cands = await sense_service.load(db, [sp.term_id for sp in spans])
    timings["spot_ms"] = _ms(t)

    blocked = await budget.exceeded(db)
    pre_dict_only = stage == "dict" or not llm.enabled or blocked
    qvec, meaning_vecs = (None, {}) if pre_dict_only or stage == "llm" else await _embed_all(embedder, text, cands)

    resolved = sense_service.select(spans, cands, src, qvec)  # ② Sense 선택
    hits = [r.to_hit() for r in resolved]

    t = time.monotonic()  # ③ Plan — 렉시콘 kNN은 LLM 경로에서만 (사전 경로는 검증 등가 표현·뜻만)
    try:
        async with db.begin_nested():
            slots = await plan_service.build(
                db, resolved, tgt, lang_codes, meaning_vecs=meaning_vecs, with_lexicon=not pre_dict_only
            )
    except Exception as e:  # noqa: BLE001 — pgvector 조회 실패 → 등가 표현·뜻만으로 계획
        log.warning(json.dumps({"event": "plan", "ok": False, "reason": type(e).__name__}))
        slots = await plan_service.build(db, resolved, tgt, lang_codes, with_lexicon=False)
    timings["plan_ms"] = _ms(t)

    exact = _exact_slot(text, slots, kor_tgts, lang_tgts)
    dict_only = pre_dict_only or (exact is not None and s.DICT_ONLY_WHEN_HIT)
    cache_key = hashlib.sha256(
        json.dumps([text, sorted(src), sorted(tgt), _clean_chips(chips)], ensure_ascii=False).encode()
    ).hexdigest()
    prep = Prep(
        text_raw,
        text,
        src,
        tgt,
        mode,
        groups,
        lang_codes,
        index,
        spans,
        resolved,
        slots,
        hits,
        exact,
        dict_only,
        blocked,
    )
    prep.chips, prep.qvec, prep.timings, prep.langs = _clean_chips(chips), qvec, timings, langs
    prep.cache_key = cache_key
    if dict_only:
        return prep

    if s.EVIDENCE_ENABLED and stage != "llm":  # ② Ground — 사전에 없는 표현의 말뭉치 근거 (ADR-010)
        t = time.monotonic()
        try:
            oov = evidence_service.oov_candidates(text, spans)
            if oov:
                async with db.begin_nested():
                    prep.evidence = await evidence_service.retrieve(db, oov, {c: g.axis for c, g in groups.items()})
        except Exception as e:  # noqa: BLE001 — 근거 검색 실패는 번역을 막지 않는다
            log.warning(json.dumps({"event": "evidence", "ok": False, "reason": type(e).__name__}))
        timings["evidence_ms"] = _ms(t)
        if (
            prep.evidence and s.RESEARCH_ENABLED
        ):  # 지식DB: 말뭉치가 부족한 표현은 조사 결과를 먼저 보고, 없으면 Claude가 조사
            t = time.monotonic()
            try:
                await _consult_knowledge(db, prep, llm, group_service.profile(groups, src)[0])
            except Exception as e:  # noqa: BLE001
                log.warning(json.dumps({"event": "research", "ok": False, "reason": type(e).__name__}))
            timings["research_ms"] = _ms(t)

    if stage in ("llm_dict_rag", "full"):  # ④ Retrieve
        t = time.monotonic()
        try:
            async with db.begin_nested():  # 검색이 실패해도 트랜잭션은 살린다
                prep.style = await style_rag.retrieve(
                    db,
                    embedder,
                    text,
                    qvec,
                    tgt=tgt,
                    src=src,
                    planned_term_ids=[tid for sl in slots for tid in sl.planned_term_ids()],
                    sense_ids=[r.sense.sense_id for r in resolved],
                )
        except Exception as e:  # noqa: BLE001 — 임베딩 타임아웃·오류 → RAG만 건너뛰고 계속 (QA-1)
            log.warning(json.dumps({"event": "rag", "ok": False, "reason": type(e).__name__}))
            prep.style = StyleBundle()
        timings["rag_ms"] = _ms(t)

    src_lbl, src_style = group_service.profile(groups, src)
    tgt_lbl, tgt_style = group_service.profile(groups, kor_tgts or lang_tgts)
    if kor_tgts and lang_tgts:
        lang_labels = ", ".join(groups[g].label for g in lang_tgts)
        lang_style = " / ".join(f"{groups[g].label}: {groups[g].style}" for g in lang_tgts)
        tgt_lbl += f" (phrase는 한국어로. 외국어 {lang_labels} Slang은 foreign 필드에만 — {lang_style})"
    elif kor_tgts:
        tgt_lbl += " (phrase는 한국어 문장으로)"
    use_slots = slots if stage != "llm" else []
    evidence_lines = [
        f"- [{sl.resolved.span.text}] {e}"
        for sl in use_slots
        for e in (prep.style.evidence.get(sl.resolved.sense.sense_id) or sl.resolved.sense.examples[:1])
    ]
    chip_labels = {"relation": "관계", "situation": "상황", "mood": "분위기"}
    slot_lines = "\n".join(sl.prompt_line(groups, kor_tgts, lang_tgts) for sl in use_slots)
    group_labels = {c: g.label for c, g in groups.items()}
    unknown_block = (
        "\n".join(e.prompt_block(group_labels) for e in prep.evidence)
        or "(해당 없음 — 낯선 표현이 없거나 전부 사전에 있음)"
    )
    prep.src_label, prep.tgt_label = src_lbl, tgt_lbl
    prep.grounding = "\n".join(
        [f"- 사전: [{sl.resolved.span.text}] = {sl.resolved.sense.short_meaning}" for sl in use_slots]
        + [
            f"- 사용례 {e.count}건: [{e.token}]" + (" — " + " / ".join(e.sents[:3]) if e.sents else " (없음)")
            for e in prep.evidence
        ]
        + [
            f"- AI 조사(지식DB): [{e.token}] = {e.knowledge.meaning} "
            f"(확신 {e.knowledge.confidence:.2f}, 출처 {len(e.knowledge.sources)})"
            for e in prep.evidence
            if e.knowledge is not None and e.knowledge.known
        ]
    )
    prep.prompt = render(  # ⑤ 프롬프트 조립
        "translate_v2",
        src_group_labels=src_lbl,
        src_group_style=src_style,
        tgt_group_labels=tgt_lbl,
        tgt_group_style=tgt_style,
        slot_plan=slot_lines or "(없음 — 사전에 없는 말)",
        evidence="\n".join(evidence_lines) or "(없음)",
        unknown_evidence=unknown_block,
        examples=prep.style.prompt_block(groups),
        chips=" · ".join(f"{chip_labels[k]}: {v}" for k, v in prep.chips.items()) or "(미지정)",
        text=text,
        foreign_hint=json.dumps({lang_tgts[0]: "..."}) if lang_tgts and kor_tgts else "{}",
    )
    return prep


def _fill_meaning(out: dict[str, Any], prep: Prep) -> None:
    if not out["meaning"] and prep.resolved:
        out["meaning"] = " · ".join(
            dict.fromkeys(r.sense.short_meaning for r in sorted(prep.resolved, key=lambda r: r.span.start))
        )


def _template(prep: Prep) -> dict[str, Any]:
    """⑧ 템플릿 치환 (사전 경로·폴백). 정확 일치면 그 슬롯만 (v1 build_from_dict([exact])와 같은 동작)."""
    slots = [prep.exact] if prep.exact is not None else prep.slots
    out = build_from_spans(prep.text, slots, prep.tgt, prep.lang_codes)
    out["mood"] = _mood(out["register"], "")
    return out


def _template_glosses(prep: Prep) -> bool:
    """템플릿이 상대 집단 표현 없이 표준어 뜻(source=meaning)을 끼워 넣는 슬롯이 있는가."""
    if not prep.kor_tgts:
        return False
    slots = [prep.exact] if prep.exact is not None else prep.slots
    return any((c := sl.best(prep.kor_tgts)) is not None and c.source == "meaning" for sl in slots)


def _fallback(prep: Prep, e: Exception | None) -> tuple[dict[str, Any], ApiError | None]:
    out = _template(prep)
    hint = "사전에 없는 말이에요" if not out["phrase"] else None
    if prep.budget_blocked:
        return out, ApiError(
            code="BUDGET_EXCEEDED", message="이번 달 AI 사용량을 다 써서 사전 결과만 보여드려요", hint=hint
        )
    if isinstance(e, LLMUnavailable) or e is None:
        return out, ApiError(code="LLM_UNAVAILABLE", message="AI 연결이 없어 사전 결과만 보여드려요", hint=hint)
    if isinstance(e, LLMTimeout):
        return out, ApiError(code="LLM_TIMEOUT", message="AI 응답 지연 — 사전 결과만 보여드려요", hint=hint)
    return out, ApiError(code="LLM_ERROR", message="AI 응답 오류 — 사전 결과만 보여드려요", hint=hint)


def _dict_outcome(prep: Prep) -> tuple[dict[str, Any], str, ApiError | None]:
    """LLM을 부르지 않는 경로: 단계 dict / 정확 일치 / LLM 없음·예산 초과."""
    s = get_settings()
    if s.PIPELINE_STAGE == "dict":
        return _template(prep), "dict", None
    if prep.exact is not None:
        return _template(prep), "dict", (_fallback(prep, None)[1] if prep.budget_blocked else None)
    out, err = _fallback(prep, None)
    return out, "fallback", err


TERM_GROUPS_SQL = sql(
    "SELECT s.term_id, g.code FROM senses s JOIN groups g ON g.id = s.group_id "
    "WHERE s.term_id = ANY(CAST(:ids AS int[]))"
)


async def _verify(
    db: AsyncSession, prep: Prep, outs: list[dict[str, Any]], embedder: Embedder
) -> list[verify.VerifyResult]:
    """후보 전부를 한 번에 검증. 출력에 남은 표현 중 usage가 빈 것은 sense 집단을 SQL 1번으로 본다."""
    phrases = [o["phrase"] for o in outs]
    found = [sp.term_id for p in phrases for sp in prep.index.spot(p, fuzzy=False, langs=prep.langs)]
    ids = sorted({tid for tid in found if not prep.index.entries[tid].usage})
    term_groups: dict[int, set[str]] = {}
    if ids:
        for tid, code in (await db.execute(TERM_GROUPS_SQL, {"ids": ids})).all():
            term_groups.setdefault(tid, set()).add(code)
    results: list[verify.VerifyResult] = []
    for o, ph in zip(outs, phrases, strict=True):  # 후보마다 LLM이 무시한 슬롯이 다를 수 있다 (보통 1개)
        ctx = prep.verify_ctx(term_groups, prep.ignored_ids(o))
        results += await verify.verify_candidates([ph], ctx, prep.index, embedder)
    return results


def _best(outs: list[dict[str, Any]], results: list[verify.VerifyResult]) -> tuple[dict[str, Any], verify.VerifyResult]:
    i = max(range(len(results)), key=lambda k: (results[k].passed, results[k].score, -k))
    return outs[i], results[i]


def _parse_out(raw: Any, prep: Prep) -> dict[str, Any] | None:
    out = strip_original(_sanitize(raw if isinstance(raw, dict) else {}, prep.tgt, prep.lang_codes), prep.text)
    if not out["phrase"] and out.get("known") is not False:
        return None
    _fill_meaning(out, prep)
    return _apply_grounding(out, prep)


async def _generate_candidates(prep: Prep, llm: LLM, usage: dict[str, int]) -> list[dict[str, Any]]:
    """비스트리밍 후보 n개 (TRANSLATE_CANDIDATES). 전부 실패하면 첫 오류를 올린다."""
    s = get_settings()
    n = max(1, s.TRANSLATE_CANDIDATES)
    calls = [
        llm.complete_json(
            prep.prompt,
            name="translate",
            timeout=s.LLM_TIMEOUT_S,
            temperature=s.LLM_TEMPERATURE_TRANSLATE,
            max_tokens=s.LLM_MAX_TOKENS_TRANSLATE,
            usage=usage,
        )
        for _ in range(n)
    ]
    raws = await asyncio.gather(*calls, return_exceptions=True)
    outs = [o for r in raws if not isinstance(r, BaseException) and (o := _parse_out(r, prep))]
    if not outs:
        errs = [r for r in raws if isinstance(r, LLMError)]
        raise errs[0] if errs else LLMError("phrase 비어 있음")
    return outs


async def _rerank(
    db: AsyncSession, prep: Prep, outs: list[dict[str, Any]], llm: LLM, embedder: Embedder, usage: dict[str, int]
) -> tuple[dict[str, Any], str, bool, verify.VerifyResult]:
    """⑥ 검증·재순위: (출력, 경로, 재생성 여부, 검증 결과). full 단계가 아니면 검증 점수만 남기고 그대로 쓴다."""
    s = get_settings()
    t = time.monotonic()
    results = await _verify(db, prep, outs, embedder)
    out, best = _best(outs, results)
    regen = False
    jr: judge_mod.JudgeResult | None = None
    if out.get("_basis") == "모름":  # 모르는 말로 솔직하게 답한 경우: 심판·재생성 불필요
        prep.timings["verify_ms"] = _ms(t)
        return out, "llm", False, best
    if s.PIPELINE_STAGE == "full" and best.passed and s.JUDGE_ENABLED:  # ④ 독립 심판 (ADR-010)
        jr = await _judge(prep, out, llm, usage)
        if jr is not None and jr.verdict == "unknown":
            prep.timings["verify_ms"] = _ms(t)
            return _unknown_answer(prep, out), "llm", False, best
    if s.PIPELINE_STAGE == "full" and (not best.passed or (jr is not None and not jr.passed)):
        try:
            note = verify.feedback(best, prep.verify_ctx()) if not best.passed else ""
            if jr is not None and not jr.passed:
                note += jr.feedback()
            raw2 = await llm.complete_json(
                prep.prompt + note,
                name="translate_retry",
                timeout=s.LLM_TIMEOUT_S,
                temperature=s.LLM_TEMPERATURE_TRANSLATE,
                max_tokens=s.LLM_MAX_TOKENS_TRANSLATE,
                usage=usage,
            )
            out2 = _parse_out(raw2, prep)
        except LLMError:
            out2 = None
        if out2 is not None:
            regen = True
            if not out2["meaning"] and out2.get("_basis") != "모름":
                out2["meaning"] = out["meaning"]
            [r2] = await _verify(db, prep, [out2], embedder)
            if out2.get("_basis") == "모름":
                prep.timings["verify_ms"] = _ms(t)
                return out2, "llm", True, r2
            if r2.passed or r2.score > best.score:
                out, best = out2, r2
            if jr is not None and not jr.passed and s.JUDGE_ENABLED:  # 재생성 뒤 심판 1회 더 — 지어냄이 남으면 모름
                jr2 = await _judge(prep, out, llm, usage)
                if jr2 is not None and (jr2.verdict == "unknown" or jr2.fabricated):
                    prep.timings["verify_ms"] = _ms(t)
                    return _unknown_answer(prep, out), "llm", True, best
                jr = jr2 or jr
        elif jr is not None and jr.fabricated:
            prep.timings["verify_ms"] = _ms(t)
            return _unknown_answer(prep, out), "llm", False, best
    if jr is not None:
        out["_judge"] = jr.to_record()
    path = "llm"
    if s.PIPELINE_STAGE == "full" and not best.passed:
        tmpl = _template(prep)
        if tmpl["phrase"]:  # ⑧ 템플릿 치환이 가능하면 LLM 출력 대신 (검증 통과 못한 문장은 내지 않는다)
            [tbest] = await _verify(db, prep, [tmpl], embedder)
            # 큰 LLM(Claude)은 템플릿보다 낫다 (ADR-009): 템플릿이 표준어 뜻을 끼워 넣으면
            # (뜻풀이 — 풀이문과 코사인이 높아 검증 점수로는 못 거른다) LLM 출력을 두고,
            # 아니면 템플릿이 검증을 통과할 때만 바꾼다
            # LLM이 탐지가 틀렸다고 한 슬롯이 있으면 그 슬롯을 끼워 넣는 템플릿도 틀린 것.
            # 둘 다 검증에 떨어지면 LLM 문장을 둔다 — 점수 차는 작고(뜻 보존 코사인은 뜻풀이에 후하다) 템플릿은 어색하다
            better = not _template_glosses(prep) and not out.get("ignored_terms") and tbest.passed
            if not s.TEMPLATE_ONLY_IF_BETTER or better:
                out, path, best = tmpl, "fallback", tbest
    prep.timings["verify_ms"] = _ms(t)
    return out, path, regen, best


async def _consult_knowledge(db: AsyncSession, prep: Prep, llm: LLM, src_label: str) -> None:
    """말뭉치 사용례가 부족한 낯선 표현: 지식DB(llm_knowledge) → 없으면 Claude 조사(요청당 1건, 시간 상한) → 저장."""
    # 말뭉치 사용례가 있어도 뜻이 드러나지 않는 밈('모라카노')이 많다 → 사전에 없는 표현은 모두 지식DB를 본다
    need = [
        e for e in prep.evidence if not (e.cand and e.cand.get("status") == "promoted") and len(nospace(e.token)) >= 2
    ]
    if not need:
        return
    async with db.begin_nested():
        found = await knowledge_service.lookup(db, [e.token for e in need])
    for e in need:
        if e.token in found:
            e.knowledge = found[e.token]
    if any(e.knowledge is not None for e in need) or not llm.enabled:
        return  # 지식DB에 하나라도 있으면(전체 표현 또는 그 조각) 추가 조사 없음 — 요청당 조사 1건 상한
    target = need[0]  # 가장 낯선 것 하나만 (짧은 입력은 전체 표현이 먼저 온다) — 지연 상한
    k = await knowledge_service.research(llm, target.token, context=prep.text, src_label=src_label)
    if k is None:
        return
    target.knowledge = k
    try:
        async with db.begin_nested():
            await knowledge_service.store(db, k)
        await db.commit()
    except Exception as ex:  # noqa: BLE001 — 저장 실패해도 이번 응답에는 쓴다
        log.info(json.dumps({"event": "knowledge_store", "ok": False, "reason": type(ex).__name__}))


async def _judge(prep: Prep, out: dict[str, Any], llm: LLM, usage: dict[str, int]) -> judge_mod.JudgeResult | None:
    chip_labels = {"relation": "관계", "situation": "상황", "mood": "분위기"}
    t = time.monotonic()
    jr = await judge_mod.judge(
        llm,
        text=prep.text,
        candidate=out,
        grounding=prep.grounding,
        src_label=prep.src_label,
        tgt_label=prep.tgt_label,
        chips=" · ".join(f"{chip_labels[k]}: {v}" for k, v in prep.chips.items()),
        usage=usage,
    )
    prep.timings["judge_ms"] = prep.timings.get("judge_ms", 0) + _ms(t)
    return jr


# ---------- 응답 캐시 (같은 입력·집단·상황 → 구독 사용량 절약) ----------
_cache: dict[str, tuple[float, dict[str, Any], str, dict[str, Any] | None]] = {}


def _cache_get(key: str) -> tuple[dict[str, Any], str, dict[str, Any] | None] | None:
    ttl = get_settings().TRANSLATE_CACHE_TTL_S
    hit = _cache.get(key)
    if hit is None or ttl <= 0:
        return None
    ts, out, path, vr = hit
    if time.monotonic() - ts > ttl:
        _cache.pop(key, None)
        return None
    return dict(out), path, vr


def _cache_put(key: str, out: dict[str, Any], path: str, vr: verify.VerifyResult | None, conf: float) -> None:
    if get_settings().TRANSLATE_CACHE_TTL_S <= 0 or path != "llm" or out.get("known") is False or conf < 0.5:
        return
    if len(_cache) > 2000:
        for k in list(_cache)[:500]:
            _cache.pop(k, None)
    _cache[key] = (time.monotonic(), dict(out), path, vr.to_record() if vr is not None else None)


def cache_clear() -> None:
    _cache.clear()


async def _new_row(db: AsyncSession, prep: Prep, owner: Owner) -> Translation:
    src_gid = next((prep.groups[c].id for c in prep.src if prep.groups[c].axis == "gen"), prep.groups[prep.src[0]].id)
    tgt_main = prep.kor_tgts or prep.tgt
    row = Translation(
        device_id=owner.device_id,
        user_id=owner.user_id,
        trial_token=owner.trial_token,
        src_groups=prep.src,
        tgt_groups=prep.tgt,
        src_group_id=src_gid,
        tgt_group_id=prep.groups[tgt_main[0]].id,
        input_mode=prep.mode,
        input_text=prep.raw_text if owner.save_original else None,  # 원문은 설정이 켜졌을 때만
        input_hash=None if owner.save_original else hashlib.sha256(prep.raw_text.encode()).hexdigest(),
        output={},
    )
    db.add(row)
    await db.flush()
    return row


async def _record_candidates(db: AsyncSession, prep: Prep, key_terms: list[str]) -> int:
    """⑧ 피드백: 스포터가 못 찾은 LLM key_terms → term_candidates (surface만, 빈도 +1). 원문·문장은 넣지 않는다."""
    n = 0
    resolved_text = [nospace(r.span.text) for r in prep.resolved]
    for k in key_terms:
        f = nospace(k).lower()
        if len(f) < 2 or f in prep.index.by_form or any(f in t or t in f for t in resolved_text):
            continue
        try:
            async with db.begin_nested():
                row = (await db.execute(select(TermCandidate).where(TermCandidate.surface == k))).scalar_one_or_none()
                if row is None:
                    db.add(TermCandidate(surface=k, freq=1, freq_by_source={"user_key_terms": 1}, status="new"))
                else:
                    fbs = dict(row.freq_by_source or {})
                    fbs["user_key_terms"] = int(fbs.get("user_key_terms", 0)) + 1
                    row.freq, row.freq_by_source = row.freq + 1, fbs
                n += 1
        except Exception as e:  # noqa: BLE001 — 동시 삽입 충돌 등은 피드백만 건너뛴다
            log.info(json.dumps({"event": "term_candidate", "ok": False, "reason": type(e).__name__}))
    return n


def _breakdown(prep: Prep, out: dict[str, Any], vr: verify.VerifyResult | None) -> Breakdown:
    if not out["phrase"]:
        return confidence_v2(0.0, 0.0, 0.0, True)
    gloss = vr.gloss if vr is not None else verify.is_gloss(out["phrase"], prep.verify_ctx())
    resolve = resolve_score([r.score for r in prep.resolved], len(prep.spans))
    vscore = vr.score if vr is not None else 1.0  # 템플릿 치환은 뜻·표현이 사전에서 왔으므로 검증 1.0
    bd = confidence_v2(resolve, vscore, corrected_cos(prep.style.max_similarity), gloss)
    s = get_settings()
    basis = out.get("_basis")
    if basis == "모름" or out.get("known") is False:
        bd.value = min(bd.value, s.UNKNOWN_CONF_MAX)
    elif basis == "사전" and prep.resolved and not any(r.sense.verified for r in prep.resolved):
        bd.value = min(bd.value, s.CANDIDATE_CONF_MAX)  # 미검증 후보 뜻만으로 옮김
    elif basis == "말뭉치":
        bd.value = min(bd.value, s.CORPUS_EST_CONF_MAX)
    elif basis == "지식DB":
        best = max(
            [e.knowledge.confidence for e in prep.evidence if e.knowledge is not None and e.knowledge.known] or [0.0]
        )
        bd.value = min(bd.value, s.RESEARCH_CONF_MAX if best >= 0.6 else s.RESEARCH_CONF_MAX - 0.15)
    elif basis == "지식" and not prep.resolved:
        bd.value = min(bd.value, 0.7)
    return bd


async def _finalize(
    db: AsyncSession,
    prep: Prep,
    row: Translation,
    out: dict[str, Any],
    *,
    path: str,
    regen: bool,
    llm_called: bool,
    usage: dict[str, int],
    first_token_ms: int | None,
    vr: verify.VerifyResult | None = None,
) -> TranslateResult:
    s = get_settings()
    template_phrases = out.pop("template_phrases", None)  # 템플릿 치환 결과인가
    basis = out.pop("_basis", None) or ("사전" if prep.resolved and out.get("phrase") else None)  # 템플릿·사전 경로
    judge_rec = out.pop("_judge", None)
    cached = out.pop("_cached", False)
    bd = _breakdown(prep, {**out, "_basis": basis}, vr)  # ⑦ 확신도 v2 (+ 근거 등급 상한)
    ignored = prep.ignored_ids(out)  # LLM이 '이 문장에선 그 뜻이 아니다'라고 한 표현은 근거 칩에서 뺀다
    sources = [SourceRef(term=h.term, group=h.group, status=h.status) for h in prep.hits if h.term_id not in ignored]
    if out.get("ignored_terms"):  # 기록에는 입력 조각이 아니라 렉시콘 표제어만 (원문 미저장)
        out["ignored_terms"] = sorted({sl.surface for sl in prep.slots if sl.resolved.sense.term_id in ignored})
    latency_ms = int((time.monotonic() - prep.t0) * 1000)
    with_text = row.input_text is not None
    row.output = {
        **out,
        "path": path,
        "sources": [x.model_dump() for x in sources],
        "src": prep.src,
        "v2": {
            "spans": [r.to_record(with_text=with_text) for r in prep.resolved],
            "plan": [sl.to_record() for sl in prep.slots],
            "verify": vr.to_record() if vr is not None else None,
            "confidence": bd.to_record(),
            "timings": prep.timings,
            "template": template_phrases is not None,
            "basis": basis,
            "unknown": out.get("known") is False,
            "evidence": [e.to_record(with_text=with_text) for e in prep.evidence],
            "judge": judge_rec,
            "cached": cached,
        },
    }
    row.output.pop("resolution", None)  # 표현별 해석은 입력 조각을 품을 수 있어 기록하지 않는다 (원문 미저장)
    if template_phrases is not None and not with_text:
        # 템플릿 치환 문장은 원문 조각을 품는다 → 원문 미저장이면 기록에는 치환한 상대 표현만 (사용자 응답은 전체 문장)
        row.output["phrase"] = ", ".join(template_phrases)
    if not with_text and (_contains_original(out["phrase"], prep.text) or out.get("known") is False):
        row.output["phrase"] = (
            ""  # 번역되지 않고 원문이 그대로 나온 경우(모르는 말 포함): 기록에는 원문을 남기지 않는다
        )
    row.confidence, row.gloss_regenerated, row.latency_ms = bd.value, regen, latency_ms
    row.matched_term_ids = sorted({h.term_id for h in prep.hits})
    row.tokens_in, row.tokens_out = usage.get("in", 0), usage.get("out", 0)
    row.first_token_ms = first_token_ms
    n_cands = await _record_candidates(db, prep, out.get("key_terms") or []) if llm_called else 0
    if prep.evidence and not cached:  # ⑧ 피드백: 미등록 표현 → 후보(+사용례), 사용례 충분하면 즉시 학습 작업
        known_words = {  # LLM이 '지식'으로 확실히 안 일반어·고유명사는 후보로 넣지 않는다
            nospace(r["expr"]).lower()
            for r in out.get("resolution") or []
            if r.get("basis") == "지식" and r.get("meaning")
        }
        n_cands += await evidence_service.feedback(db, prep.evidence, skip=known_words)
        if s.LEARN_ENABLED and llm_called:
            learn = [
                e.token
                for e in prep.evidence
                if e.count >= s.LEARN_MIN_COUNT
                and nospace(e.token).lower() not in known_words
                and not (e.cand and e.cand.get("status") == "promoted")
            ]
            from_knowledge = [  # 조사 결과가 충분히 확실하면 사용례가 없어도 사전(ai_candidate)으로
                e.token
                for e in prep.evidence
                if e.knowledge is not None
                and e.knowledge.known
                and e.knowledge.confidence >= s.LEARN_KNOWLEDGE_MIN_CONF
                and not (e.cand and e.cand.get("status") == "promoted")
            ]
            if learn or from_knowledge:
                try:
                    async with db.begin_nested():
                        await learn_service.schedule(db, [t for t in learn if t not in from_knowledge], row.user_id)
                        await learn_service.schedule(db, from_knowledge, row.user_id, from_knowledge=True)
                except Exception as e:  # noqa: BLE001
                    log.info(json.dumps({"event": "learn", "ok": False, "reason": type(e).__name__}))
    await budget.record(db, row.tokens_in, row.tokens_out)
    await db.commit()
    if not cached:
        _cache_put(prep.cache_key, out, path, vr, bd.value)
    # 로그: 원문·사용자 식별자 금지
    log.info(
        json.dumps(
            {
                "event": "translate",
                "id": row.id,
                "path": path,
                "stage": s.PIPELINE_STAGE,
                "spans": len(prep.spans),
                "resolved": len(prep.resolved),
                "exact": prep.exact is not None,
                "llm_called": llm_called,
                "gloss_regenerated": regen,
                "verify": vr.to_record() if vr is not None else None,
                "confidence": bd.to_record(),
                "new_candidates": n_cands,
                "basis": basis,
                "cached": cached,
                "latency_ms": latency_ms,
                "first_token_ms": first_token_ms,
                "tokens": [row.tokens_in, row.tokens_out],
                **prep.timings,
            }
        )
    )
    return TranslateResult(
        id=f"tr_{row.id}",
        phrase=out["phrase"],
        meaning=out["meaning"],
        mood=out["mood"],
        register=out["register"],
        foreign=out["foreign"],
        context_hint=out["context_hint"],
        confidence=bd.value,
        sources=sources,
        gloss_regenerated=regen,
        answered_by=path,  # type: ignore[arg-type]
    )


async def translate(
    db: AsyncSession,
    text: str,
    src: list[str],
    tgt: list[str],
    mode: str,
    owner: Owner,
    *,
    llm: LLM,
    embedder: Embedder,
    chips: dict[str, str | None] | None = None,
) -> Outcome:
    prep = await prepare(db, text, src, tgt, mode, llm=llm, embedder=embedder, chips=chips)
    row = await _new_row(db, prep, owner)
    await db.commit()  # 행을 먼저 확정 (체험 횟수 잠금 해제, LLM 기다리는 동안 트랜잭션을 잡지 않음)
    usage: dict[str, int] = {}
    error: ApiError | None = None
    regen, llm_called = False, False
    vr: verify.VerifyResult | None = None
    hit = None if prep.dict_only else _cache_get(prep.cache_key)
    if prep.dict_only:
        out, path, error = _dict_outcome(prep)
    elif hit is not None:
        out, path, _ = hit
        out["_cached"] = True
    else:
        try:
            llm_called = True
            outs = await _generate_candidates(prep, llm, usage)
            out, path, regen, vr = await _rerank(db, prep, outs, llm, embedder, usage)
        except LLMError as e:
            (out, error), path = _fallback(prep, e), "fallback"
    result = await _finalize(
        db, prep, row, out, path=path, regen=regen, llm_called=llm_called, usage=usage, first_token_ms=None, vr=vr
    )
    return Outcome(result=result, error=error, llm_called=llm_called)


async def translate_stream(
    db: AsyncSession,
    text: str,
    src: list[str],
    tgt: list[str],
    mode: str,
    owner: Owner,
    *,
    llm: LLM,
    embedder: Embedder,
    chips: dict[str, str | None] | None = None,
) -> AsyncIterator[tuple[str, dict[str, Any]]]:
    """SSE 이벤트 (event, data): meta → token… → fields → done / error (개발명세서 5장, ADR-005).

    첫 후보를 스트리밍하고, 검증에서 떨어지면 재생성·템플릿 결과를 done.phrase로 교체한다 (v1의 재생성 동작과 같다).
    """
    s = get_settings()
    prep = await prepare(db, text, src, tgt, mode, llm=llm, embedder=embedder, chips=chips)
    row = await _new_row(db, prep, owner)
    await db.commit()
    yield (
        "meta",
        {"id": f"tr_{row.id}", "sources": [{"term": h.term, "group": h.group, "status": h.status} for h in prep.hits]},
    )

    usage: dict[str, int] = {}
    error: ApiError | None = None
    regen, llm_called, first_ms = False, False, None
    vr: verify.VerifyResult | None = None
    hit = None if prep.dict_only else _cache_get(prep.cache_key)
    if prep.dict_only:
        out, path, error = _dict_outcome(prep)
        first_ms = int((time.monotonic() - prep.t0) * 1000)
        if out["phrase"]:
            yield "token", {"text": out["phrase"]}
    elif hit is not None:
        out, path, _ = hit
        out["_cached"] = True
        first_ms = int((time.monotonic() - prep.t0) * 1000)
        yield "token", {"text": out["phrase"]}
    else:
        llm_called = True
        pe = PhraseExtractor()
        buf: list[str] = []
        try:
            async for chunk in llm.stream_json(
                prep.prompt,
                name="translate",
                timeout=s.LLM_TIMEOUT_S,
                temperature=s.LLM_TEMPERATURE_TRANSLATE,
                max_tokens=s.LLM_MAX_TOKENS_TRANSLATE,
            ):
                buf.append(chunk)
                piece = pe.feed(chunk)
                if piece:
                    if first_ms is None:
                        first_ms = int((time.monotonic() - prep.t0) * 1000)
                    yield "token", {"text": piece}
            full = "".join(buf)
            usage = {"in": len(prep.prompt) // 2, "out": len(full) // 2}  # 스트림은 사용량을 안 줄 때가 많아 추정
            try:
                raw = parse_json(full)
            except ValueError as e:
                raise LLMError("JSON 파싱 실패") from e
            if isinstance(raw, dict) and not raw.get("phrase") and pe.phrase.strip():
                raw["phrase"] = pe.phrase.strip()
            out0 = _parse_out(raw, prep)
            if out0 is None:
                raise LLMError("phrase 비어 있음")
            out, path, regen, vr = await _rerank(db, prep, [out0], llm, embedder, usage)
        except LLMError as e:
            (out, error), path = _fallback(prep, e), "fallback"
            if not pe.phrase and out["phrase"]:
                yield "token", {"text": out["phrase"]}
    yield (
        "fields",
        {
            "meaning": out["meaning"],
            "mood": out["mood"],
            "register": out["register"],
            "foreign": out["foreign"],
            "context_hint": out["context_hint"],
        },
    )
    result = await _finalize(
        db, prep, row, out, path=path, regen=regen, llm_called=llm_called, usage=usage, first_token_ms=first_ms, vr=vr
    )
    done: dict[str, Any] = {
        "confidence": result.confidence,
        "gloss_regenerated": result.gloss_regenerated,
        "answered_by": result.answered_by,
        "phrase": result.phrase,  # 재생성·폴백이면 화면의 문장을 이것으로 교체
    }
    if error:
        done["error"] = error.model_dump()
    yield "done", done


def parse_id(tid: str) -> int:
    t = tid.removeprefix("tr_")
    if not t.isdigit():
        raise ValueError("잘못된 번역 id")
    return int(t)
