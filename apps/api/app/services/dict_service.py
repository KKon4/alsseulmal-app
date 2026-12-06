"""사전 서비스: 조회 결과 모양(DictHit), 목록·상세 API.

v2(ADR-008)에서 표현 탐지는 app/ai/spotter(렉시콘 인덱스)가, 뜻 선택은 services/sense_service가 맡는다.
v1의 어절 n-gram + trigram SQL 조회는 제거했다 — 스포터가 같은 문장을 전부 덮는 것을 평가 20문장으로 확인했다
(ADR-008 진단 2).
DictHit는 호환용 모양: context_service, translate_service._finalize(sources·matched_term_ids), 템플릿 치환이 쓴다.
"""

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy import text as sql
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.errors import api_error
from app.models import Sense, SlangTerm, User
from app.schemas import EquivalentOut, ExampleOut, SenseOut, TermDetail
from app.services import group_service, safety_service
from app.services.textnorm import core, nospace


@dataclass
class DictHit:
    term_id: int
    sense_id: int
    term: str
    variants: list[str]
    group: str
    status: str
    meaning: str
    register: str
    polarity: int
    sim: float
    matched: list[str] = field(default_factory=list)  # 이 히트를 만든 후보(공백 제거형)
    equivalents: dict[str, list[str]] = field(default_factory=dict)  # tgt code -> phrases
    start: int | None = None  # 입력 문장에서의 글자 오프셋 (스포터 span)

    @property
    def verified(self) -> bool:
        return self.status in ("seed", "verified")

    def to_prompt(self, tgt_groups: list[str]) -> dict:
        return {
            "term": self.term,
            "meaning": self.meaning,
            "register": self.register,
            # 사용자가 고른 상대 집단 순서대로 (세대 → 조직 → 외국어)
            "equivalents": {g: self.equivalents[g] for g in tgt_groups if g in self.equivalents},
            "status": "verified" if self.verified else "미검증",
        }


def exact_hit(text: str, hits: list[DictHit]) -> DictHit | None:
    """문장 전체(웃음·문장부호 제외)가 사전 표현 하나와 일치하면 그 히트."""
    c = core(text)
    for h in hits:
        if c in h.matched:
            return h
    return None


def position(text: str, h: DictHit) -> int:
    """입력 문장에서 히트가 처음 나타나는 위치 (사전 결과 문장을 입력 순서대로 잇기 위해)."""
    if h.start is not None:
        return h.start
    t = nospace(text)
    idx = [t.find(m) for m in h.matched if t.find(m) >= 0]
    return min(idx) if idx else 10_000


def has_equivalent(h: DictHit, tgt_groups: list[str], lang_codes: set[str]) -> bool:
    """상대 집단(한국어 집단이 있으면 그것, 외국어만이면 외국어) 중 하나라도 등가 표현이 있으면 True."""
    main = [g for g in tgt_groups if g not in lang_codes] or tgt_groups
    return any(g in h.equivalents for g in main)


LIST_SQL = sql(
    """
    SELECT t.id AS term_id, t.surface AS term, s.meaning, g.code AS grp, t.status
    FROM slang_terms t
    JOIN senses s ON s.term_id = t.id
    JOIN groups g ON g.id = s.group_id
    WHERE (t.status IN ('seed', 'verified')
           OR (t.status = 'ai_candidate' AND EXISTS (
                 -- '내 저장': 내가 저장한 번역에서 나온 후보 (다른 사람이 먼저 올린 같은 표현도)
                 SELECT 1 FROM saved_items si JOIN translations tr ON tr.id = si.translation_id
                 WHERE si.user_id = :uid
                   AND (tr.id = t.source_translation_id OR tr.output -> 'key_terms' ? t.surface))))
      AND (:q = '' OR t.surface ILIKE :like OR array_to_string(t.variants, ' ') ILIKE :like OR s.meaning ILIKE :like
           OR replace(t.surface, ' ', '') ILIKE :like_ns)
      AND (:grp = '' OR g.code = :grp)
    ORDER BY (t.status = 'ai_candidate') DESC, t.created_at DESC, t.id, g.sort
    LIMIT 300
    """
)


async def list_terms(db: AsyncSession, user: User, q: str = "", group: str = "", *, safe: bool = False) -> list[dict]:
    """사전 목록: verified(+시드) + 내가 저장해 생긴 후보('내 저장'). safe면 수위 높은 표제어·뜻은 뺀다."""
    q = (q or "").strip()[:60]
    esc = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    rows = (
        await db.execute(
            LIST_SQL,
            {
                "uid": user.id,
                "q": q,
                "like": f"%{esc}%",
                "like_ns": f"%{nospace(esc)}%",
                "grp": (group or "").strip(),
            },
        )
    ).mappings()
    return [
        {"term_id": r["term_id"], "term": r["term"], "meaning": r["meaning"], "group": r["grp"], "status": r["status"]}
        for r in rows
        if not safe or not (safety_service.is_explicit(r["term"]) or safety_service.is_explicit(r["meaning"]))
    ]


async def detail(db: AsyncSession, user: User, term_id: int, *, safe: bool = False) -> TermDetail:
    """GET /dict/{term_id}: 표현 + 집단별 뜻 + 등가 표현 + 예문. 후보는 내가 저장한 것만."""
    term = await db.get(SlangTerm, term_id)
    if term is None or term.status == "deprecated":
        raise api_error(404, "NOT_FOUND", "사전에 없는 말이에요")
    if term.status == "ai_candidate":
        mine = await list_terms(db, user, term.surface)
        if not any(r["term_id"] == term.id for r in mine):
            raise api_error(404, "NOT_FOUND", "사전에 없는 말이에요")
    groups = {g.id: g for g in await group_service.list_groups(db)}
    senses = list(
        (
            await db.execute(
                select(Sense)
                .where(Sense.term_id == term.id)
                .options(selectinload(Sense.equivalents), selectinload(Sense.examples))
                .order_by(Sense.id)
            )
        ).scalars()
    )
    hidden = 0
    outs: list[SenseOut] = []
    for s in senses:
        exs = [ExampleOut(text=x.text, situation=x.situation) for x in s.examples]
        if safe:  # 수위 높은 예문 가리기 (토글)
            kept = [x for x in exs if not safety_service.is_explicit(x.text)]
            hidden += len(exs) - len(kept)
            exs = kept
        outs.append(
            SenseOut(
                id=s.id,
                group=groups[s.group_id].code,
                meaning=s.meaning,
                register=s.register,
                polarity=s.polarity,
                verified=term.status in ("seed", "verified"),
                equivalents=[
                    EquivalentOut(group=groups[e.target_group_id].code, phrase=e.phrase)
                    for e in s.equivalents
                    if e.target_group_id in groups
                ],
                examples=exs,
            )
        )
    return TermDetail(
        term_id=term.id,
        term=term.surface,
        variants=list(term.variants or []),
        lang=term.lang,
        status=term.status,
        senses=outs,
        hidden_examples=hidden,
    )
