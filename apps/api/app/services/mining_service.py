"""렉시콘 채굴 (ADR-008 3.2): 말뭉치 문장에 표현 태깅 → 후보 채굴 → LLM 초안 → 승격.

네 단계가 각각 CLI(data/scripts/tag_corpus.py · mine_terms.py · draft_senses.py · promote_terms.py)로 돌고,
여기에는 테스트 가능한 로직만 둔다. 순수 함수(사용 비중 계산·점수·초안 정리)와 DB 함수(배치 태깅·통계·승격)를 나눴다.

지키는 것
- 시드·사람 검증 뜻은 덮어쓰지 않는다 (ADR-006). 같은 집단 sense가 있으면 증거·사용 비중·변이형만 붙인다.
- 참고 사전(나무위키·위키낱말·우리말샘) 뜻이 있고 초안 confidence가 충분하면 verified(gloss_source=사전),
  아니면 ai_candidate.
- 말뭉치 문장은 공개 글이지만 이메일·전화번호 패턴이 든 문장은 증거로 쓰지 않는다. 사용자 번역 입력은 여기 오지 않는다.
- LLM은 app/ai/llm.py 로만. 임베딩은 app/ai/embed.py 로만.
"""

from __future__ import annotations

import asyncio
import heapq
import json
import logging
import math
import os
import re
import threading
import time
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy import text as sql
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.embed import get_embedder
from app.ai.gloss_detector import GLOSS_PATTERNS
from app.ai.llm import LLM, LLMError
from app.ai.prompts import render
from app.ai.spotter import LexEntry, LexiconIndex, nospace
from app.models import (
    CorpusSource,
    Equivalent,
    Example,
    Group,
    Sense,
    SenseEvidence,
    SlangTerm,
    TermCandidate,
)
from app.services import lexicon_service
from app.settings import get_settings

log = logging.getLogger("alss.mining")

# ---------------------------------------------------------------------------
# 상수·금칙어
# ---------------------------------------------------------------------------
# 비하·차별·성적 멸칭 — 후보 단계에서 '거절'한다 (완화하지 않는다). gen_candidates.BLOCKLIST를 확장.
BLOCKLIST: frozenset[str] = frozenset(
    {
        "틀딱",
        "틀딱충",
        "급식충",
        "한남",
        "한남충",
        "김치녀",
        "맘충",
        "꼰대충",
        "보슬아치",
        "짱깨",
        "짱께",
        "쪽바리",
        "쪽발이",
        "똥남아",
        "흑형",
        "깜둥이",
        "병신",
        "애자",
        "느금마",
        "니애미",
        "창녀",
        "창놈",
        "걸레",
        "보전깨",
        "자박꼼",
        "메갈",
        "메갈리아",
        "일베충",
        "똥꼬충",
        "게이새끼",
        "레즈년",
        "장애년",
        "홍어",
        "전라디언",
        "개독",
        "좆선족",
        "조선족새끼",
        "외노자",
        "흉자",
        "삼일한",
        "재기해",
        "운지",
        "노무",
        # 2026-10 DC 말뭉치 채굴에서 상위에 올라온 멸칭·혐오 표현
        "조센징", "조센", "센징", "짱개", "퀴벌레", "좌빨", "우좀", "문재앙", "찢재명", "찢틀러", "롤대남", "개딸",
        "보빨", "애미뒤진", "애미애비", "틀튜브", "똥꼬", "번퀴", "착짱죽짱", "개슬람", "노괴", "문신충",
        # 2026-10-18 사용자 지시로 제거: 정치 지지자 비하 별명 · 성적 속어
        "문파", "우유통",
    }
)  # fmt: skip
# 욕설·비속어 어간: 번역 사전에 올리지 않는다 (상대 집단 말로 옮길 대상이 아니다)
_PROFANITY = re.compile(r"좆|씹|애미|애비|뒤진|뒤졌|병신|븅신|새끼|시발|씨발|씨빨|썅|지랄|닥쳐|꺼져|니미|느금|엿먹")
GLOSS_SOURCES: dict[str, str] = {  # term_candidates.glosses[].source → slang_terms.source / senses.gloss_source
    "namuwiki": "namuwiki",
    "namuwiki_2021": "namuwiki",
    "wiktionary": "wiktionary",
    "wiktionary_ko": "wiktionary",
    "wiktionary_en": "wiktionary",
    "urimalsaem": "urimalsaem",
}
REGISTERS = ("감탄", "칭찬", "농담", "거절", "불만", "중립", "비하", "친근", "자조")
POS_TAGS = ("명사", "동사", "형용사", "부사", "감탄사", "구")
AXES = ("gen", "org", "lang")

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE = re.compile(r"(?<!\d)(?:\+?82[-\s]?)?0\d{1,2}[-\s.]?\d{3,4}[-\s.]?\d{4}(?!\d)")
_HANGUL = re.compile(r"[가-힣]")
_LATIN = re.compile(r"[A-Za-z]")
_JAMO = re.compile(r"[ㄱ-ㅎㅏ-ㅣ]")
_BAD_CHARS = re.compile(r"[ㅋㅎㅠㅜ]|[^\w가-힣ㄱ-ㅎㅏ-ㅣ' ]")
_SLANG_SUFFIX = re.compile(r"(각|충|템|러|딱|찐|띠|잼|띵|겜|방|짤|콘|존|핑|룩|썰|컷|꿀|갑)$")
_SLANG_PREFIX = re.compile(r"^(갓|개|핵|존|킹|억|찐|극|레전드)")
_NAME_SUFFIX = re.compile(r"(시|군|구|동|읍|면|리|역|대학교|고등학교|중학교|초등학교|회사|그룹|주식회사)$")

# kiwi 형태소 id 0~3 은 미등록(OOV) 자리표시 형태소 (UN·NNG·NNP)
_KIWI_UNK_IDS = frozenset({0, 1, 2, 3})
# 어절 앞머리 '어간'을 끊는 태그: 조사·어미·접미사·서술격·보조용언·기호
_STEM_STOP_PREFIX = ("J", "E", "S", "W", "Z", "UN")
_STEM_STOP_TAGS = frozenset({"XSN", "XSV", "XSA", "VCP", "VCN", "VX"})
# 어간의 마지막 토큰이 용언(VV·VA 등)이면 어미가 잘린 조각('꼬우'·'소리하'·'사기치')이라 버린다 — OOV 한 덩어리는 예외
_VERBISH_PREFIX = ("VV", "VA", "VX", "VC", "XSV", "XSA", "MM", "MAJ")


LOAD_RATIO_MAX = 0.8  # 서버 자원은 80%까지만: loadavg(1분)가 CPU 수 × 이 비율을 넘으면 배치 사이에 쉰다


def over_load(ratio: float = LOAD_RATIO_MAX, load: float | None = None, cpus: int | None = None) -> bool:
    """1분 loadavg 가 CPU 수×ratio 를 넘는가 (태거·임베더가 다른 작업을 밀어내지 않게). 측정 불가면 False."""
    try:
        load = os.getloadavg()[0] if load is None else load
        cpus = (os.cpu_count() or 1) if cpus is None else cpus
    except OSError:
        return False
    return load > cpus * ratio


def contains_pii(text: str) -> bool:
    """이메일·전화번호 패턴 — 증거 문장으로 쓰지 않는다."""
    return bool(_EMAIL.search(text) or _PHONE.search(text))


def junk_reason(surface: str) -> str | None:
    """후보 표면형으로 쓸 수 없는 이유. None이면 통과."""
    s = surface.strip()
    if not (2 <= len(nospace(s)) <= 12):
        return "length"
    if _BAD_CHARS.search(s):
        return "chars"  # ㅋ/ㅠ, 문장부호, 이모지
    if s.isdigit() or nospace(s).isdigit():
        return "digits"
    if _JAMO.fullmatch(nospace(s)) and len(nospace(s)) > 4:
        return "jamo"
    if not _HANGUL.search(s) and not _JAMO.search(s) and len(nospace(s)) < 3:
        return "short_latin"  # 초성체(ㅇㅈ)는 허용, 영문 2자 이하는 버림
    if any(b in nospace(s) for b in BLOCKLIST):
        return "blocklist"
    if _PROFANITY.search(nospace(s)):
        return "profanity"
    if _NAME_SUFFIX.search(s) and len(s) >= 3 and not _SLANG_PREFIX.match(s):
        return "name_like"
    return None


# ---------------------------------------------------------------------------
# 사용 비중 (usage) — Σ_source(sent_count × prior[group]) 를 축(gen/org/lang)별로 정규화
# ---------------------------------------------------------------------------
def normalise_axes(raw: dict[str, float], axes: dict[str, str]) -> dict[str, float]:
    """축별 합이 1이 되게. axes = {group_code: 'gen'|'org'|'lang'}. 모르는 코드·0 이하는 버린다."""
    sums: dict[str, float] = defaultdict(float)
    for code, w in raw.items():
        if code in axes and w > 0:
            sums[axes[code]] += w
    return {
        code: round(w / sums[axes[code]], 4)
        for code, w in raw.items()
        if code in axes and w > 0 and sums[axes[code]] > 0
    }


def usage_from_counts(
    counts: dict[str, int], priors: dict[str, dict[str, float]], axes: dict[str, str]
) -> dict[str, float]:
    """counts = {source_code: sent_count}, priors = {source_code: {group: prior}}."""
    raw: dict[str, float] = defaultdict(float)
    for src, n in counts.items():
        for g, p in (priors.get(src) or {}).items():
            raw[g] += n * float(p)
    return normalise_axes(dict(raw), axes)


OTHER_HOME_SCALE = 0.3  # 같은 term 의 다른 sense 가 주 집단인 곳은 이만큼으로 깎는다 (sense 선택 동점 방지)


def sense_usage(
    term_usage: dict[str, float],
    own: str,
    axes: dict[str, str],
    floor: float | None = None,
    other_homes: Iterable[str] = (),
) -> dict:
    """sense의 사용 비중.

    (a) 자기 주 집단 = max(term usage[own], floor)  (b) 같은 term 의 다른 sense 주 집단 = term usage × 0.3
    (c) 나머지 집단 = term usage 그대로. 같은 축에 다른 데이터가 전혀 없으면 자기 집단 1.0.
    축 합은 1 이 아닐 수 있다 — 선택 단계는 비중을 상대값으로 쓴다.
    """
    if floor is None:
        floor = get_settings().MINE_SENSE_USAGE_FLOOR
    out = {k: float(v) for k, v in term_usage.items() if k in axes}
    axis = axes.get(own)
    if axis is None:
        return out
    for g in other_homes:
        if g != own and g in out:
            out[g] = out[g] * OTHER_HOME_SCALE
    others = {k: v for k, v in out.items() if axes[k] == axis and k != own}
    if not others:
        out[own] = 1.0
    else:
        out[own] = max(out.get(own, 0.0), floor)
    return {k: round(v, 4) for k, v in out.items() if v > 0}


EVIDENCE_USAGE_MIN = 20  # 증거 문장이 이만큼이면 sense 별 usage 를 증거 출처 분포로 따로 계산


def dominant_group(usage: dict[str, float], axes: dict[str, str], lang: str = "ko") -> str:
    """승격 때 group_hint가 없을 때: gen 축 argmax → (없으면) org 축 argmax → 언어 기본값.

    org 사전확률(클리앙 org_dev 0.5)은 5개로 쪼개진 gen 값보다 늘 크므로 축을 섞어 비교하면 org_dev 로 몰린다.
    """
    for axis in ("gen", "org"):
        best = max(((k, v) for k, v in usage.items() if axes.get(k) == axis), key=lambda kv: kv[1], default=None)
        if best:
            return best[0]
    return "lang_en_genz" if lang == "en" else "gen20"


