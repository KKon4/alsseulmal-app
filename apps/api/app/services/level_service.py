"""레벨 (CR-12, 6.5-5, ADR-003). 레벨 = 집단별 level_events 합산 → settings의 경계값. Lv1은 인증 퀴즈 통과 이후만."""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Group, LevelEvent, Setting, User

DEFAULTS: dict[str, Any] = {
    "level_bounds": [0, 30, 100, 300, 800],  # Lv1~Lv5 하한 점수 (TBD-3 확정 전 명세 예시값)
    "reward_per_adopt": 10,  # 채택 시 답변자 레벨 점수 (+보상 포인트 표시)
    "report_penalty": -20,
    "report_suspend_threshold": 3,
    "suspend_days": 30,
    "quiz_pass": 4,
    "quiz_size": 5,
}


async def setting(db: AsyncSession, key: str) -> Any:
    row = await db.get(Setting, key)
    return row.value if row is not None else DEFAULTS[key]


def level_for(points: int, bounds: list[int], certified: bool) -> int:
    if not certified:
        return 0
    lv = 1
    for i, b in enumerate(bounds):
        if points >= b:
            lv = i + 1
    return max(1, min(5, lv))


async def points_by_group(db: AsyncSession, user_id: int) -> dict[int, int]:
    rows = await db.execute(
        select(LevelEvent.group_id, func.coalesce(func.sum(LevelEvent.delta), 0))
        .where(LevelEvent.user_id == user_id)
        .group_by(LevelEvent.group_id)
    )
    return {gid: int(p) for gid, p in rows.all()}


async def certified_groups(db: AsyncSession, user_id: int) -> set[int]:
    rows = await db.execute(
        select(LevelEvent.group_id).where(LevelEvent.user_id == user_id, LevelEvent.reason == "certified").distinct()
    )
    return {gid for (gid,) in rows.all()}


async def level_of(db: AsyncSession, user: User, group: Group) -> int:
    if user.is_team:
        return max(
            1, level_for((await points_by_group(db, user.id)).get(group.id, 0), await setting(db, "level_bounds"), True)
        )
    certs = await certified_groups(db, user.id)
    pts = (await points_by_group(db, user.id)).get(group.id, 0)
    return level_for(pts, await setting(db, "level_bounds"), group.id in certs)


def suspended(user: User, group_code: str) -> bool:
    until = (user.suspended_until or {}).get(group_code)
    if not until:
        return False
    return datetime.fromisoformat(until) > datetime.now(UTC)


async def add_event(db: AsyncSession, user_id: int, group_id: int, delta: int, reason: str, ref_id: int | None) -> None:
    db.add(LevelEvent(user_id=user_id, group_id=group_id, delta=delta, reason=reason, ref_id=ref_id))
