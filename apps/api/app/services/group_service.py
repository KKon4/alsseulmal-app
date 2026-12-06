"""집단 조회. 집단 정의는 데이터(groups 테이블)이고 코드에 하드코딩하지 않는다 (ER-2)."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Group


async def list_groups(db: AsyncSession) -> list[Group]:
    return list((await db.execute(select(Group).order_by(Group.sort, Group.id))).scalars())


async def by_code(db: AsyncSession) -> dict[str, Group]:
    return {g.code: g for g in await list_groups(db)}


def short_label(label: str) -> str:
    """'50대+' → '50대' (문구 '50대 말로'용)."""
    return label.rstrip("+")


def profile(groups: dict[str, Group], codes: list[str]) -> tuple[str, str]:
    """프롬프트 [집단 프로필] 한 줄: (라벨들, 말투 설명들)."""
    gs = [groups[c] for c in codes if c in groups]
    labels = ", ".join(g.label for g in gs)
    styles = " / ".join(f"{g.label}: {g.style}" for g in gs if g.style) or "정보 없음"
    return labels, styles