# ---------------------------------------------------------------------------
# 후보 점수
# ---------------------------------------------------------------------------
def candidate_score(surface: str, freq: int, n_sources: int, has_gloss: bool) -> float:
    """log 빈도 × 출처 다양성 × 은어 가능성 휴리스틱. 0 이면 버림."""
    s = nospace(surface)
    if freq <= 0 or junk_reason(surface):
        return 0.0
    base = math.log1p(freq)
    diversity = 1.0 + 0.25 * max(0, min(n_sources, 5) - 1)
    slang = 1.0
    if _HANGUL.search(s) and _LATIN.search(s):  # '갓생'류는 아니지만 'N잡'·'A급' 같은 한글+영문 혼합
        slang += 0.3
    if _SLANG_SUFFIX.search(s):
        slang += 0.3
    if _SLANG_PREFIX.match(s) and len(s) >= 3:
        slang += 0.3
    if len(s) <= 4 and freq >= 50:
        slang += 0.2  # 짧은 줄임말이 고빈도
    if _JAMO.search(s):
        slang += 0.2  # 초성체 (ㅇㅈ·ㄹㅇ)
    if has_gloss:
        slang += 0.5  # 참고 사전에 문서가 있다
    if len(s) >= 9:
        slang -= 0.4  # 긴 문자열은 고유명사·문장 조각일 때가 많다
    return round(base * diversity * max(slang, 0.2), 4)


# ---------------------------------------------------------------------------
# ① 태깅 (Spot) — 순수 부분
# ---------------------------------------------------------------------------
@dataclass
class SentRow:
    id: int
    doc_id: int
    source_id: int
    text: str
    quality: float
    posted_at: datetime | None


def spot_rows(index: LexiconIndex, rows: Sequence[SentRow], *, fuzzy: bool = False) -> list[list[int]]:
    """문장마다 term_id 목록 (중복 제거·정렬). CPU 작업 — 호출부가 to_thread로 돈다."""
    out: list[list[int]] = []
    for r in rows:
        try:
            spans = index.spot(r.text, fuzzy=fuzzy)
        except Exception:  # kiwi가 아주 이상한 입력에서 실패해도 배치는 계속
            spans = []
        out.append(sorted({s.term_id for s in spans}))
    return out


@dataclass
class StatDelta:
    sent: int = 0
    docs: set[int] = field(default_factory=set)
    first: datetime | None = None
    last: datetime | None = None


def aggregate_stats(rows: Sequence[SentRow], tags: Sequence[list[int]]) -> dict[tuple[int, int], StatDelta]:
    """(term_id, source_id) → 이 배치의 문장 수·문서 집합·첫/마지막 시각."""
    agg: dict[tuple[int, int], StatDelta] = defaultdict(StatDelta)
    for r, tids in zip(rows, tags, strict=True):
        for tid in tids:
            d = agg[(tid, r.source_id)]
            d.sent += 1
            d.docs.add(r.doc_id)
            if r.posted_at is not None:
                d.first = r.posted_at if d.first is None or r.posted_at < d.first else d.first
                d.last = r.posted_at if d.last is None or r.posted_at > d.last else d.last
    return agg


def _vec(v: Sequence[float]) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in v) + "]"


# ---------------------------------------------------------------------------
# ① 태깅 — DB 부분
# ---------------------------------------------------------------------------
async def corpus_bytes(db: AsyncSession) -> int:
    return int((await db.execute(sql("SELECT pg_total_relation_size('corpus_sents')"))).scalar() or 0)


async def embedding_allowed(db: AsyncSession) -> tuple[bool, float]:
    """(임베딩 계속해도 되나, 현재 GB). corpus_sents(인덱스 포함)가 CORPUS_MAX_GB×STOP_RATIO 이상이면 중단."""
    s = get_settings()
    gb = await corpus_bytes(db) / 1024**3
    return gb < s.CORPUS_MAX_GB * s.MINE_CORPUS_STOP_RATIO, round(gb, 3)


async def load_axes(db: AsyncSession) -> dict[str, str]:
    return {code: axis for code, axis in (await db.execute(select(Group.code, Group.axis))).all()}


async def load_priors(db: AsyncSession) -> dict[int, tuple[str, dict[str, float]]]:
    """source_id → (code, group_priors)."""
    rows = (await db.execute(select(CorpusSource.id, CorpusSource.code, CorpusSource.group_priors))).all()
    return {sid: (code, {k: float(v) for k, v in (pri or {}).items()}) for sid, code, pri in rows}


async def lexicon_signature(db: AsyncSession) -> tuple[int, int]:
    """(개수, max id) — 바뀌면 인덱스를 다시 만든다."""
    n, m = (
        await db.execute(sql("SELECT count(*), coalesce(max(id), 0) FROM slang_terms WHERE status <> 'deprecated'"))
    ).one()
    return int(n), int(m)


async def build_index(db: AsyncSession) -> LexiconIndex:
    entries = await lexicon_service.load_entries(db)
    return await asyncio.to_thread(LexiconIndex, entries)


async def fetch_untagged(db: AsyncSession, *, source_id: int | None, limit: int, lock: bool = True) -> list[SentRow]:
    """다음 배치. lock=True 면 FOR UPDATE SKIP LOCKED — 커밋까지 잠겨 여러 프로세스가 같이 돌 수 있다."""
    q = (
        "SELECT id, doc_id, source_id, text, quality, posted_at FROM corpus_sents WHERE tagged_at IS NULL"
        + (" AND source_id = :sid" if source_id is not None else "")
        + " ORDER BY id LIMIT :lim"
        + (" FOR UPDATE SKIP LOCKED" if lock else "")
    )
    params: dict[str, Any] = {"lim": limit}
    if source_id is not None:
        params["sid"] = source_id
    rows = (await db.execute(sql(q), params)).all()
    return [SentRow(*r) for r in rows]


@dataclass
class TagResult:
    n_rows: int = 0
    n_with_terms: int = 0
    n_embedded: int = 0
    touched_terms: set[int] = field(default_factory=set)
    embed_blocked: bool = False
    gb: float = 0.0
    ms_spot: int = 0
    ms_embed: int = 0
    ms_db: int = 0


async def tag_rows(
    db: AsyncSession, index: LexiconIndex, rows: Sequence[SentRow], *, embed: bool = True, fuzzy: bool = False
) -> TagResult:
    """한 배치: 탐지 → term_ids·tagged_at 저장 → term_stats 누적 → 표현이 든 문장만 임베딩. 커밋까지."""
    s = get_settings()
    res = TagResult(n_rows=len(rows))
    if not rows:
        return res
    t0 = time.monotonic()
    tags = await asyncio.to_thread(spot_rows, index, rows, fuzzy=fuzzy)
    res.ms_spot = int((time.monotonic() - t0) * 1000)

    hit = [(r, t) for r, t in zip(rows, tags, strict=True) if t]
    res.n_with_terms = len(hit)
    res.touched_terms = {tid for _, t in hit for tid in t}

    vecs: list[list[float] | None] = [None] * len(hit)
    if embed and hit:
        ok, res.gb = await embedding_allowed(db)
        emb = get_embedder()
        if ok and emb.enabled:
            t1 = time.monotonic()
            for i in range(0, len(hit), s.MINE_EMBED_BATCH):
                chunk = hit[i : i + s.MINE_EMBED_BATCH]
                got = await emb.embed([r.text for r, _ in chunk], kind="passage")
                for j, v in enumerate(got):
                    vecs[i + j] = v
            res.n_embedded = sum(1 for v in vecs if v is not None)
            res.ms_embed = int((time.monotonic() - t1) * 1000)
        else:
            res.embed_blocked = not ok

    t2 = time.monotonic()
    if hit:
        await db.execute(
            sql(
                "UPDATE corpus_sents SET term_ids = CAST(:t AS int[]), tagged_at = now(), "
                "embedding = coalesce(CAST(:e AS vector), embedding) WHERE id = :i"
            ),
            [{"i": r.id, "t": t, "e": _vec(v) if v is not None else None} for (r, t), v in zip(hit, vecs, strict=True)],
        )
    miss_ids = [r.id for r, t in zip(rows, tags, strict=True) if not t]
    if miss_ids:
        await db.execute(
            sql("UPDATE corpus_sents SET tagged_at = now() WHERE id = ANY(CAST(:ids AS bigint[]))"), {"ids": miss_ids}
        )
    agg = aggregate_stats(rows, tags)
    if agg:
        await db.execute(
            sql(
                """
                INSERT INTO term_stats (term_id, source_id, sent_count, doc_count, first_seen, last_seen)
                SELECT :tid, :sid, :n, :d, :f, :l WHERE EXISTS (SELECT 1 FROM slang_terms WHERE id = :tid)
                ON CONFLICT (term_id, source_id) DO UPDATE SET
                  sent_count = term_stats.sent_count + excluded.sent_count,
                  doc_count = term_stats.doc_count + excluded.doc_count,
                  first_seen = least(term_stats.first_seen, excluded.first_seen),
                  last_seen = greatest(term_stats.last_seen, excluded.last_seen)
                """
            ),
            [
                {"tid": tid, "sid": sid, "n": d.sent, "d": len(d.docs), "f": d.first, "l": d.last}
                for (tid, sid), d in agg.items()
            ],
        )
    await db.commit()
    res.ms_db = int((time.monotonic() - t2) * 1000)
    return res


async def fetch_unembedded(
    db: AsyncSession, *, limit: int, lock: bool = True, verified_first: bool = True
) -> list[SentRow]:
    """표현이 들었는데 임베딩이 없는 문장 (부분 인덱스 ix_corpus_sents_need_embed). --no-embed 태깅 뒤 채우기용.

    verified_first: seed·verified 표현이 든 문장을 먼저 (용량 상한에 닿기 전에 확실한 표현의 증거를 확보), 그 뒤
    ai_candidate 만 든 문장. 두 단계 질의 — 첫 단계가 비면 두 번째.
    """
    base = (
        "SELECT id, doc_id, source_id, text, quality, posted_at FROM corpus_sents "
        "WHERE embedding IS NULL AND cardinality(term_ids) > 0"
    )
    tail = " ORDER BY id LIMIT :lim" + (" FOR UPDATE SKIP LOCKED" if lock else "")
    if verified_first:
        vids = [
            int(i)
            for (i,) in (await db.execute(sql("SELECT id FROM slang_terms WHERE status IN ('seed', 'verified')"))).all()
        ]
        if vids:
            rows = (
                await db.execute(
                    sql(base + " AND term_ids && CAST(:vids AS int[])" + tail), {"lim": limit, "vids": vids}
                )
            ).all()
            if rows:
                return [SentRow(*r) for r in rows]
    rows = (await db.execute(sql(base + tail), {"lim": limit})).all()
    return [SentRow(*r) for r in rows]


async def embed_rows(db: AsyncSession, rows: Sequence[SentRow]) -> TagResult:
    """이미 태깅된 문장의 임베딩만 채운다 (용량 상한 확인). 커밋까지."""
    s = get_settings()
    res = TagResult(n_rows=len(rows), n_with_terms=len(rows))
    if not rows:
        return res
    ok, res.gb = await embedding_allowed(db)
    emb = get_embedder()
    if not ok or not emb.enabled:
        res.embed_blocked = not ok
        await db.rollback()  # 잠금 해제
        return res
    t1 = time.monotonic()
    vecs: list[list[float]] = []
    for i in range(0, len(rows), s.MINE_EMBED_BATCH):
        vecs.extend(await emb.embed([r.text for r in rows[i : i + s.MINE_EMBED_BATCH]], kind="passage"))
    res.ms_embed = int((time.monotonic() - t1) * 1000)
    t2 = time.monotonic()
    await db.execute(
        sql("UPDATE corpus_sents SET embedding = CAST(:e AS vector) WHERE id = :i"),
        [{"i": r.id, "e": _vec(v)} for r, v in zip(rows, vecs, strict=True)],
    )
    ids = [r.id for r in rows]
    touched = (
        await db.execute(
            sql("SELECT DISTINCT t FROM corpus_sents, unnest(term_ids) t WHERE id = ANY(CAST(:ids AS bigint[]))"),
            {"ids": ids},
        )
    ).all()
    res.touched_terms = {int(t) for (t,) in touched}
    await db.commit()
    res.n_embedded = len(rows)
    res.ms_db = int((time.monotonic() - t2) * 1000)
    return res


