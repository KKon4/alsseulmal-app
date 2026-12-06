from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.llm import LLM, get_llm
from app.auth_deps import current_user
from app.db import get_db
from app.models import User
from app.schemas import (
    AdoptOut,
    AnswerIn,
    AnswerOut,
    Envelope,
    OkOut,
    QuestionIn,
    QuestionListItem,
    QuestionOut,
    ReportIn,
)
from app.services import community_service, jobs

router = APIRouter(prefix="/community", tags=["community"])


@router.post("/questions", status_code=201)
async def ask(
    body: QuestionIn,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
    llm: LLM = Depends(get_llm),
) -> Envelope[QuestionOut]:
    return Envelope(data=await community_service.create_question(db, user, body.text, body.target_group_id, llm=llm))


@router.get("/questions")
async def questions(
    scope: Literal["mine", "inbox", "open"] = Query(default="mine"),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
) -> Envelope[list[QuestionListItem]]:
    return Envelope(data=await community_service.list_questions(db, user, scope))


@router.get("/questions/{qid}")
async def question(
    qid: int, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
) -> Envelope[QuestionOut]:
    return Envelope(data=await community_service.get_question(db, user, qid))


@router.post("/questions/{qid}/answers", status_code=201)
async def answer(
    qid: int, body: AnswerIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
) -> Envelope[AnswerOut]:
    return Envelope(data=await community_service.post_answer(db, user, qid, body.text))


@router.post("/answers/{aid}/adopt")
async def adopt(
    aid: int, background: BackgroundTasks, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
) -> Envelope[AdoptOut]:
    out, job_id = await community_service.adopt(db, user, aid)
    if job_id:
        background.add_task(jobs.run, job_id)  # 채택된 말 → 임베딩 → 다음 번역 RAG에 반영 (CR-13)
    return Envelope(data=out)


@router.post("/answers/{aid}/report")
async def report(
    aid: int, body: ReportIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
) -> Envelope[OkOut]:
    await community_service.report(db, user, aid, body.reason)
    return Envelope(data=OkOut())
