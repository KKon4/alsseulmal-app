"""녹음 파일 전사 (6.3, CR-4): 업로드 → jobs → 워커(재시도 2, 백오프 5초) → 전사문 → 파일 즉시 삭제 → 알림."""

import asyncio
import json
import os
import subprocess
import tempfile
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import api_error
from app.models import Job, User
from app.services import budget, jobs, notify_service, stt_service
from app.settings import get_settings

UPLOAD_DIR = Path(tempfile.gettempdir()) / "alss-uploads"
ALLOWED = {".m4a", ".mp3", ".wav", ".webm", ".ogg", ".aac", ".mp4"}


def _duration_s(path: Path) -> float | None:
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
            capture_output=True,
            text=True,
            timeout=20,
        )
        return float(json.loads(r.stdout)["format"]["duration"])
    except Exception:
        return None


async def accept_upload(db: AsyncSession, user: User, data: bytes, filename: str, lang: str = "ko") -> Job:
    s = get_settings()
    if s.STT_PROVIDER == "none":
        raise api_error(
            501, "STT_UNSUPPORTED", "이 서버는 녹음 파일 전사를 지원하지 않아요", "타이핑으로 입력해 주세요"
        )
    if s.STT_PROVIDER == "openai" and await budget.exceeded(db):
        raise api_error(
            403,
            "BUDGET_EXCEEDED",
            "이번 달 사용량을 다 써서 녹음 전사를 쉬어요",
            "타이핑이나 실시간 음성으로 입력해 주세요",
        )
    ext = os.path.splitext(filename or "")[1].lower()
    if ext not in ALLOWED:
        raise api_error(400, "VALIDATION_ERROR", "m4a·mp3·wav 파일만 올릴 수 있어요", "audio")
    if len(data) > s.STT_MAX_BYTES:
        raise api_error(413, "VALIDATION_ERROR", "파일이 너무 커요 (20MB 이하)", "audio")
    if not data:
        raise api_error(400, "VALIDATION_ERROR", "빈 파일이에요", "audio")
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    lang = lang if lang in stt_service.STT_LANGS else "ko"  # 다국어 음성 입력 (ADR-015)
    job = await jobs.enqueue(
        db, "transcribe", {"filename": Path(filename).name[:80], "ext": ext, "lang": lang}, user.id
    )
    path = UPLOAD_DIR / f"{job.id}{ext}"
    path.write_bytes(data)
    dur = await asyncio.to_thread(_duration_s, path)
    if dur is None:
        path.unlink(missing_ok=True)
        await db.rollback()
        raise api_error(400, "VALIDATION_ERROR", "오디오 파일을 읽을 수 없어요", "audio")
    if dur > s.AUDIO_MAX_SECONDS:
        path.unlink(missing_ok=True)
        await db.rollback()
        raise api_error(413, "AUDIO_TOO_LONG", "10분 이내 파일만 전사할 수 있어요", f"{int(dur)}초")
    job.payload = {**job.payload, "seconds": round(dur, 1)}
    await db.commit()
    return job


@jobs.register("transcribe", retries=2, backoff_s=5.0)
async def _transcribe_job(db: AsyncSession, job: Job) -> dict:
    path = UPLOAD_DIR / f"{job.id}{job.payload.get('ext', '.m4a')}"
    if not path.exists():
        raise FileNotFoundError("업로드 파일이 없어요")
    text = await stt_service.transcribe(path.read_bytes(), path.name, str(job.payload.get("lang") or "ko"))
    path.unlink(missing_ok=True)  # 전사 후 즉시 삭제
    if get_settings().STT_PROVIDER == "openai":
        minutes = float(job.payload.get("seconds", 0)) / 60
        await budget.record_krw(db, minutes * get_settings().STT_PRICE_PER_MIN_KRW)
    if job.user_id:
        await notify_service.notify(
            db,
            job.user_id,
            "transcribed",
            f"녹음 전사가 끝났어요 — {job.payload.get('filename', '')}",
            {"job_id": job.id},
        )
    return {"text": text}