async def recompute_term_stats(db: AsyncSession, term_ids: Iterable[int] | None = None) -> int:
    """배치 누적은 문서가 배치를 가로지르면 doc_count를 과대 집계한다 → 정확히 다시 센다 (gin 인덱스로 수 초)."""
    ids = list(term_ids) if term_ids is not None else None
    where = "WHERE t.tid = ANY(CAST(:ids AS int[]))" if ids is not None else ""
    if ids is not None and not ids:
        return 0
    r = await db.execute(
        sql(
            f"""
            WITH agg AS (
              SELECT t.tid AS term_id, c.source_id, count(*) AS sent_count, count(DISTINCT c.doc_id) AS doc_count,
                     min(c.posted_at) AS first_seen, max(c.posted_at) AS last_seen
              FROM corpus_sents c CROSS JOIN LATERAL unnest(c.term_ids) AS t(tid)
              JOIN slang_terms st ON st.id = t.tid
              {where}
              GROUP BY 1, 2
            ), del AS (
              DELETE FROM term_stats ts WHERE {"ts.term_id = ANY(CAST(:ids AS int[]))" if ids is not None else "true"}
                AND NOT EXISTS (SELECT 1 FROM agg WHERE agg.term_id = ts.term_id AND agg.source_id = ts.source_id)
            )
            INSERT INTO term_stats (term_id, source_id, sent_count, doc_count, first_seen, last_seen)
            SELECT term_id, source_id, sent_count, doc_count, first_seen, last_seen FROM agg
            ON CONFLICT (term_id, source_id) DO UPDATE SET
              sent_count = excluded.sent_count, doc_count = excluded.doc_count,
              first_seen = excluded.first_seen, last_seen = excluded.last_seen
            """
        ),
        {"ids": ids} if ids is not None else {},
    )
    await db.commit()
    return int(getattr(r, "rowcount", 0) or 0)


async def recompute_usage(db: AsyncSession, term_ids: Iterable[int] | None = None) -> int:
    """slang_terms.freq/usage 와 senses.usage(자기 집단 하한) 재계산. term_ids=None 이면 전부."""
    axes = await load_axes(db)
    priors = await load_priors(db)
    ids = list(term_ids) if term_ids is not None else None
    if ids is not None and not ids:
        return 0
    q = "SELECT term_id, source_id, sent_count FROM term_stats"
    if ids is not None:
        q += " WHERE term_id = ANY(CAST(:ids AS int[]))"
    counts: dict[int, dict[str, int]] = defaultdict(dict)
    for tid, sid, n in (await db.execute(sql(q), {"ids": ids} if ids is not None else {})).all():
        code = priors.get(sid, (str(sid), {}))[0]
        counts[tid][code] = int(n)
    pri_by_code = {code: p for _, (code, p) in priors.items()}
    tq = select(SlangTerm.id).where(SlangTerm.status != "deprecated")
    if ids is not None:
        tq = tq.where(SlangTerm.id.in_(ids))
    all_ids = [i for (i,) in (await db.execute(tq)).all()]
    sq = select(Sense.id, Sense.term_id, Group.code).join(Group, Group.id == Sense.group_id)
    if ids is not None:
        sq = sq.where(Sense.term_id.in_(ids))
    senses_by_term: dict[int, list[tuple[int, str]]] = defaultdict(list)
    for sid, tid, code in (await db.execute(sq)).all():
        senses_by_term[tid].append((sid, code))
    # 증거 문장이 충분한 sense 는 증거의 출처 분포로 자기 usage 를 따로 계산 (다의어를 집단으로 가르는 근거)
    eq = sql(
        "SELECT se.sense_id, cs.source_id, count(*) FROM sense_evidence se JOIN corpus_sents cs ON cs.id = se.sent_id "
        + ("JOIN senses s ON s.id = se.sense_id WHERE s.term_id = ANY(CAST(:ids AS int[])) " if ids is not None else "")
        + "GROUP BY 1, 2"
    )
    ev_counts: dict[int, dict[str, int]] = defaultdict(dict)
    for sid, src_id, n in (await db.execute(eq, {"ids": ids} if ids is not None else {})).all():
        code = priors.get(src_id, (str(src_id), {}))[0]
        ev_counts[sid][code] = int(n)
    term_params, sense_params = [], []
    for tid in all_ids:
        usage = usage_from_counts(counts.get(tid, {}), pri_by_code, axes)
        term_params.append({"id": tid, "u": json.dumps(usage), "f": sum(counts.get(tid, {}).values())})
        homes = [code for _, code in senses_by_term.get(tid, [])]
        for sid, code in senses_by_term.get(tid, []):
            evc = ev_counts.get(sid, {})
            base = usage_from_counts(evc, pri_by_code, axes) if sum(evc.values()) >= EVIDENCE_USAGE_MIN else usage
            su = sense_usage(base, code, axes, other_homes=[h for h in homes if h != code])
            sense_params.append({"id": sid, "u": json.dumps(su)})
    # id 오름차순으로 갱신 — 여러 프로세스(태깅·임베딩)가 같은 행을 건드려도 잠금 순서가 같아 교착이 나지 않는다
    term_params.sort(key=lambda d: int(str(d["id"])))
    sense_params.sort(key=lambda d: int(str(d["id"])))
    if term_params:
        await db.execute(sql("UPDATE slang_terms SET usage = CAST(:u AS jsonb), freq = :f WHERE id = :id"), term_params)
    if sense_params:
        await db.execute(sql("UPDATE senses SET usage = CAST(:u AS jsonb) WHERE id = :id"), sense_params)
    await db.commit()
    return len(term_params)


def assign_evidence(
    sents: Sequence[tuple[int, int, float, Sequence[float]]],
    senses: Sequence[tuple[int, str]],
    priors: dict[int, tuple[str, dict[str, float]]],
    per_sense: int,
) -> dict[int, list[tuple[int, float, Sequence[float]]]]:
    """문장(id, source_id, quality, embedding)을 sense(id, group_code)에 배정.

    그 문장 출처의 사전확률이 가장 높은 집단의 sense가 가져간다.

    사전확률이 전부 0이면 모든 sense에. sense마다 quality 상위 per_sense개, 가중치 = quality(최소 0.01).
    """
    out: dict[int, list[tuple[int, float, Sequence[float]]]] = {sid: [] for sid, _ in senses}
    for sent_id, source_id, q, emb in sents:
        pri = priors.get(source_id, ("", {}))[1]
        scores: list[tuple[float, int]] = [(float(pri.get(code, 0.0)), sid) for sid, code in senses]
        best = max((p for p, _ in scores), default=0.0)
        targets: list[int] = [sid for p, sid in scores if p == best] if best > 0 else [sid for sid, _ in senses]
        for sid in targets:
            if len(out[sid]) < per_sense:
                out[sid].append((sent_id, max(float(q), 0.01), emb))
    return out


def centroid_of(items: Sequence[tuple[int, float, Sequence[float]]]) -> list[float] | None:
    if not items:
        return None
    dim = len(items[0][2])
    acc = [0.0] * dim
    for _, w, e in items:
        for i, x in enumerate(e):
            acc[i] += w * float(x)
    n = math.sqrt(sum(x * x for x in acc))
    return [x / n for x in acc] if n > 0 else None


async def refresh_sense_evidence(db: AsyncSession, term_ids: Iterable[int], *, limit_scan: int = 400) -> int:
    """표현마다 임베딩된 문장을 quality 순으로 훑어 sense_evidence(≤N/sense)와 senses.centroid 를 다시 만든다."""
    s = get_settings()
    priors = await load_priors(db)
    n_senses = 0
    for tid in term_ids:
        senses = (
            await db.execute(
                select(Sense.id, Group.code).join(Group, Group.id == Sense.group_id).where(Sense.term_id == tid)
            )
        ).all()
        if not senses:
            continue
        rows = (
            await db.execute(
                sql(
                    "SELECT id, source_id, quality, embedding::text FROM corpus_sents "
                    "WHERE term_ids @> ARRAY[CAST(:tid AS int)] AND embedding IS NOT NULL "
                    "ORDER BY quality DESC, id LIMIT :lim"
                ),
                {"tid": tid, "lim": limit_scan},
            )
        ).all()
        sents = [(int(i), int(sid), float(q), json.loads(e)) for i, sid, q, e in rows]
        plan = assign_evidence(sents, [(sid, code) for sid, code in senses], priors, s.MINE_EVIDENCE_PER_SENSE)
        sense_ids = [sid for sid, _ in senses]
        await db.execute(
            sql("DELETE FROM sense_evidence WHERE sense_id = ANY(CAST(:ids AS int[]))"), {"ids": sense_ids}
        )
        ev_params = [{"s": sid, "t": sent_id, "w": w} for sid, items in plan.items() for sent_id, w, _ in items]
        if ev_params:
            await db.execute(
                sql(
                    "INSERT INTO sense_evidence (sense_id, sent_id, weight) VALUES (:s, :t, :w) ON CONFLICT DO NOTHING"
                ),
                ev_params,
            )
        for sid, items in plan.items():
            c = centroid_of(items)
            await db.execute(
                sql("UPDATE senses SET centroid = CAST(:c AS vector) WHERE id = :id"),
                {"id": sid, "c": _vec(c) if c else None},
            )
            n_senses += 1
    await db.commit()
    return n_senses


def is_deadlock(e: BaseException) -> bool:
    return "DeadlockDetected" in type(getattr(e, "orig", e)).__name__ or "deadlock detected" in str(e)


def is_transient(e: BaseException) -> bool:
    """재시도하면 풀리는 오류: 교착, 또는 통계를 세는 사이 다른 프로세스가 표현을 지워 생긴 FK 위반."""
    name = type(getattr(e, "orig", e)).__name__
    return is_deadlock(e) or "ForeignKeyViolation" in name or "foreign key" in str(e)


async def refresh_terms(db: AsyncSession, term_ids: Iterable[int], *, retries: int = 3) -> None:
    """통계 → 사용 비중 → 증거·중심 벡터, 터치된 표현만. 교착(다른 프로세스와 겹침)이면 롤백 후 재시도."""
    ids = sorted(set(term_ids))
    if not ids:
        return
    for attempt in range(retries + 1):
        try:
            await recompute_term_stats(db, ids)
            await recompute_usage(db, ids)
            await refresh_sense_evidence(db, ids)
            return
        except SQLAlchemyError as e:
            await db.rollback()
            if not is_transient(e) or attempt >= retries:
                raise
            log.warning(json.dumps({"event": "refresh.retry", "attempt": attempt, "terms": len(ids)}))
            await asyncio.sleep(0.5 + attempt)


async def retag_for_terms(db: AsyncSession, terms: Sequence[SlangTerm], *, embed: bool = True) -> int:
    """새 표현이 생겼을 때 이미 태깅된 문장 중 그 글자열이 든 것만(trgm ILIKE) 다시 탐지해 term_ids에 더한다."""
    entries = lexicon_service.entries_from_rows(list(terms))
    if not entries:
        return 0
    mini = await asyncio.to_thread(LexiconIndex, entries)
    n = 0
    for e in entries:
        forms = {e.surface, *e.variants}
        for form in forms:
            if len(nospace(form)) < 2:
                continue
            rows = (
                await db.execute(
                    sql(
                        "SELECT id, doc_id, source_id, text, quality, posted_at FROM corpus_sents "
                        "WHERE tagged_at IS NOT NULL AND text ILIKE :pat "
                        "AND NOT (term_ids @> ARRAY[CAST(:tid AS int)]) "
                        "ORDER BY quality DESC LIMIT 5000"
                    ),
                    {"pat": f"%{form}%", "tid": e.term_id},
                )
            ).all()
            srows = [SentRow(*r) for r in rows]
            if not srows:
                continue
            tags = await asyncio.to_thread(spot_rows, mini, srows)
            hit = sorted(((r, t) for r, t in zip(srows, tags, strict=True) if e.term_id in t), key=lambda x: x[0].id)
            if not hit:
                continue
            vecs: list[list[float] | None] = [None] * len(hit)
            if embed:
                ok, _ = await embedding_allowed(db)
                emb = get_embedder()
                if ok and emb.enabled:
                    got = await emb.embed([r.text for r, _ in hit], kind="passage")
                    vecs = list(got)
            params = [
                {"i": r.id, "tid": e.term_id, "e": _vec(v) if v is not None else None}
                for (r, _), v in zip(hit, vecs, strict=True)
            ]
            for attempt in range(4):  # 태거·retag-all 과 같은 행을 건드리면 교착 → 롤백 후 재시도 (id 순 갱신)
                try:
                    await db.execute(
                        sql(
                            "UPDATE corpus_sents SET term_ids = array_append(term_ids, CAST(:tid AS int)), "
                            "embedding = coalesce(embedding, CAST(:e AS vector)) "
                            "WHERE id = :i AND NOT (term_ids @> ARRAY[CAST(:tid AS int)])"
                        ),
                        params,
                    )
                    await db.commit()
                    break
                except SQLAlchemyError as ex:
                    await db.rollback()
                    if not is_deadlock(ex) or attempt == 3:
                        raise
                    await asyncio.sleep(1 + attempt)
            n += len(hit)
    await db.commit()
    return n


