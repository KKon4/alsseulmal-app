"""앱 내 알림 (IR-4: Web Push 미지원 시 대체). 사용자 알림 설정(notify)을 따른다."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Notification, User

# 알림 종류 → users.notify 키
PREF = {
    "transcribed": "transcribe",
    "answer": "answer",
    "routed": "answer",
    "adopted": "answer",
    "learn": "learn",
    "deadline": "deadline",  # 기한 알림 (ADR-015)
    "season": "season",  # 시즌 알림 — 사업주 B
}


async def notify(db: AsyncSession, user_id: int, kind: str, body: str, ref: dict | None = None) -> Notification | None:
    user = await db.get(User, user_id)
    if user is None:
        return None
    pref = PREF.get(kind)
    if pref and not (user.notify or {}).get(pref, True):
        return None
    n = Notification(user_id=user_id, kind=kind, body=body[:300], ref=ref or {})
    db.add(n)
    return n
