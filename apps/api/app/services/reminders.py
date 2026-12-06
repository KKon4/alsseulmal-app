"""알림 루프: 기한 알림(R3, ADR-015) · 시즌 알림(사업주 B) · 학습 리마인드(옵션 모듈 O1).

API 프로세스 안의 1분 루프가 부른다(main.lifespan). 워커를 따로 두면(Celery beat) 같은 함수를 쓴다.
세 알림 모두 같은 규칙을 쓴다 (Todoist 역공학, ADR-014): 알림 시각을 지나면 한 번, 스누즈가 걸리면 그 시각까지
보류했다가 한 번 더 보내고 스누즈를 지운다. 스누즈 상태의 주인은 서버다.
"""

import asyncio
import json
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_sessionmaker
from app.docs import season
from app.models import Card, Deadline, Notification, User
from app.services import deadline_service, jobs, notify_service, srs
from app.settings import get_settings

log = logging.getLogger("alss.reminders")


def _parse_iso(v: object) -> datetime | None:
    """스누즈 시각(ISO 8601, 화면은 toISOString → 'Z'). 비었거나 못 읽으면 None."""
    if not isinstance(v, str) or not v.strip():
        return None
    try:
        d = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=UTC)


async def send_learn_reminders(db: AsyncSession, now: datetime | None = None) -> int:
    """학습 시간이 지난 사용자에게 하루 한 번. 스누즈(notify.snooze_until)가 걸려 있으면 그 시각까지 보류했다가
    한 번 더 보내고 스누즈를 지운다 (역공학 과제 — Todoist 리마인더의 스누즈, benchmark/todoist)."""
    now = now or datetime.now(UTC)
    local = now.astimezone(srs.KST)
    hhmm = local.strftime("%H:%M")
    day = local.date().isoformat()
    users = (
        await db.execute(select(User).where(User.is_team.is_(False), User.notify["learn"].as_boolean().is_(True)))
    ).scalars()
    sent = 0
    for u in users:
        notify = dict(u.notify or {})
        snooze = _parse_iso(notify.get("snooze_until"))
        if snooze is not None:
            if snooze > now:
                continue  # 스누즈 중
            slot = str(notify.get("snooze_until"))  # 스누즈가 지난 시각 = 한 번 더 보낼 자리
        else:
            # 정확히 그 분이 아니어도 그 시각을 지났고 오늘 아직 안 보냈으면 보낸다 (루프가 늦어도 빠지지 않게)
            if (notify.get("learn_time") or "09:00") > hhmm:
                continue
            slot = day
        same_slot = Notification.ref["slot"].as_string() == slot
        if slot == day:  # 예전 형식(slot 없이 date만)도 오늘 보낸 것으로 친다
            same_slot = or_(same_slot, Notification.ref["date"].as_string() == day)
        already = (
            await db.execute(
                select(func.count())
                .select_from(Notification)
                .where(Notification.user_id == u.id, Notification.kind == "learn", same_slot)
            )
        ).scalar()
        if already:
            if snooze is not None:
                u.notify = {**notify, "snooze_until": None}
            continue
        due = (
            await db.execute(
                select(func.count())
                .select_from(Card)
                .where(Card.user_id == u.id, Card.due_at <= now + timedelta(hours=1))
            )
        ).scalar() or 0
        if snooze is not None:
            u.notify = {**notify, "snooze_until": None}  # 지난 스누즈는 보내든 말든 지운다
        if not due:
            continue
        await notify_service.notify(
            db,
            u.id,
            "learn",
            f"오늘의 학습 카드 {due}장이 기다리고 있어요",
            {"date": day, "slot": slot, "due": int(due)},
        )
        sent += 1
    await db.commit()
    if sent:
        log.info(json.dumps({"event": "reminders", "sent": sent}))
    return sent


def _stages(spec: str) -> list[int]:
    return sorted({int(x) for x in spec.split(",") if x.strip().lstrip("-").isdigit()}, reverse=True)


def stage_of(days: int, stages: list[int]) -> int | None:
    """남은 날 → 알림 단계. D-7·D-3·D-1·D-day 중 '지금 속한 칸'(루프가 하루 쉬어도 빠지지 않게).

    지난 기한은 -1(한 번만), 7일 넘게 지나면 더 알리지 않는다."""
    if days < 0:
        return -1 if days >= -7 else None
    fits = [s for s in stages if days <= s]
    return min(fits) if fits else None


async def _sent(db: AsyncSession, user_id: int, kind: str, slot: str) -> bool:
    n = (
        await db.execute(
            select(func.count())
            .select_from(Notification)
            .where(
                Notification.user_id == user_id, Notification.kind == kind, Notification.ref["slot"].as_string() == slot
            )
        )
    ).scalar()
    return bool(n)