# ---------------------------------------------------------------------------
# ② 채굴 (mine_terms) — kiwi 기반 미등록 어간 + extract_words
# ---------------------------------------------------------------------------
_mining_kiwi: Any = None
_mining_lock = threading.Lock()


def get_mining_kiwi() -> Any:
    """채굴용 Kiwi (멀티 스레드). 탐지용(spotter.get_kiwi, 1스레드)과 분리해 서로 막지 않게."""
    global _mining_kiwi
    with _mining_lock:
        if _mining_kiwi is None:
            from kiwipiepy import Kiwi

            _mining_kiwi = Kiwi(num_workers=max(1, get_settings().MINE_KIWI_WORKERS))
    return _mining_kiwi


def _is_stop(tag: str) -> bool:
    return tag in _STEM_STOP_TAGS or tag.startswith(_STEM_STOP_PREFIX)


# 단독 형태소가 이 태그면 은어가 아니다(접속·부사·수사·대명사·관형사·의존명사·용언·감탄사·어근)
_STANDARD_TAGS = frozenset({"MAJ", "MAG", "NR", "NP", "MM", "NNB", "VV", "VA", "VX", "IC", "XR"})
_STANDARD_NNG_SCORE = (
    -11.0
)  # 단일 NNG: 이보다 점수가 높으면 흔한 표준어('사람' -6.6, '회사' -8.3; '빨갱이' -11.7 는 통과)
_STANDARD_COMPOUND_SCORE = (
    -10.0
)  # 명사 합성('공무원 시험'·'민주화'): 모든 조각이 이보다 높으면 표준 합성어('국뽕' -10.7 통과)


def standard_word_reason(surface: str, kiwi: Any) -> str | None:
    """kiwi 기본 사전 기준으로 '그냥 표준어'인 표면형이면 이유('standard:MAJ' 등), 아니면 None.

    참고 사전 제목·LLM 판정이 넓게 잡아 오는 '하지만'·'그래도'·'공무원 시험' 같은 것을 승격 전에 걸러낸다.
    용언·조사가 섞인 구('답이 없다')와 미등록 조각이 든 것은 표준어로 보지 않는다.
    """
    toks = kiwi.tokenize(surface)
    if not toks or any(t.id in _KIWI_UNK_IDS for t in toks):
        return None
    if len(toks) == 1:
        t = toks[0]
        if t.tag in _STANDARD_TAGS:
            return f"standard:{t.tag}"
        if t.tag == "NNG" and t.score > _STANDARD_NNG_SCORE:
            return "standard:NNG"
        return None
    if all(t.tag in ("NNG", "NNP", "XSN", "SL") for t in toks) and all(
        t.score > _STANDARD_COMPOUND_SCORE for t in toks if t.tag != "XSN"
    ):
        return "standard:compound"
    if len(toks) == 2 and toks[0].tag in ("VV", "VA") and toks[1].tag == "EF" and toks[0].score > _STANDARD_NNG_SCORE:
        return "standard:verb"  # '가지다'·'먹다' 같은 사전 용언의 기본형
    return None


_GLOSS_SLANG_MARK = re.compile(r"신조어|유행어|줄임말|은어|밈|인터넷|속어|비속어|slang|internet")
# 가타카나식 외래어 끝음절 — '싱크'·'컨펌'·'핫픽스' 같은 업무 외래어는 kiwi 가 NNP 로 봐도 통과
_LOANWORD_TAIL = re.compile(
    r"(크|펌|픽스|팅|밍|션|링|트|드|스|즈|프|플|클|버|퓨|톡|콜|탭|킹|킷|터|테|퍼|포|핑|딩|렉|젝트|로드|밋|팩|칩|택|딜)$"
)


def gloss_says_slang(glosses: Any) -> bool:
    """참고 사전 gloss 가 신조어·유행어·줄임말·은어·밈이라고 하면 사전 게이트보다 그 근거를 우선한다."""
    for g in glosses or []:
        if isinstance(g, dict) and _GLOSS_SLANG_MARK.search(str(g.get("gloss", "")) + " " + str(g.get("title", ""))):
            return True
    return False


# Claude CLI 초안(model=claude-cli)이 은어라고 판정하고 확신도가 이 값 이상이면, 사전·형태 기반 게이트의
# 아래 사유보다 그 판정을 따른다 — 'fr'(short_latin)·'left no crumbs'(standard:compound)·'스프린트'(proper_noun)가
# 걸러지던 문제 (ADR-009).
# 쓰레기 꼴(length·chars·digits·jamo)·차단어·욕설·사람 이름 꼴은 그대로 거른다.
CLAUDE_VOUCH_MIN_CONF = 0.7
_VOUCHABLE = ("short_latin", "standard", "proper_noun", "verb_fragment")


def term_lang(cand_lang: str | None, group: Group) -> str:
    """새 표현의 언어: 외국어 집단(lang_en_genz → 'en') sense면 그 언어. 한국어 말뭉치에서 주운 'fr'·'Stan'이
    lang='ko'로 들어가면 영어 목표 번역에서 잔존으로 잡힌다 (ADR-009)."""
    if group.axis == "lang" and group.code.startswith("lang_") and group.code != "lang_ko":
        return group.code.split("_")[1]
    return cand_lang or "ko"


def claude_vouched(draft: dict[str, Any], reason: str) -> bool:
    try:
        conf = float(draft.get("confidence") or 0)
    except (TypeError, ValueError):
        conf = 0.0
    return (
        str(draft.get("model") or "") == "claude-cli"
        and conf >= CLAUDE_VOUCH_MIN_CONF
        and reason.split(":")[0] in _VOUCHABLE
    )


def gate_reason(surface: str, kiwi: Any, *, lang: str = "ko", glosses: Any = None, freq: int = 0) -> str | None:
    """후보·초안·승격 공통 잡음 게이트. junk_reason 은 늘 적용, 사전 기반 게이트는 근거가 있으면 통과.

    - gloss 에 신조어·줄임말·은어 표시 → standard/compound/proper_noun 게이트 면제
    - proper_noun: 말뭉치 빈도 ≥ MINE_MIN_FREQ 이고 소문자 영어 표기 또는 외래어 꼴이면 면제 ('싱크'·'컨펌')
    """
    why = junk_reason(surface)
    if why or lang != "ko":
        return why
    if gloss_says_slang(glosses):
        return None
    std = standard_word_reason(surface, kiwi)
    if std:
        return std
    toks = kiwi.tokenize(surface)
    if " " not in surface.strip() and toks:
        if toks[-1].tag.startswith(_VERBISH_PREFIX) and toks[-1].id not in _KIWI_UNK_IDS and not glosses:
            return "verb_fragment"
        if len(toks) == 1 and toks[0].tag == "NNP" and toks[0].id not in _KIWI_UNK_IDS:
            s_ = nospace(surface)
            loanish = s_.islower() and s_.isascii() or bool(_LOANWORD_TAIL.search(s_))
            if not (freq >= get_settings().MINE_MIN_FREQ and loanish):
                return "proper_noun"
    return None


class StemJudge:
    """어간이 '표준어 사전(kiwi 기본 사전)에 없는가'를 판단. 어간 단독 분석을 캐시한다."""

    def __init__(self, kiwi: Any):
        self.kiwi = kiwi
        self.cache: dict[str, bool] = {}

    def unknown(self, stem: str) -> bool:
        v = self.cache.get(stem)
        if v is None:
            v = self.cache[stem] = self._judge(stem)
        return v

    def _judge(self, stem: str) -> bool:
        toks = self.kiwi.tokenize(stem)
        if not toks:
            return False
        if any(t.id in _KIWI_UNK_IDS for t in toks):
            return True  # 미등록 형태소 포함 ('갓생' 단독 → NNP OOV)
        if len(toks) == 1:
            if toks[0].tag == "NNP":
                return False  # 사전에 있는 고유명사(인명·지명·상품명: '한동훈'·'메이플') — 은어가 아니다
            return toks[0].score < -15.0  # 등록은 됐지만 모델이 거의 못 본 형태
        # 여러 조각으로 쪼개졌는데 전부 한 글자짜리이고 점수가 나쁘다 → '오운완'처럼 사전에 없는 합성 줄임말
        if all(len(t.form) == 1 for t in toks) and sum(t.score for t in toks) / len(toks) < -8.0:
            return True
        return False


@dataclass
class Mined:
    surface: str
    freq: int = 0
    by_source: Counter = field(default_factory=Counter)
    evidence: list[tuple[float, int, str]] = field(default_factory=list)  # (quality, sent_id, text) 최소 힙


def eojeol_stems(text: str, toks: Sequence[Any]) -> list[str]:
    """어절(공백 단위)마다 앞머리 어간(조사·어미·접미사 앞까지)을 잘라낸다.

    2~10자, 토큰 2개 이상 또는 OOV 포함(또는 NNP·외국어)일 때만.
    """
    out: list[str] = []
    if not toks:
        return out
    # 어절 경계: 공백 위치
    bounds: list[int] = []
    for i, ch in enumerate(text):
        if ch.isspace():
            bounds.append(i)
    bounds.append(len(text))
    b = 0
    i = 0
    n = len(toks)
    while i < n:
        t = toks[i]
        while b < len(bounds) and bounds[b] <= t.start:
            b += 1
        end_eojeol = bounds[b] if b < len(bounds) else len(text)
        j = i
        last_end = t.start
        has_unk = False
        while j < n and toks[j].start < end_eojeol and not _is_stop(toks[j].tag):
            has_unk = has_unk or (toks[j].id in _KIWI_UNK_IDS)
            last_end = max(last_end, toks[j].start + toks[j].len)
            j += 1
        if j > i and (j - i >= 2 or has_unk or toks[i].tag in ("NNP", "SL")):
            last = toks[j - 1]
            verb_tail = last.tag.startswith(_VERBISH_PREFIX) and last.id not in _KIWI_UNK_IDS
            stem = text[t.start : last_end].strip()
            if not verb_tail and 2 <= len(stem) <= 10 and " " not in stem:
                out.append(stem)
        # 어절의 나머지 토큰은 건너뜀
        k = max(j, i + 1)
        while k < n and toks[k].start < end_eojeol:
            k += 1
        i = k
    return out


