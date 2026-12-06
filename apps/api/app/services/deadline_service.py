"""기한 카드 (R3, ADR-015): 홈(띠·다음 3건·완료·시즌), 완료·스누즈·확인·날짜 수정·기준일 재계산, 알림 문구.

스누즈 상태의 주인은 서버다(deadlines.snooze_until) — 알림의 '30분 뒤 / 내일 09:00'은 이 값만 바꾸고,
보류했다가 한 번 더 보내는 일은 services/reminders.py 가 한다 (Todoist 역공학에서 가져온 규칙, ADR-014).
"""

from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.docs import deadlines as dl_rules
from app.docs import engine, season
from app.docs import text as T
from app.errors import api_error
from app.models import Deadline, Document, User
from app.schemas import AlertPreview, AnchorOut, BandOut, DeadlineHome, DeadlineOut, DeadlinePatch, SeasonOut
from app.services import srs

WINDOW = {"A": 7, "B": 30}  # 띠·배지가 세는 범위: 임차인은 이번 주(7일), 사업주는 이번 달(30일)
NEXT_N = 3  # 위에 보여 주는 다음 기한 수


def today_kst(now: datetime | None = None) -> date:
    return (now or datetime.now(UTC)).astimezone(srs.KST).date()


def dlabel(days: int) -> str:
    return "D-day" if days == 0 else f"D-{days}" if days > 0 else f"D+{-days}"


def to_out(d: Deadline, today: date, doc: Document | None = None, quote: str | None = None) -> DeadlineOut:
    days = (d.due_date - today).days
    a = d.anchor or None
    return DeadlineOut(
        id=d.id,
        document_id=d.document_id,
        doc_title=doc.title if doc else None,
        code=d.code,
        title=d.title,
        due_date=d.due_date,
        dday=days,
        dlabel=dlabel(days),
        place=d.place,
        note=d.note,
        basis=d.basis,
        provenance=d.provenance,  # type: ignore[arg-type]
        expert=d.expert,
        confidence=d.confidence,
        conf_label=engine.conf_label(d.confidence),  # type: ignore[arg-type]
        quote=quote if quote is not None else d.quote,
        hl=[list(x) for x in (d.hl or [])],
        anchor=AnchorOut(key=a["key"], label=a.get("label", ""), date=a["date"]) if a and a.get("date") else None,
        verified=d.verified_at is not None,
        done=d.done_at is not None,
        snooze_until=d.snooze_until,
        remind=d.remind,
        sample=bool(doc and doc.sample),
    )


def source_hint(d: Deadline) -> str:
    """알림 본문에 붙는 '이 날짜가 어디서 왔는지' 한마디."""
    if d.provenance == "sourced":
        src = d.basis.replace(" (원문)", "").split(" · ")[0].strip()
        hint = f"{src} 기준" if src else "원문 날짜 기준"
    elif d.provenance == "computed":
        hint = "원문 규칙으로 계산한 날짜 — 확인 필요"
    elif d.provenance == "user":
        hint = "내가 고친 날짜"
    elif d.provenance == "season":
        hint = "일반 일정 — 확인 필요"
    else:
        hint = "일반 규칙으로 계산한 날짜 — 확인 필요"
    return f"{hint} · 전문가 확인 필요" if d.expert else hint


def alert_text(d: Deadline, today: date) -> tuple[str, str]:
    """기기 알림·앱 내 알림·미리보기가 함께 쓰는 문구.

    예: ('전입신고 D-3 · 11/28까지', '주민센터 또는 정부24 · 특약 ③ 기준')"""
    days = (d.due_date - today).days
    when = (
        f"{d.due_date.month}/{d.due_date.day}까지" if days >= 0 else f"{d.due_date.month}/{d.due_date.day}이 지났어요"
    )
    title = f"{d.title} {dlabel(days)} · {when}"
    return title, " · ".join(p for p in (d.place, source_hint(d)) if p)


