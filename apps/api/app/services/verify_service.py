"""사람 검증 (7.3): 후보(ai_candidate) → '쓴다/뜻 다름/모름' + 등가 표현 수정. 같은 집단 소속 2명 일치 → verified."""

from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import api_error
from app.models import Equivalent, Group, Sense, SlangTerm, TermVote, User
from app.schemas import CandidateOut, EquivalentOut, VoteCounts
from app.services import group_service, jobs, level_service

AGREE = 2


async def _out(
    db: AsyncSession, sense: Sense, term: SlangTerm, group: Group, voter: User, by_id: dict[int, Group]
) -> CandidateOut:
    votes = dict(
        (
            await db.execute(
                select(TermVote.vote, func.count()).where(TermVote.sense_id == sense.id).group_by(TermVote.vote)
            )
        ).all()
    )
    mine = await db.get(TermVote, (sense.id, voter.id))
    eqs = list((await db.execute(select(Equivalent).where(Equivalent.sense_id == sense.id))).scalars())
    return CandidateOut(
        sense_id=sense.id,
        term_id=term.id,
        term=term.surface,
        group=group.code,
        meaning=sense.meaning,
        equivalents=[
            EquivalentOut(group=by_id[e.target_group_id].code, phrase=e.phrase)
            for e in eqs
            if e.target_group_id in by_id
        ],
        votes=VoteCounts(**{k: int(votes.get(k, 0)) for k in ("use", "different", "unknown")}),
        my_vote=mine.vote if mine else None,
    )


async def _verifier_group_ids(db: AsyncSession, user: User) -> set[int]:
    """검증할 수 있는 집단: 그 집단 인증(퀴즈 통과·채택) 회원이거나 팀 계정 (7.3 '해당 집단 소속').

    스스로 고르는 my_groups만으로는 소속을 증명할 수 없어서 인증을 요구한다 (QA2-1ⓐ).
    """
    if user.is_team:
        return {g.id for g in await group_service.list_groups(db)}
    return await level_service.certified_groups(db, user.id)


async def candidates(db: AsyncSession, user: User) -> list[CandidateOut]:
    """내가 인증된 집단의 후보만."""
    by_id = {g.id: g for g in await group_service.list_groups(db)}
    allowed = await _verifier_group_ids(db, user)
    rows = (
        await db.execute(
            select(Sense, SlangTerm)
            .join(SlangTerm, SlangTerm.id == Sense.term_id)
            .where(SlangTerm.status == "ai_candidate", Sense.group_id.in_(allowed or {0}))
            .order_by(Sense.evidence_count.desc(), Sense.id)
            .limit(50)
        )
    ).all()
    return [await _out(db, s, t, by_id[s.group_id], user, by_id) for s, t in rows]


def _norm_eq(p: str | None) -> str:
    return " ".join((p or "").split())


async def vote(
    db: AsyncSession, user: User, sense_id: int, v: str, equivalent: str | None
) -> tuple[CandidateOut, int | None]:
    """투표. (결과, 새로 만든 임베딩 작업 id) — 작업은 라우터가 BackgroundTasks로 돌린다."""
    sense = (await db.execute(select(Sense).where(Sense.id == sense_id).with_for_update())).scalar_one_or_none()
    if sense is None:
        raise api_error(404, "NOT_FOUND", "후보를 찾을 수 없어요")
    term = await db.get(SlangTerm, sense.term_id)
    group = await db.get(Group, sense.group_id)
    assert term is not None and group is not None
    if group.id not in await _verifier_group_ids(db, user):
        raise api_error(
            403, "FORBIDDEN", f"{group.label} 인증 회원만 검증할 수 있어요", "마이페이지에서 인증 퀴즈를 풀어 주세요"
        )
    if term.status != "ai_candidate":
        raise api_error(409, "ALREADY_DECIDED", "이미 처리된 후보예요")
    eq_text = _norm_eq(equivalent)[:200] or None if v == "use" else None
    row = await db.get(TermVote, (sense.id, user.id))
    if row is None:
        db.add(TermVote(sense_id=sense.id, voter_id=user.id, vote=v, equivalent=eq_text))
    else:
        row.vote, row.equivalent = v, eq_text
    await db.flush()
    votes = list((await db.execute(select(TermVote).where(TermVote.sense_id == sense.id))).scalars())
    use = [x for x in votes if x.vote == "use"]
    different = [x for x in votes if x.vote == "different"]
    job_id: int | None = None
    if len(use) >= AGREE:
        # 등가 표현 수정은 2명 이상이 같은 문구를 냈을 때만 반영 (한 사람이 덮어쓰지 못하게, QA2-1ⓑ)
        proposals: dict[str, int] = {}
        for x in use:
            if x.equivalent:
                proposals[x.equivalent] = proposals.get(x.equivalent, 0) + 1
        agreed = next((p for p, n in sorted(proposals.items(), key=lambda kv: -kv[1]) if n >= AGREE), None)
        if agreed:
            eq = (
                (await db.execute(select(Equivalent).where(Equivalent.sense_id == sense.id).order_by(Equivalent.id)))
                .scalars()
                .first()
            )
            if eq:
                eq.phrase = agreed
        term.status = "verified"
        sense.verified_by, sense.verified_at = user.id, datetime.now(UTC)
        job_id = (await jobs.enqueue(db, "embed", {"term_id": term.id}, None)).id
    elif len(different) >= AGREE:
        term.status = "deprecated"  # 삭제하지 않고 deprecated (4장)
    await db.commit()
    by_id = {g.id: g for g in await group_service.list_groups(db)}
    return await _out(db, sense, term, group, user, by_id), job_id
