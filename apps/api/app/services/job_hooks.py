"""작업 최종 실패 시 후처리 (알림·파일 정리)."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Job
from app.services import notify_service


async def on_failed(db: AsyncSession, job: Job) -> None:
    if job.kind == "transcribe":
        from app.services.stt_jobs import UPLOAD_DIR

        (UPLOAD_DIR / f"{job.id}{job.payload.get('ext', '.m4a')}").unlink(missing_ok=True)
        if job.user_id:
            await notify_service.notify(
                db, job.user_id, "transcribed", "녹음 전사에 실패했어요. 다시 올려 주세요", {"job_id": job.id}
            )