def mine_sentences(
    sents: Sequence[tuple[int, str, str, float]],
    *,
    kiwi: Any,
    known: set[str],
    use_extract_words: bool = True,
    min_cnt: int | None = None,
) -> dict[str, Mined]:
    """sents = (sent_id, source_code, text, quality). 반환: 공백 제거 소문자 키 → Mined. CPU 작업.

    known = 이미 slang_terms 에 있는 표면형·변이형의 nospace 소문자 집합 (건너뜀).
    기존 term_candidates 는 호출부(upsert_candidates)가 병합.
    """
    s = get_settings()
    min_cnt = min_cnt or s.MINE_MIN_FREQ
    judge = StemJudge(kiwi)
    found: dict[str, Mined] = {}
    texts = [t for _, _, t, _ in sents]
    tok_lists = list(kiwi.tokenize(texts, normalize_coda=True)) if texts else []
    for (sent_id, src, text_, q), toks in zip(sents, tok_lists, strict=True):
        seen_here: set[str] = set()
        for stem in eojeol_stems(text_, toks):
            key = nospace(stem).lower()
            if key in seen_here or key in known or junk_reason(stem):
                continue
            if not judge.unknown(stem):
                continue
            seen_here.add(key)
            m = found.get(key)
            if m is None:
                m = found[key] = Mined(surface=stem)
            m.freq += 1
            m.by_source[src] += 1
            if not contains_pii(text_) and len(text_) <= 200:
                item = (float(q), sent_id, text_)
                if len(m.evidence) < 5:
                    heapq.heappush(m.evidence, item)
                elif item > m.evidence[0]:
                    heapq.heapreplace(m.evidence, item)
    if use_extract_words and len(texts) >= 50:
        try:
            words = kiwi.extract_words(texts, min_cnt=min_cnt, max_word_len=10, min_score=0.25)
        except Exception as e:  # kiwi 내부 오류는 채굴 전체를 막지 않는다
            log.warning(json.dumps({"event": "mine.extract_words_failed", "error": type(e).__name__}))
            words = []
        src_counts = Counter(src for _, src, _, _ in sents)
        major = src_counts.most_common(1)[0][0] if src_counts else ""
        for w in words:
            # kiwipiepy 0.24: (form, score, freq, pos_score) 튜플. 구버전은 .form/.freq 속성
            form = str(w[0] if isinstance(w, tuple) else w.form)
            wfreq = int(w[2] if isinstance(w, tuple) else w.freq)
            key = nospace(form).lower()
            if key in known or key in found or junk_reason(form) or not judge.unknown(form):
                continue
            m = found[key] = Mined(surface=form, freq=wfreq)
            m.by_source[major] = wfreq
            # 증거: 그 글자열이 든 문장 중 quality 상위 5
            for sent_id, _src, text_, q in sents:
                if form in text_ and not contains_pii(text_) and len(text_) <= 200:
                    item = (float(q), sent_id, text_)
                    if len(m.evidence) < 5:
                        heapq.heappush(m.evidence, item)
                    elif item > m.evidence[0]:
                        heapq.heapreplace(m.evidence, item)
    return {k: m for k, m in found.items() if m.freq >= min_cnt}


async def known_surfaces(db: AsyncSession) -> set[str]:
    rows = (await db.execute(select(SlangTerm.surface, SlangTerm.variants))).all()
    out: set[str] = set()
    for surface, variants in rows:
        out.add(nospace(surface).lower())
        for v in variants or []:
            out.add(nospace(v).lower())
    return out


async def sample_sentences(db: AsyncSession, source_id: int, n: int) -> list[tuple[int, str, str, float]]:
    """출처에서 문장 n개 표본 (TABLESAMPLE SYSTEM; 작은 테이블은 전부)."""
    total = int(
        (await db.execute(sql("SELECT count(*) FROM corpus_sents WHERE source_id = :s"), {"s": source_id})).scalar()
        or 0
    )
    code = (await db.execute(select(CorpusSource.code).where(CorpusSource.id == source_id))).scalar_one()
    if total == 0:
        return []
    pct = 100.0 if total <= n else min(100.0, 100.0 * n / total * 1.5)
    q = (
        f"SELECT id, text, quality FROM corpus_sents TABLESAMPLE SYSTEM ({pct:.3f}) WHERE source_id = :s LIMIT :n"
        if pct < 100.0
        else "SELECT id, text, quality FROM corpus_sents WHERE source_id = :s LIMIT :n"
    )
    rows = (await db.execute(sql(q), {"s": source_id, "n": n})).all()
    return [(int(i), code, t, float(qq)) for i, t, qq in rows]


async def upsert_candidates(db: AsyncSession, mined: dict[str, Mined]) -> dict[str, int]:
    """채굴 결과를 term_candidates 에 upsert. 이미 있는 후보(참고 사전 gloss 포함)는 빈도·증거·사용 비중을 병합한다."""
    if not mined:
        return {"new": 0, "merged": 0}
    axes = await load_axes(db)
    priors = {code: p for _, (code, p) in (await load_priors(db)).items()}
    existing = (
        await db.execute(
            select(
                TermCandidate.id,
                TermCandidate.surface,
                TermCandidate.glosses,
                TermCandidate.freq_by_source,
                TermCandidate.status,
            )
        )
    ).all()
    by_key = {nospace(sf).lower(): (cid, glosses, fbs or {}, status) for cid, sf, glosses, fbs, status in existing}
    n_new = n_merged = 0
    now = datetime.now(UTC)
    for key, m in mined.items():
        ev = [{"sent_id": sid, "text": t} for _q, sid, t in sorted(m.evidence, reverse=True)]
        prev = by_key.get(key)
        if prev is not None:
            cid, glosses, fbs_prev, status = prev
            fbs = dict(fbs_prev)
            for src, n in m.by_source.items():
                fbs[src] = int(n)  # 같은 출처는 최신 표본으로 교체(누적하면 표본을 다시 뽑을 때마다 불어난다)
            freq = sum(int(v) for v in fbs.values())
            usage = usage_from_counts({k: int(v) for k, v in fbs.items()}, priors, axes)
            score = candidate_score(m.surface, freq, len(fbs), bool(glosses))
            await db.execute(
                sql(
                    "UPDATE term_candidates SET freq = :f, freq_by_source = CAST(:fbs AS jsonb), "
                    "usage = CAST(:u AS jsonb), "
                    "evidence = CASE WHEN jsonb_array_length(evidence) = 0 THEN CAST(:ev AS jsonb) ELSE evidence END, "
                    "score = CASE WHEN status = 'new' THEN :sc ELSE score END, updated_at = :now WHERE id = :id"
                ),
                {
                    "f": freq,
                    "fbs": json.dumps(fbs),
                    "u": json.dumps(usage),
                    "ev": json.dumps(ev, ensure_ascii=False),
                    "sc": score,
                    "now": now,
                    "id": cid,
                },
            )
            n_merged += 1
            continue
        fbs = {k: int(v) for k, v in m.by_source.items()}
        usage = usage_from_counts(fbs, priors, axes)
        score = candidate_score(m.surface, m.freq, len(fbs), False)
        if score <= 0:
            continue
        lang = "en" if not _HANGUL.search(m.surface) and _LATIN.search(m.surface) else "ko"
        await db.execute(
            sql(
                "INSERT INTO term_candidates "
                "(surface, lang, freq, freq_by_source, usage, glosses, evidence, score, status) "
                "VALUES (:s, :lang, :f, CAST(:fbs AS jsonb), CAST(:u AS jsonb), '[]'::jsonb, "
                "CAST(:ev AS jsonb), :sc, 'new') "
                "ON CONFLICT (surface) DO NOTHING"
            ),
            {
                "s": m.surface[:120],
                "lang": lang,
                "f": m.freq,
                "fbs": json.dumps(fbs),
                "u": json.dumps(usage),
                "ev": json.dumps(ev, ensure_ascii=False),
                "sc": score,
            },
        )
        n_new += 1
    await db.commit()
    return {"new": n_new, "merged": n_merged}


async def mine_source(db: AsyncSession, source_id: int, *, sample: int | None = None) -> dict[str, int]:
    """한 출처: 표본 → 채굴 → upsert."""
    sample = sample or get_settings().MINE_SAMPLE
    sents = await sample_sentences(db, source_id, sample)
    if not sents:
        return {"sampled": 0, "found": 0, "new": 0, "merged": 0}
    known = await known_surfaces(db)
    kiwi = get_mining_kiwi()
    mined = await asyncio.to_thread(mine_sentences, sents, kiwi=kiwi, known=known)
    r = await upsert_candidates(db, mined)
    return {"sampled": len(sents), "found": len(mined), **r}


async def rescore_gloss_candidates(db: AsyncSession) -> int:
    """수집기가 넣은 gloss-only 후보(score 0, 말뭉치 빈도 없음)에 기본 점수를 준다 — 초안 순서에 들어오게."""
    rows = (
        await db.execute(
            select(
                TermCandidate.id,
                TermCandidate.surface,
                TermCandidate.freq,
                TermCandidate.freq_by_source,
                TermCandidate.glosses,
            ).where(TermCandidate.status == "new", TermCandidate.score <= 0)
        )
    ).all()
    params = []
    for cid, surface, freq, fbs, glosses in rows:
        sc = candidate_score(surface, max(int(freq or 0), 1), max(len(fbs or {}), 1), bool(glosses))
        params.append({"id": cid, "sc": sc})
    if params:
        await db.execute(sql("UPDATE term_candidates SET score = :sc WHERE id = :id"), params)
        await db.commit()
    return len(params)


async def count_gloss_candidates(db: AsyncSession, *, limit: int = 3000, min_chars: int = 2) -> dict[str, int]:
    """참고 사전에서 온 후보(gloss 있음, 빈도 없음)를 말뭉치에서 직접 세어 freq_by_source·usage·증거·score 를 채운다.

    채굴기는 kiwi 가 모르는 어간만 세므로 '프사'처럼 kiwi 사전에 있는 신조어는 빈도 0 으로 남는다 → trgm ILIKE 로 보완.
    3자 미만은 trgm 인덱스를 못 타서(순차 탐색) 느리다 — min_chars 로 조절. 점수 순으로 limit 개.
    """
    axes = await load_axes(db)
    priors = await load_priors(db)
    pri_by_code = {code: p for _, (code, p) in priors.items()}
    rows = (
        await db.execute(
            select(TermCandidate.id, TermCandidate.surface, TermCandidate.glosses, TermCandidate.lang)
            .where(
                TermCandidate.status == "new",
                TermCandidate.lang != "en",
                sql("jsonb_array_length(glosses) > 0"),
                sql("freq_by_source = '{}'::jsonb"),
            )
            .order_by(TermCandidate.score.desc(), TermCandidate.id)
            .limit(limit)
        )
    ).all()
    n_done = n_hit = 0
    for cid, surface, glosses, _lang in rows:
        if len(nospace(surface)) < min_chars or junk_reason(surface):
            continue
        pat = f"%{surface}%"
        counts = (
            await db.execute(
                sql("SELECT source_id, count(*) FROM corpus_sents WHERE text ILIKE :p GROUP BY 1"), {"p": pat}
            )
        ).all()
        fbs = {priors[sid][0]: int(n) for sid, n in counts if sid in priors}
        freq = sum(fbs.values())
        ev: list[dict[str, Any]] = []
        if freq:
            ev_rows = (
                await db.execute(
                    sql(
                        "SELECT id, text FROM corpus_sents WHERE text ILIKE :p AND length(text) <= 200 "
                        "ORDER BY quality DESC, id LIMIT 8"
                    ),
                    {"p": pat},
                )
            ).all()
            ev = [{"sent_id": int(i), "text": t} for i, t in ev_rows if not contains_pii(t)][:5]
            n_hit += 1
        usage = usage_from_counts(fbs, pri_by_code, axes)
        score = candidate_score(surface, max(freq, 1), max(len(fbs), 1), bool(glosses))
        await db.execute(
            sql(
                "UPDATE term_candidates SET freq = :f, freq_by_source = CAST(:fbs AS jsonb), "
                "usage = CAST(:u AS jsonb), "
                "evidence = CASE WHEN jsonb_array_length(evidence) = 0 THEN CAST(:ev AS jsonb) ELSE evidence END, "
                "score = :sc, updated_at = now() WHERE id = :id"
            ),
            {
                "f": freq,
                "fbs": json.dumps(fbs if fbs else {"_counted": 0}),
                "u": json.dumps(usage),
                "ev": json.dumps(ev, ensure_ascii=False),
                "sc": score,
                "id": cid,
            },
        )
        n_done += 1
        if n_done % 50 == 0:
            await db.commit()
    await db.commit()
    return {"counted": n_done, "with_corpus_hits": n_hit}