async def _open(db: AsyncSession, user: User) -> list[tuple[Deadline, Document | None]]:
    rows = (
        await db.execute(
            select(Deadline, Document)
            .outerjoin(Document, Document.id == Deadline.document_id)
            .where(Deadline.user_id == user.id)
            .order_by(Deadline.due_date, Deadline.id)
        )
    ).all()
    return [(d, doc) for d, doc in rows]


def in_window(d: Deadline, today: date, window: int) -> bool:
    return d.done_at is None and (d.due_date - today).days <= window


async def count(db: AsyncSession, user: User, today: date | None = None) -> int:
    """배지 숫자 = 처리할 기한 수 (지난 것 + 창 안의 것, 완료 제외) — 숫자 하나의 의미."""
    today = today or today_kst()
    window = WINDOW.get(user.segment, 7)
    return sum(1 for d, _ in await _open(db, user) if in_window(d, today, window))


async def home(db: AsyncSession, user: User, today: date | None = None) -> DeadlineHome:
    today = today or today_kst()
    seg = user.segment if user.segment in ("A", "B") else "A"
    window = WINDOW[seg]
    rows = await _open(db, user)
    open_rows = [(d, doc) for d, doc in rows if d.done_at is None]
    done_rows = sorted(((d, doc) for d, doc in rows if d.done_at is not None), key=lambda x: x[0].done_at, reverse=True)  # type: ignore[arg-type,return-value]
    n = sum(1 for d, _ in open_rows if in_window(d, today, window))
    notify = user.notify or {}
    alerts_on = notify.get("deadline", True) is not False
    alert_time = str(notify.get("deadline_time") or "09:00")
    season_on = notify.get("season", True) is not False

    items = season.upcoming(today) if seg == "B" else []
    season_label = season.label(today, items) if seg == "B" else None
    added = {d.code for d, _ in rows if d.provenance == "season"}
    nxt = [to_out(d, today, doc) for d, doc in open_rows[:NEXT_N]]
    later = [to_out(d, today, doc) for d, doc in open_rows[NEXT_N:]]
    scope_word = "이번 주" if seg == "A" else "이번 달"
    if seg == "A":
        sub = f"놓치면 되돌리기 어려워요 · {'알림 ' + alert_time if alerts_on else '알림 꺼짐'}"
        latest = next((doc for _, doc in reversed(rows) if doc is not None), None)
        subtitle = " · ".join(p for p in (latest.title if latest else "", f"다음 기한 {len(nxt)}건") if p)
    else:
        sub = f"가산세·과태료 예방 · 시즌 알림 {'켜짐' if season_on else '꺼짐'}"
        # 사람(사업주)이 아니라 읽는 서류의 묶음으로 부른다 — 화면의 고르기와 같은 이름 (유저테스트 2026-11-28)
        subtitle = " · ".join(p for p in ("일·사업", season_label or "", f"다음 기한 {len(nxt)}건") if p)
    band_title = f"{scope_word} 처리할 기한 {n}건" if n else f"{scope_word} 처리할 기한이 없어요"
    preview = None
    if open_rows:
        t, b = alert_text(open_rows[0][0], today)
        preview = AlertPreview(deadline_id=open_rows[0][0].id, title=t, body=b)
    return DeadlineHome(
        segment=seg,
        scope="week" if seg == "A" else "month",
        window_days=window,
        count=n,
        title="기한 카드" if seg == "A" else "기한 달력",
        subtitle=subtitle,
        band=BandOut(n=n, title=band_title, sub=sub),
        next=nxt,
        later=later,
        done=[to_out(d, today, doc) for d, doc in done_rows[:20]],
        season=[
            SeasonOut(
                code=it.code,
                title=it.title,
                due_date=it.due,
                dday=(it.due - today).days,
                dlabel=dlabel((it.due - today).days),
                place=it.place,
                note=it.note,
                basis=it.basis,
                added=it.code in added,
            )
            for it in items
        ],
        season_label=season_label,
        season_tip=season.moving_season(today) if seg == "A" else None,
        alerts_on=alerts_on,
        alert_time=alert_time,
        season_on=season_on,
        preview=preview,
    )


