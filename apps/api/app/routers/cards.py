from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth_deps import current_user
from app.db import get_db
from app.errors import api_error
from app.models import User
from app.schemas import Envelope, ReviewIn, ReviewOut, TodayOut
from app.services import card_service

router = APIRouter(tags=["cards"])


@router.get("/cards/today")
async def today(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> Envelope[TodayOut]:
    return Envelope(data=await card_service.today(db, user))


@router.post("/cards/{card_id}/review")
async def review(
    card_id: int, body: ReviewIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
) -> Envelope[ReviewOut]:
    try:
        return Envelope(data=await card_service.review(db, user, card_id, body.correct))
    except card_service.NotFound as e:
        raise api_error(404, "NOT_FOUND", str(e)) from e
