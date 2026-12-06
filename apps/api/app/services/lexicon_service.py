"""메모리 렉시콘 인덱스 (ADR-008): slang_terms → spotter.LexiconIndex.

LEXICON_REFRESH_S마다, 또는 invalidate()로 재적재.

탐지는 deprecated만 빼고 전부(seed·verified·ai_candidate). 집단으로 거르지 않는다.
"""

from __future__ import annotations

import asyncio
import time

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.spotter import LexEntry, LexiconIndex, Span
from app.models import Group, SlangTerm
from app.settings import get_settings

_index: LexiconIndex | None = None
_built_at = 0.0
_lock = asyncio.Lock()

_STATUS_ORDER = {"seed": 0, "verified": 0, "ai_candidate": 1}


def entries_from_rows(rows: list[SlangTerm]) -> list[LexEntry]:
    # verified가 먼저 등록되어 같은 글자열 충돌에서 이기도록 정렬
    rows = sorted(rows, key=lambda t: (_STATUS_ORDER.get(t.status, 2), t.id))
    return [
        LexEntry(
            term_id=t.id,
            surface=t.surface,
            variants=tuple(t.variants or ()),
            lemma=t.lemma,
            status=t.status,
            lang=t.lang or "ko",
            usage={k: float(v) for k, v in (t.usage or {}).items()},
        )
        for t in rows
        if t.status != "deprecated"
    ]


async def load_entries(db: AsyncSession) -> list[LexEntry]:
    rows = list((await db.execute(select(SlangTerm).where(SlangTerm.status != "deprecated"))).scalars())
    return entries_from_rows(rows)


async def get_index(db: AsyncSession, *, force: bool = False) -> LexiconIndex:
    """캐시된 인덱스. 만료되면 DB에서 다시 만든다 (수만 표현이면 1~2초 → 스레드에서)."""
    global _index, _built_at
    s = get_settings()
    if _index is not None and not force and time.monotonic() - _built_at < s.LEXICON_REFRESH_S:
        return _index
    async with _lock:
        if _index is not None and not force and time.monotonic() - _built_at < s.LEXICON_REFRESH_S:
            return _index
        entries = await load_entries(db)
        idx = await asyncio.to_thread(LexiconIndex, entries)
        _index, _built_at = idx, time.monotonic()
        return idx


def invalidate() -> None:
    """표현이 추가·검증됐을 때 (채택·검증·채굴 승격) 다음 요청에서 다시 만들게."""
    global _built_at
    _built_at = 0.0


def set_index(idx: LexiconIndex | None) -> None:
    """테스트·스크립트용 주입."""
    global _index, _built_at
    _index, _built_at = idx, time.monotonic() if idx else 0.0


def spot_langs(groups: dict[str, Group], codes: list[str]) -> set[str]:
    """탐지에 켤 렉시콘 언어: 기본 {"ko"}, 출발·상대 집단에 외국어 집단(axis=lang, lang_<언어>…)이 있으면 추가.

    lang_en_genz → 'en', lang_ja → 'ja'. 한국어끼리 번역에서 영어 표제어(free·cat…)가 엉뚱하게 잡히지 않게 한다.
    """
    langs = {"ko"}
    for c in codes:
        g = groups.get(c)
        if g is not None and g.axis == "lang" and c.startswith("lang_"):
            langs.add(c.split("_")[1])
    return langs


async def spot(db: AsyncSession, text: str, **kw) -> list[Span]:
    return (await get_index(db)).spot(text, **kw)
