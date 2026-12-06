from typing import Literal, cast

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.schemas import Envelope, GroupOut
from app.services import group_service

router = APIRouter()

Axis = Literal["gen", "org", "lang"]


@router.get("/groups")
async def groups(db: AsyncSession = Depends(get_db)) -> Envelope[list[GroupOut]]:
    gs = await group_service.list_groups(db)
    return Envelope(data=[GroupOut(id=g.id, axis=cast(Axis, g.axis), code=g.code, label=g.label) for g in gs])