async def send_deadline_reminders(db: AsyncSession, now: datetime | None = None) -> int:
    """처리하지 않은 기한을 D-7·D-3·D-1·D-day(그리고 지난 뒤 한 번)에 알린다. 기한별 스누즈는 보류 → 재발송 → 해제."""
    now = now or datetime.now(UTC)
    local = now.astimezone(srs.KST)
    hhmm, today = local.strftime("%H:%M"), local.date()
    stages = _stages(get_settings().DEADLINE_STAGES)
    rows = (
        await db.execute(
            select(Deadline, User)
            .join(User, User.id == Deadline.user_id)
            .where(Deadline.done_at.is_(None), Deadline.remind.is_(True), User.is_team.is_(False))
            .order_by(Deadline.due_date, Deadline.id)
        )
    ).all()
    sent = 0
    for d, u in rows:
        notify = u.notify or {}
        if notify.get("deadline", True) is False:
            continue
        days = (d.due_date - today).days
        if d.snooze_until is not None:
            if d.snooze_until > now:
                continue  # 스누즈 중
            slot = f"{d.id}:s:{d.snooze_until.isoformat()}"  # 스누즈가 지난 자리 = 한 번 더
            d.snooze_until = None
        else:
            if str(notify.get("deadline_time") or "09:00") > hhmm:
                continue
            stage = stage_of(days, stages)
            if stage is None:
                continue
            slot = f"{d.id}:{d.due_date.isoformat()}:{stage}"
        if await _sent(db, u.id, "deadline", slot):
            continue
        title, detail = deadline_service.alert_text(d, today)
        await notify_service.notify(
            db,
            u.id,
            "deadline",
            title,
            {
                "slot": slot,
                "deadline_id": d.id,
                "due": d.due_date.isoformat(),
                "d": days,
                "detail": detail,
                "provenance": d.provenance,
                "expert": d.expert,
            },
        )
        sent += 1
    await db.commit()
    if sent:
        log.info(json.dumps({"event": "reminders", "kind": "deadline", "sent": sent}))
    return sent


async def send_season_reminders(db: AsyncSession, now: datetime | None = None) -> int:
    """사업주(B)에게 신고·납부 시즌을 미리 알린다 (BMC 고객 관계 '시즌 알림').

    내 기한에 넣은 일정은 기한 알림이 맡는다."""
    now = now or datetime.now(UTC)
    local = now.astimezone(srs.KST)
    hhmm, today = local.strftime("%H:%M"), local.date()
    stages = _stages(get_settings().SEASON_STAGES)
    if not stages:
        return 0
    items = season.upcoming(today, max(stages))
    if not items:
        return 0
    users = (await db.execute(select(User).where(User.segment == "B", User.is_team.is_(False)))).scalars()
    sent = 0
    for u in users:
        notify = u.notify or {}
        if notify.get("season", True) is False or str(notify.get("deadline_time") or "09:00") > hhmm:
            continue
        added = set(
            (
                await db.execute(select(Deadline.code).where(Deadline.user_id == u.id, Deadline.provenance == "season"))
            ).scalars()
        )
        for it in items:
            days = (it.due - today).days
            mine = stages if it.season else [min(stages)]  # 매월 일정은 가장 가까운 단계 한 번만
            stage = stage_of(days, mine)
            if stage is None or stage < 0 or it.code in added:
                continue
            slot = f"{it.code}:{stage}"
            if await _sent(db, u.id, "season", slot):
                continue
            head = season.label(today, [it]) or "이번 달 일정"
            await notify_service.notify(
                db,
                u.id,
                "season",
                f"{head}: {it.title} {deadline_service.dlabel(days)} · {it.due.month}/{it.due.day}까지",
                {
                    "slot": slot,
                    "season": it.code,
                    "due": it.due.isoformat(),
                    "d": days,
                    "detail": f"{it.place} · 일반 일정 — 확인 필요",
                },
            )
            sent += 1
    await db.commit()
    if sent:
        log.info(json.dumps({"event": "reminders", "kind": "season", "sent": sent}))
    return sent


async def loop(stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            async with get_sessionmaker()() as db:
                await send_deadline_reminders(db)
                await send_season_reminders(db)
                await send_learn_reminders(db)
                await jobs.housekeeping(db)
        except Exception as e:  # noqa: BLE001 — 알림 실패가 API를 멈추면 안 된다
            log.warning(json.dumps({"event": "reminders", "ok": False, "err": type(e).__name__}))
        try:
            await asyncio.wait_for(stop.wait(), timeout=60)
        except TimeoutError:
            pass
