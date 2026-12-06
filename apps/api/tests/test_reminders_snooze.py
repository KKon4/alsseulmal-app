"""학습 알림 스누즈·기기 알림 설정 (역공학 과제 — Todoist 리마인더의 30분 뒤·내일 09:00 스누즈, benchmark/todoist)."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from app.db import get_sessionmaker
from app.services.reminders import send_learn_reminders

KST = ZoneInfo("Asia/Seoul")


async def test_snooze_defers_then_sends_once_more_and_clears(client):
    await client.patch("/api/me/settings", json={"notify": {"learn_time": "07:00"}})
    await client.get("/api/cards/today")  # 시드 카드 복사 → 오늘 볼 카드 있음
    at = datetime(2030, 1, 2, 7, 0, tzinfo=KST)
    async with get_sessionmaker()() as db:
        assert await send_learn_reminders(db, at) >= 1
    # 알림의 '30분 뒤' 액션 = 스누즈 시각 저장
    until = (at + timedelta(minutes=30)).astimezone(UTC).isoformat().replace("+00:00", "Z")
    r = await client.patch("/api/me/settings", json={"notify": {"snooze_until": until}})
    assert r.status_code == 200 and r.json()["data"]["notify"]["snooze_until"] == until
    assert r.json()["data"]["notify"]["os"] is False
    async with get_sessionmaker()() as db:
        assert await send_learn_reminders(db, at + timedelta(minutes=10)) == 0  # 스누즈 중
        assert await send_learn_reminders(db, at + timedelta(minutes=31)) == 1  # 지나면 한 번 더
        assert await send_learn_reminders(db, at + timedelta(minutes=40)) == 0  # 두 번은 아님
    me = (await client.get("/api/me")).json()["data"]
    assert me["notify"]["snooze_until"] is None  # 보낸 뒤 스누즈 해제
    notes = (await client.get("/api/notifications")).json()["data"]
    learn = [n for n in notes if n["kind"] == "learn"]
    assert len(learn) == 2 and all(isinstance(n["ref"].get("due"), int) and n["ref"]["due"] >= 1 for n in learn)
    # 기기 알림 토글 · 스누즈 해제("")
    r = await client.patch("/api/me/settings", json={"notify": {"os": True, "snooze_until": ""}})
    assert r.json()["data"]["notify"]["os"] is True and not r.json()["data"]["notify"]["snooze_until"]
    r = await client.patch("/api/me/settings", json={"notify": {"snooze_until": "x" * 41}})
    assert r.status_code == 422
    # 뒤에 도는 테스트(test_v2_misc 의 하루 한 번 검사)가 이 사용자 때문에 흔들리지 않게 학습 알림을 끈다
    await client.patch("/api/me/settings", json={"notify": {"learn": False}})
