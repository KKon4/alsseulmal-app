from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth_deps import current_user
from app.db import get_db
from app.errors import api_error
from app.models import Notification, User
from app.schemas import Envelope, GroupsIn, MeOut, NotificationOut, OkOut, QuizIn, QuizOut, QuizResult, SettingsIn
from app.services import me_service

router = APIRouter(tags=["me"])


@router.get("/me")
async def me(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> Envelope[MeOut]:
    return Envelope(data=await me_service.me_out(db, user))


@router.put("/me/groups")
async def put_groups(
    body: GroupsIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
) -> Envelope[MeOut]:
    await me_service.set_groups(db, user, body.my, body.target)
    return Envelope(data=await me_service.me_out(db, user))


@router.patch("/me/settings")
async def patch_settings(
    body: SettingsIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
) -> Envelope[MeOut]:
    notify = body.notify.model_dump(exclude_none=True) if body.notify else None
    await me_service.update_settings(
        db, user, body.save_original, notify, body.nickname, body.segment, body.doc_lang, body.doc_level
    )
    return Envelope(data=await me_service.me_out(db, user))


@router.get("/me/quiz")
async def get_quiz(
    group: str = Query(max_length=40), user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
) -> Envelope[QuizOut]:
    return Envelope(data=await me_service.quiz(db, user, group))


@router.post("/me/quiz")
async def post_quiz(
    body: QuizIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
) -> Envelope[QuizResult]:
    return Envelope(
        data=await me_service.grade_quiz(
            db, user, body.group, body.quiz_token, [(a.id, a.choice) for a in body.answers]
        )
    )


@router.get("/notifications")
async def notifications(
    user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
) -> Envelope[list[NotificationOut]]:
    rows = (
        await db.execute(
            select(Notification).where(Notification.user_id == user.id).order_by(Notification.id.desc()).limit(50)
        )
    ).scalars()
    return Envelope(
        data=[
            NotificationOut(
                id=n.id, kind=n.kind, body=n.body, ref=n.ref or {}, read=n.read_at is not None, created_at=n.created_at
            )
            for n in rows
        ]
    )


@router.post("/notifications/{nid}/read")
async def read(nid: int, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> Envelope[OkOut]:
    from sqlalchemy import func

    n = await db.get(Notification, nid)
    if n is None or n.user_id != user.id:
        raise api_error(404, "NOT_FOUND", "알림을 찾을 수 없어요")
    if n.read_at is None:
        n.read_at = func.now()
        await db.commit()
    return Envelope(data=OkOut())
