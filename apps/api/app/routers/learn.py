"""학습 홈·코스·세션 (ADR-012): GET /learn/home, POST /learn/session, GET /learn/course/{code}, POST /learn/used."""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth_deps import current_user
from app.db import get_db
from app.errors import api_error
from app.models import User
from app.schemas import CourseDetail, Envelope, LearnHome, SessionIn, SessionOut, UsedIn, UsedOut
from app.services import course_service

router = APIRouter(tags=["learn"])


@router.get("/learn/home")
async def home(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> Envelope[LearnHome]:
    return Envelope(data=await course_service.home(db, user))


@router.post("/learn/session")
async def session(
    body: SessionIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
) -> Envelope[SessionOut]:
    try:
        return Envelope(data=await course_service.session(db, user, body.mode, body.course, body.size))
    except course_service.NotFound as e:
        raise api_error(404, "NOT_FOUND", str(e)) from e
    except course_service.Locked as e:
        raise api_error(403, "EXAM_LOCKED", str(e)) from e


@router.get("/learn/course/{code}")
async def course(
    code: str, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
) -> Envelope[CourseDetail]:
    try:
        return Envelope(data=await course_service.course_detail(db, user, code[:24]))
    except course_service.NotFound as e:
        raise api_error(404, "NOT_FOUND", str(e)) from e


@router.post("/learn/used")
async def used(
    body: UsedIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
) -> Envelope[UsedOut]:
    try:
        return Envelope(data=await course_service.used(db, user, body.term_id))
    except course_service.NotFound as e:
        raise api_error(404, "NOT_FOUND", str(e)) from e
