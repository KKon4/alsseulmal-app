from fastapi import APIRouter, BackgroundTasks, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth_deps import current_user
from app.db import get_db
from app.models import User
from app.schemas import CandidateOut, Envelope, VoteIn
from app.services import jobs, verify_service

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/candidates")
async def candidates(
    user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
) -> Envelope[list[CandidateOut]]:
    return Envelope(data=await verify_service.candidates(db, user))


@router.post("/candidates/{sense_id}/vote")
async def vote(
    sense_id: int,
    body: VoteIn,
    background: BackgroundTasks,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
) -> Envelope[CandidateOut]:
    out, job_id = await verify_service.vote(db, user, sense_id, body.vote, body.equivalent)
    if job_id:
        background.add_task(jobs.run, job_id)  # verified → 임베딩 (RAG에 바로 반영)
    return Envelope(data=out)