async def reject_junk(db: AsyncSession) -> dict[str, int]:
    """status='new' 후보 중 지금 휴리스틱으로 걸러지는 것을 rejected 로. 휴리스틱을 조인 뒤 다시 돌린다.

    멸칭·욕설·조각(junk_reason) + 참고 사전 gloss 가 없는 한국어 후보 중 어미가 잘린 용언 조각(verb_fragment).
    """
    rows = (
        await db.execute(
            select(
                TermCandidate.id, TermCandidate.surface, TermCandidate.lang, TermCandidate.glosses, TermCandidate.freq
            ).where(TermCandidate.status == "new")
        )
    ).all()
    kiwi = get_mining_kiwi()
    params = []
    for cid, surface, lang, glosses, freq in rows:
        why = gate_reason(surface, kiwi, lang=lang or "ko", glosses=glosses, freq=int(freq or 0))
        if why:
            params.append({"id": cid, "r": f"junk:{why}"})
    if params:
        await db.execute(
            sql("UPDATE term_candidates SET status = 'rejected', reason = :r, updated_at = now() WHERE id = :id"),
            params,
        )
        await db.commit()
    out: dict[str, int] = defaultdict(int)
    for p in params:
        out[p["r"]] += 1
    return dict(out)


async def revive_junk(db: AsyncSession) -> list[str]:
    """게이트 규칙이 바뀐 뒤: 'junk:*' 로 거절된 후보를 다시 평가해 통과하는 것을 new 로 되돌린다. 표면형 목록 반환."""
    rows = (
        await db.execute(
            select(
                TermCandidate.id, TermCandidate.surface, TermCandidate.lang, TermCandidate.glosses, TermCandidate.freq
            ).where(TermCandidate.status == "rejected", TermCandidate.reason.like("junk:%"))
        )
    ).all()
    kiwi = get_mining_kiwi()
    revived: list[tuple[int, str]] = []
    for cid, surface, lang, glosses, freq in rows:
        if gate_reason(surface, kiwi, lang=lang or "ko", glosses=glosses, freq=int(freq or 0)) is None:
            revived.append((cid, surface))
    if revived:
        await db.execute(
            sql("UPDATE term_candidates SET status = 'new', reason = '', updated_at = now() WHERE id = :id"),
            [{"id": cid} for cid, _ in revived],
        )
        await db.commit()
    return sorted(sf for _, sf in revived)


# ---------------------------------------------------------------------------
# ③ 초안 (draft_senses)
# ---------------------------------------------------------------------------
def _trim_glosses(glosses: Sequence[dict[str, Any]], limit: int = 500) -> str:
    out: list[str] = []
    used = 0
    for g in glosses:
        src = GLOSS_SOURCES.get(str(g.get("source", "")), str(g.get("source", "")))
        txt = " ".join(str(g.get("gloss", "")).split())
        if not txt:
            continue
        room = limit - used
        if room <= 20:
            break
        line = f"- [{src}] {txt[: max(0, room - 10)]}"
        out.append(line)
        used += len(line)
    return "\n".join(out) or "(없음)"


def build_draft_prompt(c: TermCandidate) -> tuple[str, list[dict[str, Any]]]:
    """후보 → 프롬프트 문자열과 번호 매긴 증거 목록(PII 제거)."""
    evidence = [
        e for e in (c.evidence or []) if isinstance(e, dict) and e.get("text") and not contains_pii(str(e["text"]))
    ][:5]
    ev_lines = "\n".join(f"{i}. {str(e['text'])[:120]}" for i, e in enumerate(evidence)) or "(없음)"
    usage = (
        ", ".join(f"{k} {v:.2f}" for k, v in sorted((c.usage or {}).items(), key=lambda kv: -float(kv[1]))[:6])
        or "(정보 없음)"
    )
    prompt = render(
        "draft_sense",
        surface=c.surface,
        lang=c.lang or "ko",
        glosses=_trim_glosses(c.glosses or []),
        evidence=ev_lines,
        usage=usage,
        freq=str(c.freq or 0),
    )
    return prompt, evidence


def clean_draft(
    raw: dict[str, Any], n_evidence: int, groups: Iterable[str], surface: str
) -> tuple[dict[str, Any] | None, str]:
    """LLM 출력 정리·검증. (초안, 거절 이유). 초안이 None이면 거절."""
    if not isinstance(raw, dict):
        return None, "not_object"
    if any(b in nospace(surface) for b in BLOCKLIST):
        return None, "blocklist"
    if raw.get("is_slur") is True:
        return None, "slur"
    if raw.get("is_slang") is False:
        why = " ".join(str(raw.get("reject_reason") or "").split())[:120]
        return None, f"not_slang:{why}" if why else "not_slang"
    meaning = " ".join(str(raw.get("meaning") or "").split())
    if len(meaning) < 2:
        return None, "no_meaning"
    if any(b in nospace(meaning) for b in BLOCKLIST):
        return None, "blocklist_meaning"
    register = str(raw.get("register") or "중립").strip()
    if register not in REGISTERS:
        register = "중립"
    try:
        polarity = int(raw.get("polarity") or 0)
    except (TypeError, ValueError):
        polarity = 0
    polarity = max(-1, min(1, polarity))
    pos = str(raw.get("pos") or "").strip()
    if pos not in POS_TAGS:
        pos = "구" if " " in surface.strip() else "명사"
    variants_raw = raw.get("variants") or []
    variants = []
    if isinstance(variants_raw, list):
        for v in variants_raw:
            vs = " ".join(str(v).split())
            if 1 <= len(vs) <= 40 and nospace(vs).lower() != nospace(surface).lower() and vs not in variants:
                variants.append(vs)
    variants = variants[:8]
    try:
        conf = max(0.0, min(1.0, float(raw.get("confidence", 0.5))))
    except (TypeError, ValueError):
        conf = 0.5
    gh = str(raw.get("group_hint") or "").strip()
    group_set = set(groups)
    if gh not in group_set:
        gh = ""
    idxs: list[int] = []
    for x in raw.get("example_sents") or []:
        try:
            i = int(x)
        except (TypeError, ValueError):
            continue
        if 0 <= i < n_evidence and i not in idxs:
            idxs.append(i)
    lemma = " ".join(str(raw.get("lemma") or surface).split())[:120]
    draft = {
        "meaning": meaning[:60],
        "register": register,
        "polarity": polarity,
        "variants": variants,
        "lemma": lemma or surface,
        "pos": pos,
        "nuance": " ".join(str(raw.get("nuance") or "").split())[:80],
        "origin": " ".join(str(raw.get("origin") or "").split())[:120],
        "era": " ".join(str(raw.get("era") or "").split())[:24],
        "group_hint": gh,
        "example_sents": idxs[:3],
        "confidence": round(conf, 3),
    }
    return draft, ""


async def draft_candidate(
    db: AsyncSession, llm: LLM, c: TermCandidate, groups: Iterable[str], *, timeout: float = 180.0
) -> str:
    """후보 하나를 LLM으로 초안 → 'drafted' | 'rejected' | 'error'. 커밋까지."""
    s = get_settings()
    if any(b in nospace(c.surface) for b in BLOCKLIST):  # 멸칭은 LLM에 묻지도 않는다
        c.status, c.reason, c.updated_at = "rejected", "blocklist", datetime.now(UTC)
        await db.commit()
        return c.status
    prompt, evidence = build_draft_prompt(c)
    usage: dict[str, int] = {}
    t0 = time.monotonic()
    try:
        raw = await llm.complete_json(
            prompt, name="draft_sense", timeout=timeout, temperature=0.2, max_tokens=400, usage=usage
        )
    except LLMError as e:
        log.warning(json.dumps({"event": "draft", "id": c.id, "ok": False, "reason": type(e).__name__}))
        return "error"
    draft, reason = clean_draft(raw, len(evidence), groups, c.surface)
    c.updated_at = datetime.now(UTC)
    if draft is None:
        c.status, c.reason = "rejected", reason
        c.draft = {"raw": {k: raw.get(k) for k in ("is_slang", "is_slur", "reject_reason", "meaning")}}
    else:
        draft["evidence_used"] = [evidence[i] for i in draft["example_sents"]]
        c.status, c.reason, c.draft = "drafted", "", draft
    if (usage.get("in") or usage.get("out")) and (s.LLM_PRICE_IN_PER_1K_KRW or s.LLM_PRICE_OUT_PER_1K_KRW):
        from app.services import budget

        await budget.record(db, usage.get("in", 0), usage.get("out", 0))
    await db.commit()
    log.info(
        json.dumps(
            {
                "event": "draft",
                "id": c.id,
                "surface": c.surface,
                "status": c.status,
                "reason": c.reason,
                "ms": int((time.monotonic() - t0) * 1000),
                "tokens": usage,
            },
            ensure_ascii=False,
        )
    )
    return c.status


# ---------------------------------------------------------------------------
# ④ 승격 (promote_terms)
# ---------------------------------------------------------------------------
@dataclass
class PromoteResult:
    candidate_id: int
    surface: str
    action: str  # created | sense_added | attached | skipped
    status: str = ""
    source: str = ""
    group: str = ""
    term_id: int | None = None
    meaning: str = ""
    note: str = ""


def gloss_source_of(c: TermCandidate) -> str | None:
    for g in c.glosses or []:
        src = GLOSS_SOURCES.get(str(g.get("source", "")))
        if src and str(g.get("gloss", "")).strip():
            return src
    return None


async def _find_term(db: AsyncSession, surface: str, variants: Sequence[str]) -> SlangTerm | None:
    """표면형·변이형의 공백 제거 소문자 키로 기존 표현을 찾는다 (표제어 일치 우선)."""
    keys = sorted({nospace(surface).lower(), *(nospace(v).lower() for v in variants)})
    tid = (
        await db.execute(
            sql(
                """
                SELECT id FROM slang_terms
                WHERE status <> 'deprecated' AND (
                  lower(regexp_replace(surface, '\\s', '', 'g')) = ANY(CAST(:keys AS text[]))
                  OR EXISTS (SELECT 1 FROM unnest(variants) v
                             WHERE lower(regexp_replace(v, '\\s', '', 'g')) = ANY(CAST(:keys AS text[])))
                )
                ORDER BY (lower(regexp_replace(surface, '\\s', '', 'g')) = ANY(CAST(:keys AS text[]))) DESC, id
                LIMIT 1
                """
            ),
            {"keys": keys},
        )
    ).scalar()
    return await db.get(SlangTerm, int(tid)) if tid is not None else None


async def _delete_term(db: AsyncSession, term: SlangTerm) -> None:
    """표현 삭제 + 말뭉치 term_ids 에서 그 id 제거 (남겨 두면 term_stats FK 가 깨진다)."""
    await db.execute(
        sql(
            "UPDATE corpus_sents SET term_ids = array_remove(term_ids, CAST(:id AS int)) "
            "WHERE term_ids @> ARRAY[CAST(:id AS int)]"
        ),
        {"id": term.id},
    )
    await db.delete(term)


async def _senses_of(db: AsyncSession, term_id: int) -> list[Sense]:
    return list((await db.execute(select(Sense).where(Sense.term_id == term_id).order_by(Sense.id))).scalars())