def _parse_iso(v: str) -> datetime | None:
    try:
        d = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=UTC)


async def patch(db: AsyncSession, user: User, deadline_id: int, body: DeadlinePatch) -> DeadlineOut:
    d = await db.get(Deadline, deadline_id)
    if d is None or d.user_id != user.id:
        raise api_error(404, "NOT_FOUND", "기한을 찾을 수 없어요")
    now = datetime.now(UTC)
    if body.done is not None:
        d.done_at = now if body.done else None
        if body.done:
            d.snooze_until = None
    if body.snooze_until is not None:
        if body.snooze_until == "":
            d.snooze_until = None
        else:
            until = _parse_iso(body.snooze_until)
            if until is None:
                raise api_error(400, "VALIDATION_ERROR", "스누즈 시각을 읽을 수 없어요", "snooze_until")
            if until > now + timedelta(days=31):
                raise api_error(400, "VALIDATION_ERROR", "스누즈는 한 달 안쪽으로만 할 수 있어요", "snooze_until")
            d.snooze_until = until
    if body.verified is not None:
        d.verified_at = now if body.verified else None
    if body.remind is not None:
        d.remind = body.remind
    if body.due_date is not None and body.due_date != d.due_date:
        d.due_date = body.due_date
        d.provenance = "user"  # 사용자가 고친 날짜 — 재계산이 덮어쓰지 않는다
        d.confidence = 1.0
        d.verified_at = now
        d.snooze_until = None
    if body.anchor_date is not None:
        await _recalculate(db, user, d, body.anchor_date)
    await db.commit()
    doc = await db.get(Document, d.document_id) if d.document_id else None
    return to_out(d, today_kst(), doc)


async def _recalculate(db: AsyncSession, user: User, d: Deadline, new_date: date) -> None:
    """기준일(입주일·계약일·입사일…)이 바뀌면 같은 문서에서 같은 기준일을 쓰는 기한을 모두 다시 계산한다."""
    if not d.anchor or not d.anchor.get("key"):
        raise api_error(400, "VALIDATION_ERROR", "이 기한은 기준일로 계산한 날짜가 아니에요", "anchor_date")
    key = d.anchor["key"]
    cond = [Deadline.user_id == user.id, Deadline.provenance.in_(("derived", "computed"))]
    cond.append(Deadline.document_id == d.document_id if d.document_id else Deadline.id == d.id)
    for other in (await db.execute(select(Deadline).where(*cond))).scalars():
        a = other.anchor or {}
        if a.get("key") != key:
            continue
        due = dl_rules.recompute(a, new_date)
        if due is None:
            continue
        other.due_date = due
        other.anchor = {**a, "date": new_date.isoformat()}
        other.verified_at = None
        other.snooze_until = None
        marker = "기준일을 바꿔 다시 계산했어요"
        if marker not in (other.note or ""):
            other.note = f"{other.note} ({a.get('label', '기준일')} {T.fmt_date(new_date)} — {marker})".strip()


async def add_season(db: AsyncSession, user: User, code: str, today: date | None = None) -> DeadlineOut:
    today = today or today_kst()
    item = next((it for it in season.upcoming(today, 120) if it.code == code), None)
    if item is None:
        raise api_error(404, "NOT_FOUND", "시즌 일정을 찾을 수 없어요")
    exists = (
        await db.execute(select(Deadline).where(Deadline.user_id == user.id, Deadline.code == code).limit(1))
    ).scalar_one_or_none()
    if exists is None:
        exists = Deadline(
            user_id=user.id,
            document_id=None,
            code=code,
            title=item.title,
            due_date=item.due,
            place=item.place,
            note=item.note + " 주말이면 다음 월요일로 옮겼고, 공휴일은 반영하지 못했어요.",
            basis=f"{item.basis} — 일반 일정 · 검수 전",
            provenance="season",
            expert=False,
            confidence=0.6,
            hl=[],
        )
        db.add(exists)
        await db.commit()
    return to_out(exists, today)
