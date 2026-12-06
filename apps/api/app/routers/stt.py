from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth_deps import current_user
from app.db import get_db
from app.errors import api_error
from app.models import Job, User
from app.schemas import Envelope, JobOut, JobRef
from app.services import jobs, stt_jobs
from app.settings import get_settings

router = APIRouter(tags=["stt"])


@router.post("/stt/upload", status_code=202)
async def upload(
    background: BackgroundTasks,
    audio: UploadFile = File(...),
    lang: str = Form(default="ko", max_length=8),  # 전사 언어 (ko·en·zh·vi·ja) — 다국어 음성 입력
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
) -> Envelope[JobRef]:
    data = await audio.read(get_settings().STT_MAX_BYTES + 1)
    job = await stt_jobs.accept_upload(db, user, data, audio.filename or "audio.m4a", lang)
    background.add_task(jobs.run, job.id)
    return Envelope(data=JobRef(job_id=job.id))


@router.get("/jobs/{job_id}")
async def get_job(
    job_id: int, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
) -> Envelope[JobOut]:
    job = await db.get(Job, job_id)
    if job is None or job.user_id != user.id:
        raise api_error(404, "NOT_FOUND", "작업을 찾을 수 없어요")
    out = JobOut(id=job.id, kind=job.kind, status=job.status, result=job.result, error=job.error)  # type: ignore[arg-type]
    if job.kind == "transcribe" and job.status == "done" and (job.result or {}).get("text") is not None:
        # 전사문은 원문(말)이다 — 주인에게 한 번 건넨 뒤 지운다 ('원문은 input_text에만', QA2 질문 1)
        job.result = {"delivered": True}
        await db.commit()
    return Envelope(data=out)