async def promote_candidate(db: AsyncSession, c: TermCandidate, *, dry_run: bool = False) -> PromoteResult:
    """drafted 후보 → slang_terms/senses/examples/sense_evidence. 시드·사람 검증 뜻은 건드리지 않는다.

    - 표면형(변이형 포함)이 이미 있으면: 초안 집단에 sense가 있으면 증거·사용 비중·변이형만(attached);
      다른 집단이고 증거가 그 집단을 뒷받침하면(usage[집단] ≥ 0.2 또는 group_hint) sense 추가(sense_added).
    - 없으면 새 표현(created). 참고 사전 gloss + confidence ≥ MINE_AUTO_VERIFY_MIN_CONF → verified/source=사전,
      아니면 ai_candidate/source=corpus.
    """
    s = get_settings()
    d = c.draft or {}
    res = PromoteResult(candidate_id=c.id, surface=c.surface, action="skipped", meaning=str(d.get("meaning", "")))
    if c.status != "drafted" or not d.get("meaning"):
        res.note = "not drafted"
        return res
    std = gate_reason(c.surface, get_mining_kiwi(), lang=c.lang or "ko", glosses=c.glosses, freq=int(c.freq or 0))
    if std and claude_vouched(d, std):
        std = None  # Claude 초안이 은어라고 판정 — 규칙 게이트보다 그 판정을 따른다 (ADR-009)
    if std:
        res.note = std
        if not dry_run:
            c.status, c.reason = "rejected", f"junk:{std}"
            await db.commit()
        return res
    groups = {g.code: g for g in (await db.execute(select(Group))).scalars()}
    axes = {code: g.axis for code, g in groups.items()}
    usage = {k: float(v) for k, v in (c.usage or {}).items()}
    gh = str(d.get("group_hint") or "")
    group_code = gh if gh in groups else dominant_group(usage, axes, c.lang or "ko")
    group = groups[group_code]
    res.group = group_code
    gsrc = gloss_source_of(c)
    conf = float(d.get("confidence", 0.5))
    auto_verify = bool(s.MINE_AUTO_VERIFY_GLOSS and gsrc and conf >= s.MINE_AUTO_VERIFY_MIN_CONF)
    status = "verified" if auto_verify else "ai_candidate"
    source = (gsrc or "corpus") if auto_verify else "corpus"
    gloss_source = gsrc if auto_verify else "llm"
    variants = [str(v) for v in (d.get("variants") or [])]
    evidence = [e for e in (d.get("evidence_used") or c.evidence or []) if isinstance(e, dict) and e.get("text")][:5]

    term = await _find_term(db, c.surface, variants)
    if term is not None:
        res.term_id = term.id
        senses_now = await _senses_of(db, term.id)
        same = next((x for x in senses_now if x.group_id == group.id), None)
        provisional_sense = next((x for x in senses_now if x.relation_hint == FAST_GLOSS_SOURCE), None)
        if same is None and provisional_sense is not None and term.source == FAST_GLOSS_SOURCE and not dry_run:
            provisional_sense.group_id = group.id  # 빠른 경로가 고른 집단은 임시값 — 초안의 집단으로 옮긴다
            await db.flush()
            same = provisional_sense
        new_variants = sorted(
            set(term.variants or []) | {v for v in variants if nospace(v).lower() != nospace(term.surface).lower()}
        )
        provisional = term.source == FAST_GLOSS_SOURCE and term.status == "ai_candidate"
        if same is not None and provisional and same.verified_by is None:
            # 빠른 경로(gloss-only)의 임시 sense — 우리 것이니 초안으로 덮어쓰고 규칙대로 verified/ai_candidate 결정
            res.action, res.status, res.source = "upgraded", status, source
            if not dry_run:
                term.status, term.source = status, source
                term.variants = new_variants
                term.lemma = str(d.get("lemma") or term.surface)[:120]
                term.pos = str(d.get("pos") or "")[:12] or term.pos
                term.usage, term.freq = usage, int(c.freq or term.freq or 0)
                same.meaning = str(d["meaning"])[:200]
                same.register = str(d.get("register") or "중립")[:16]
                same.polarity = int(d.get("polarity") or 0)
                same.confidence = round(conf, 3)
                same.nuance, same.origin = str(d.get("nuance") or ""), str(d.get("origin") or "")
                same.era, same.gloss_source = str(d.get("era") or "")[:24], gloss_source
                same.usage = sense_usage(usage, group_code, axes)
                same.relation_hint = None
                await _attach_evidence(db, same, evidence, add_examples=True)
                await attach_auto_equivalents(db, same, d.get("equivalents"), groups)
                c.status, c.term_id, c.reason = "promoted", term.id, "upgraded"
                await db.commit()
            return res
        if same is not None:
            res.action, res.status, res.source = "attached", term.status, term.source
            res.note = "same group sense exists — meaning kept"
            if not dry_run:
                term.variants = new_variants
                if not term.lemma:
                    term.lemma = str(d.get("lemma") or term.surface)[:120]
                if not term.pos:
                    term.pos = str(d.get("pos") or "")[:12] or None
                if not same.nuance and d.get("nuance"):
                    same.nuance = str(d["nuance"])
                if not same.origin and d.get("origin"):
                    same.origin = str(d["origin"])
                if not same.era and d.get("era"):
                    same.era = str(d["era"])[:24]
                await _attach_evidence(db, same, evidence, add_examples=False)
                c.status, c.term_id, c.reason = "promoted", term.id, "attached"
                await db.commit()
            return res
        # 다른 집단 sense 추가는 말뭉치 사용 비중이 뒷받침해야 한다(힌트만으로는 안 됨). 시드·검증 표현은 확신도도 요구
        supported = usage.get(group_code, 0.0) >= 0.2 and (term.status not in ("seed", "verified") or conf >= 0.7)
        if not supported:
            res.action, res.note = "attached", "other-group sense exists; evidence does not support new group"
            if not dry_run:
                term.variants = new_variants
                c.status, c.term_id, c.reason = "promoted", term.id, "attached:no-support"
                await db.commit()
            return res
        res.action, res.status, res.source = "sense_added", term.status, term.source
        if dry_run:
            return res
        term.variants = new_variants
        sense = Sense(
            term_id=term.id,
            group_id=group.id,
            meaning=str(d["meaning"])[:200],
            register=str(d.get("register") or "중립")[:16],
            polarity=int(d.get("polarity") or 0),
            confidence=round(conf, 3),
            nuance=str(d.get("nuance") or ""),
            origin=str(d.get("origin") or ""),
            era=str(d.get("era") or "")[:24],
            gloss_source=gloss_source,
            usage=sense_usage(term.usage or usage, group_code, axes),
        )
        db.add(sense)
        await db.flush()
        await _attach_evidence(db, sense, evidence, add_examples=True)
        await attach_auto_equivalents(db, sense, d.get("equivalents"), groups)
        c.status, c.term_id, c.reason = "promoted", term.id, "sense_added"
        await db.commit()
        return res

    res.action, res.status, res.source = "created", status, source
    if dry_run:
        return res
    term = SlangTerm(
        surface=c.surface[:120],
        variants=sorted(set(variants)),
        lang=term_lang(c.lang, group),
        status=status,
        source=source,
        lemma=str(d.get("lemma") or c.surface)[:120],
        pos=str(d.get("pos") or "")[:12] or None,
        usage=usage,
        freq=int(c.freq or 0),
    )
    db.add(term)
    await db.flush()
    sense = Sense(
        term_id=term.id,
        group_id=group.id,
        meaning=str(d["meaning"])[:200],
        register=str(d.get("register") or "중립")[:16],
        polarity=int(d.get("polarity") or 0),
        confidence=round(conf, 3),
        nuance=str(d.get("nuance") or ""),
        origin=str(d.get("origin") or ""),
        era=str(d.get("era") or "")[:24],
        gloss_source=gloss_source,
        usage=sense_usage(usage, group_code, axes),
    )
    db.add(sense)
    await db.flush()
    await _attach_evidence(db, sense, evidence, add_examples=True)
    await attach_auto_equivalents(db, sense, d.get("equivalents"), groups)
    c.status, c.term_id, c.reason = "promoted", term.id, "created"
    res.term_id = term.id
    await db.commit()
    return res


_WIKI_MARKUP = re.compile(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]|'{2,3}|\{\{[^}]*\}\}|<[^>]+>|\[\*[^\]]*\]")
_GLOSS_HEAD = re.compile(r"^[\w가-힣 ·'\"()]{1,30}?(은|는|이란|란|이라는|라는)\s+")
_GLOSS_TAIL = re.compile(
    r"(을|를)?\s*(뜻하는|의미하는|가리키는|이르는|일컫는)\s*(말|표현|용어|단어|신조어|은어)?(이다|입니다|이에요|임)?\.?$"
    r"|(이다|입니다|이에요|임)\.?$|\.$"
)
FAST_GLOSS_SOURCE = "gloss"  # 빠른 경로로 만든 임시 표현의 slang_terms.source — LLM 초안이 나오면 덮어쓴다


