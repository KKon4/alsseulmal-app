from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth_deps import current_user
from app.db import get_db
from app.models import User
from app.schemas import Envelope, TermDetail, TermOut
from app.services import dict_service

router = APIRouter(tags=["dict"])


@router.get("/dict")
async def dictionary(
    q: str = Query(default="", max_length=60),
    group: str = Query(default="", max_length=40),
    safe: bool = Query(default=True, description="수위 높은 표현 가리기"),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
) -> Envelope[list[TermOut]]:
    return Envelope(data=[TermOut(**r) for r in await dict_service.list_terms(db, user, q, group, safe=safe)])


@router.get("/dict/{term_id}")
async def detail(
    term_id: int,
    safe: bool = Query(default=True, description="수위 높은 예문 가리기"),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
) -> Envelope[TermDetail]:
    return Envelope(data=await dict_service.detail(db, user, term_id, safe=safe))