def gloss_meaning(gloss: str, surface: str = "", limit: int = 60) -> str:
    """참고 사전 gloss 첫 문장 → 짧은 뜻. 위키 마크업·'X는 …' 머리·'…을 뜻하는 말이다' 꼬리를 떼고 ≤limit 자."""
    g = _WIKI_MARKUP.sub(lambda m: m.group(1) or "", gloss or "")
    g = " ".join(g.split())
    if not g:
        return ""
    m = re.search(r"(다\.|[.!?])\s", g)  # 첫 문장 경계
    first = g[: m.end()].strip() if m else g
    if surface and first.startswith(surface):
        first = _GLOSS_HEAD.sub("", first, count=1)
    first = _GLOSS_TAIL.sub("", first).strip(" ,;:")
    if len(first) > limit:
        cut = first[:limit]
        sp = cut.rfind(" ")
        first = (cut[:sp] if sp > limit // 2 else cut).rstrip(" ,·")
    return first


def best_gloss(c: TermCandidate) -> tuple[str, str] | None:
    """(정리한 뜻, 사전 코드). namuwiki > urimalsaem > wiktionary 순으로 뜻이 있는 첫 항목."""
    order = {"namuwiki": 0, "urimalsaem": 1, "wiktionary": 2}
    items = []
    for g in c.glosses or []:
        src = GLOSS_SOURCES.get(str(g.get("source", "")))
        meaning = gloss_meaning(str(g.get("gloss", "")), c.surface)
        if src and len(meaning) >= 2:
            items.append((order.get(src, 9), meaning, src))
    if not items:
        return None
    items.sort(key=lambda x: x[0])
    return items[0][1], items[0][2]


async def fast_gloss_candidates(db: AsyncSession, *, limit: int, include_en: bool = False) -> list[TermCandidate]:
    """빠른 경로 대상: new, 아직 표현에 연결되지 않음, gloss 있음, 말뭉치 빈도 ≥ MINE_MIN_FREQ.

    include_en=True 면 영어는 wiktionary 라벨만으로도(빈도 0) 포함 — 'free'·'cat' 같은 일반 단어가 수만 개라 기본 꺼짐.
    """
    s = get_settings()
    cond = "(freq >= :minf OR lang = 'en')" if include_en else "(freq >= :minf AND lang <> 'en')"
    q = (
        select(TermCandidate)
        .where(
            TermCandidate.status == "new",
            TermCandidate.term_id.is_(None),
            sql("jsonb_array_length(glosses) > 0"),
            sql(cond).bindparams(minf=s.MINE_MIN_FREQ),
        )
        .order_by(TermCandidate.score.desc(), TermCandidate.id)
        .limit(limit)
    )
    return list((await db.execute(q)).scalars())


async def promote_fast_gloss(db: AsyncSession, c: TermCandidate, *, dry_run: bool = False) -> PromoteResult:
    """LLM 없이 gloss 첫 문장으로 임시 sense → ai_candidate / source='gloss' / gloss_source=<사전> / confidence 0.5.

    같은 표면형이 이미 있으면 후보를 그 표현에 연결만 한다. 후보 status 는 new 로 두어 LLM 초안이 뒤따르게 하고
    (promote_candidate 가 임시 sense 를 덮어쓰고 규칙대로 verified 로 올린다) reason='fast_gloss' 로 표시한다.
    """
    res = PromoteResult(candidate_id=c.id, surface=c.surface, action="skipped")
    bg = best_gloss(c)
    why = gate_reason(c.surface, get_mining_kiwi(), lang=c.lang or "ko", glosses=c.glosses, freq=int(c.freq or 0))
    if why and not dry_run:
        c.status, c.reason = "rejected", f"junk:{why}"
        await db.commit()
    if bg is None or why:
        res.note = f"junk:{why}" if why else "no usable gloss"
        return res
    meaning, gsrc = bg
    if _PROFANITY.search(nospace(meaning)) or any(b in nospace(meaning) for b in BLOCKLIST):
        res.note = "profane gloss"  # '18년'처럼 뜻풀이 자체가 욕설인 항목은 올리지 않는다 (LLM 초안은 그대로 기다림)
        return res
    res.meaning = meaning
    groups = {g.code: g for g in (await db.execute(select(Group))).scalars()}
    axes = {code: g.axis for code, g in groups.items()}
    usage = {k: float(v) for k, v in (c.usage or {}).items()}
    group_code = dominant_group(usage, axes, c.lang or "ko")
    res.group = group_code
    term = await _find_term(db, c.surface, [])
    if term is not None:
        res.action, res.term_id, res.status, res.source = "attached", term.id, term.status, term.source
        if not dry_run:
            c.term_id, c.reason = term.id, "fast_gloss:attached"
            await db.commit()
        return res
    res.action, res.status, res.source = "created", "ai_candidate", FAST_GLOSS_SOURCE
    if dry_run:
        return res
    term = SlangTerm(
        surface=c.surface[:120], variants=[], lang=term_lang(c.lang, groups[group_code]),
        status="ai_candidate", source=FAST_GLOSS_SOURCE,
        lemma=c.surface[:120], pos="구" if " " in c.surface.strip() else "명사", usage=usage, freq=int(c.freq or 0),
    )  # fmt: skip
    db.add(term)
    await db.flush()
    sense = Sense(
        term_id=term.id, group_id=groups[group_code].id, meaning=meaning[:200], register="중립", polarity=0,
        confidence=0.5, gloss_source=gsrc, usage=sense_usage(usage, group_code, axes),
        relation_hint=FAST_GLOSS_SOURCE,  # 임시 sense 표시 — LLM 초안이 오면 집단을 옮기고 덮어쓴다
    )  # fmt: skip
    db.add(sense)
    await db.flush()
    evidence = [e for e in (c.evidence or []) if isinstance(e, dict) and e.get("text")][:5]
    await _attach_evidence(db, sense, evidence, add_examples=True)
    c.term_id, c.reason = term.id, "fast_gloss"
    res.term_id = term.id
    await db.commit()
    return res


async def attach_auto_equivalents(
    db: AsyncSession, sense: Sense, equivalents: Any, groups: dict[str, Group], *, note: str = "claude-cli"
) -> int:
    """초안의 equivalents {group_code: [표현…]} 를 sense 의 'auto' 등가 표현으로. 시드·사람 검증 행은 건드리지 않는다.

    버리는 것: 모르는 집단, 자기 집단, 멸칭·욕설, 뜻풀이 패턴(gloss_detector), 길이 밖, 같은 (집단, 문구) 중복.
    """
    if not isinstance(equivalents, dict):
        return 0
    have = {
        (gid, " ".join(p.split()).lower())
        for gid, p in (
            await db.execute(
                select(Equivalent.target_group_id, Equivalent.phrase).where(Equivalent.sense_id == sense.id)
            )
        ).all()
    }
    n = 0
    for code, phrases in equivalents.items():
        g = groups.get(str(code))
        if g is None or g.id == sense.group_id:
            continue
        for raw in phrases if isinstance(phrases, list) else [phrases]:
            p = " ".join(str(raw).split())
            if not (1 <= len(p) <= 80) or _PROFANITY.search(nospace(p)) or any(b in nospace(p) for b in BLOCKLIST):
                continue
            if any(pat.search(p) for pat in GLOSS_PATTERNS):
                continue
            key = (g.id, p.lower())
            if key in have:
                continue
            db.add(Equivalent(sense_id=sense.id, target_group_id=g.id, phrase=p, note=note, verified_level="auto"))
            have.add(key)
            n += 1
    await db.flush()
    return n


async def _attach_evidence(
    db: AsyncSession, sense: Sense, evidence: Sequence[dict[str, Any]], *, add_examples: bool
) -> None:
    """증거 문장 → sense_evidence(실존 문장만) + examples(source='corpus', 최대 3). 이미 있으면 건너뜀."""
    sent_ids = [int(e["sent_id"]) for e in evidence if e.get("sent_id") is not None]
    if sent_ids:
        have = {
            int(i)
            for (i,) in (
                await db.execute(
                    sql("SELECT id FROM corpus_sents WHERE id = ANY(CAST(:ids AS bigint[]))"), {"ids": sent_ids}
                )
            ).all()
        }
        for sid in have:
            if await db.get(SenseEvidence, (sense.id, sid)) is None:
                db.add(SenseEvidence(sense_id=sense.id, sent_id=sid, weight=1.0))
    if add_examples:
        existing = {t for (t,) in (await db.execute(select(Example.text).where(Example.sense_id == sense.id))).all()}
        for e in evidence[:3]:
            t = " ".join(str(e["text"]).split())[:200]
            if t and t not in existing and not contains_pii(t):
                db.add(Example(sense_id=sense.id, text=t, situation="", source="corpus"))
                existing.add(t)
    await db.flush()


async def finish_promotion(db: AsyncSession, term_ids: Iterable[int], *, retag: bool = True) -> dict[str, int]:
    """승격 뒤 마무리: 기존 문장 재탐지 → 통계·사용 비중·증거 → 표현 임베딩 → 인덱스 무효화."""
    ids = sorted(set(term_ids))
    out = {"retagged": 0, "term_embedded": 0}
    if not ids:
        return out
    terms = list((await db.execute(select(SlangTerm).where(SlangTerm.id.in_(ids)))).scalars())
    if retag:
        out["retagged"] = await retag_for_terms(db, terms)
    await refresh_terms(db, ids)
    try:
        from scripts_common import embed_terms_missing  # data/scripts (CLI·테스트 경로에만 있다)

        out["term_embedded"] = await embed_terms_missing(db)
    except ImportError:
        pass
    lexicon_service.invalidate()
    return out


async def purge_standard_terms(db: AsyncSession) -> dict[str, int]:
    """이미 승격된 채굴 표현 중 표준어 판정에 걸리는 것과, 시드 표현에 채굴이 덧붙인 sense 를 걷어낸다.

    시드(source=seed)·사람 검증(verified_by)·사용자 저장(user_saved)은 건드리지 않는다.
    """
    kiwi = get_mining_kiwi()
    rows = list(
        (
            await db.execute(
                select(SlangTerm).where(SlangTerm.status != "seed", SlangTerm.source.notin_(("seed", "user_saved")))
            )
        ).scalars()
    )
    cand_info = {
        tid: (glosses, int(freq or 0))
        for tid, glosses, freq in (
            await db.execute(
                select(TermCandidate.term_id, TermCandidate.glosses, TermCandidate.freq).where(
                    TermCandidate.term_id.is_not(None)
                )
            )
        ).all()
    }
    n_terms = 0
    for t in rows:
        glosses, freq = cand_info.get(t.id, ([], t.freq or 0))
        why = gate_reason(t.surface, kiwi, lang=t.lang or "ko", glosses=glosses, freq=int(freq))
        if not why or any(x.verified_by is not None for x in await _senses_of(db, t.id)):
            continue
        await db.execute(
            sql("UPDATE term_candidates SET status = 'rejected', reason = :r, term_id = NULL WHERE term_id = :id"),
            {"id": t.id, "r": f"junk:{why}"},
        )
        await _delete_term(db, t)
        n_terms += 1
    # 승격(upgraded)된 표현에 남은 임시 sense 와, 마커 없이 들어간 옛 임시 sense(confidence 0.5·중립·어감 없음) 제거
    r_dupe = await db.execute(
        sql(
            """
            DELETE FROM senses s USING slang_terms t
            WHERE s.term_id = t.id AND t.status <> 'seed' AND t.source NOT IN ('seed', 'user_saved')
              AND s.verified_by IS NULL
              AND (s.relation_hint = 'gloss'
                   OR (s.confidence = 0.5 AND s.register = '중립' AND s.nuance = ''
                       AND s.gloss_source IN ('namuwiki', 'wiktionary', 'urimalsaem')))
              AND EXISTS (SELECT 1 FROM senses o WHERE o.term_id = t.id AND o.id <> s.id)
            """
        )
    )
    # 아직 임시 상태인 표현의 집단을 현재 규칙(gen 축 우선)으로 재배치
    axes = await load_axes(db)
    groups = {code: gid for gid, code in (await db.execute(select(Group.id, Group.code))).all()}
    prov = (
        await db.execute(
            select(Sense, SlangTerm)
            .join(SlangTerm, SlangTerm.id == Sense.term_id)
            .where(
                SlangTerm.source == FAST_GLOSS_SOURCE, SlangTerm.status == "ai_candidate", Sense.verified_by.is_(None)
            )
        )
    ).all()
    n_regroup = 0
    taken = {(sid, gid) for sid, gid in (await db.execute(select(Sense.term_id, Sense.group_id))).all()}
    for sense, term in prov:
        code = dominant_group({k: float(v) for k, v in (term.usage or {}).items()}, axes, term.lang or "ko")
        if groups.get(code) and sense.group_id != groups[code] and (term.id, groups[code]) not in taken:
            taken.discard((term.id, sense.group_id))
            taken.add((term.id, groups[code]))
            sense.group_id = groups[code]
            sense.usage = sense_usage({k: float(v) for k, v in (term.usage or {}).items()}, code, axes)
            n_regroup += 1
        if sense.relation_hint is None:
            sense.relation_hint = FAST_GLOSS_SOURCE
    # 시드 표현에 채굴이 덧붙인 sense(gloss_source 가 있는 것 — 시드 sense 는 NULL) 제거
    r = await db.execute(
        sql(
            "DELETE FROM senses s USING slang_terms t WHERE s.term_id = t.id AND t.status = 'seed' "
            "AND s.gloss_source IS NOT NULL AND s.verified_by IS NULL"
        )
    )
    await db.commit()
    lexicon_service.invalidate()
    return {
        "terms": n_terms,
        "seed_senses": int(getattr(r, "rowcount", 0) or 0),
        "dupe_senses": int(getattr(r_dupe, "rowcount", 0) or 0),
        "regrouped": n_regroup,
    }


_DEROGATORY_HINT = re.compile(r"정치|대통령|진영|지지자|팬덤|별명|비하")


async def find_derogatory_terms(db: AsyncSession) -> list[tuple[SlangTerm, Sense]]:
    """채굴 표현 중 register '비하' 이고 뜻·유래·어감에 인물·진영·팬덤 비하 단서가 있는 것 (시드·사람 검증 제외)."""
    rows = (
        await db.execute(
            select(SlangTerm, Sense)
            .join(Sense, Sense.term_id == SlangTerm.id)
            .where(
                SlangTerm.status != "seed",
                SlangTerm.source.notin_(("seed", "user_saved")),
                Sense.register == "비하",
                Sense.verified_by.is_(None),
            )
            .order_by(SlangTerm.freq.desc())
        )
    ).all()
    return [(t, s) for t, s in rows if _DEROGATORY_HINT.search(f"{s.meaning} {s.origin} {s.nuance}")]


async def purge_derogatory(db: AsyncSession, *, dry_run: bool = False) -> list[str]:
    """find_derogatory_terms 결과를 지우고(후보는 rejected:derogatory) 표면형 목록을 돌려준다."""
    hits = await find_derogatory_terms(db)
    surfaces = sorted({t.surface for t, _ in hits})
    if dry_run:
        return surfaces
    done: set[int] = set()
    for t, _ in hits:
        if t.id in done:
            continue
        await db.execute(
            sql(
                "UPDATE term_candidates SET status = 'rejected', reason = 'derogatory', term_id = NULL "
                "WHERE term_id = :id"
            ),
            {"id": t.id},
        )
        await _delete_term(db, t)
        done.add(t.id)
    await db.commit()
    lexicon_service.invalidate()
    return surfaces


async def undo_source(db: AsyncSession, source: str) -> int:
    """채굴로 만든 표현(source=<X>, 시드 아님, 사람 검증 없음)을 지우고 후보를 drafted 로 되돌린다."""
    rows = (await db.execute(select(SlangTerm).where(SlangTerm.source == source, SlangTerm.status != "seed"))).scalars()
    n = 0
    for t in list(rows):
        if any(x.verified_by is not None for x in await _senses_of(db, t.id)):
            continue
        await db.execute(
            sql("UPDATE term_candidates SET status = 'drafted', term_id = NULL, reason = 'undone' WHERE term_id = :id"),
            {"id": t.id},
        )
        await _delete_term(db, t)
        n += 1
    await db.commit()
    lexicon_service.invalidate()
    return n


def as_lex_entries(terms: Iterable[SlangTerm]) -> list[LexEntry]:
    return lexicon_service.entries_from_rows(list(terms))
