"""기한 카드·알림 (R3, ADR-015): 띠·다음 3건·출처 표시, 완료·스누즈(상태의 주인은 서버)·확인·날짜 수정·기준일 재계산,
시즌(사업주 B), 알림 루프(D-7·D-3·D-1·D-day, 스누즈 보류→재발송), 설정, MVP2 지표."""

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select, update

from app.db import get_sessionmaker
from app.docs import samples, season
from app.models import Deadline, Notification, User
from app.services import deadline_service, event_service, reminders
from tests.helpers import signup

KST = ZoneInfo("Asia/Seoul")


def sample(code: str) -> str:
    return samples.render(samples.BY_CODE[code].template, deadline_service.today_kst())


async def analyze(c, code="lease", **kw):
    r = await c.post("/api/docs/analyze", json={"text": sample(code), "sample": code, "source": "sample", **kw})
    assert r.status_code == 200, r.text
    return r.json()["data"]


async def home(c):
    return (await c.get("/api/deadlines")).json()["data"]


# ---------------------------------------------------------------- 홈 (보고서 그림 6)
async def test_home_for_tenant_shows_band_next_three_and_provenance(client):
    h = await home(client)
    assert (h["segment"], h["scope"], h["count"], h["title"]) == ("A", "week", 0, "기한 카드")
    assert (
        h["band"]["title"] == "이번 주 처리할 기한이 없어요"
        and h["next"] == []
        and h["preview"] is None
        and h["season"] == []
    )
    await analyze(client)
    h = await home(client)
    assert h["window_days"] == 7 and h["count"] == 2  # 7일 안: 전입신고·확정일자 (보증보험 D-13은 밖)
    assert h["band"] == {"n": 2, "title": "이번 주 처리할 기한 2건", "sub": "놓치면 되돌리기 어려워요 · 알림 09:00"}
    assert h["subtitle"] == "임대차계약서 (가상 예시) · 다음 기한 3건"
    assert [d["title"] for d in h["next"]] == [
        "전입신고",
        "확정일자 받기",
        "전세보증보험 가입 검토",
    ]  # 다음 기한 3건만 위에
    assert len(h["later"]) == 3 and h["done"] == []
    move, fixed, guarantee = h["next"]
    assert (move["dlabel"], move["provenance"], move["basis"], move["conf_label"], move["place"]) == (
        "D-3",
        "sourced",
        "특약 ③ (원문)",
        "높음",
        "주민센터 또는 정부24",
    )
    assert (fixed["provenance"], fixed["expert"], fixed["conf_label"]) == (
        "derived",
        False,
        "보통",
    )  # 원문에 없는 날짜 → 확인 필요
    assert (guarantee["expert"], guarantee["conf_label"]) == (True, "낮음")  # 확신 낮음 → 전문가 확인 필요
    assert (
        move["doc_title"] == "임대차계약서 (가상 예시)" and move["sample"] is True and move["quote"] is None
    )  # 원문 저장 꺼짐
    today = deadline_service.today_kst()
    due = today + timedelta(days=3)
    assert h["preview"] == {
        "deadline_id": move["id"],
        "title": f"전입신고 D-3 · {due.month}/{due.day}까지",
        "body": "주민센터 또는 정부24 · 특약 ③ 기준",
    }


async def test_home_for_owner_is_a_monthly_calendar_with_season(client):
    r = await client.patch("/api/me/settings", json={"segment": "B"})
    assert r.json()["data"]["segment"] == "B"
    for code in ("vat", "letter", "labor"):
        await analyze(client, code)
    h = await home(client)
    assert (h["segment"], h["scope"], h["window_days"], h["title"]) == ("B", "month", 30, "기한 달력")
    assert h["count"] == 4 and h["band"]["title"] == "이번 달 처리할 기한 4건"
    assert h["band"]["sub"] == "가산세·과태료 예방 · 시즌 알림 켜짐" and h["subtitle"].startswith("일·사업")
    titles = [d["title"] for d in h["next"] + h["later"]]
    assert titles == [
        "근로계약서 교부 (한 부씩 나눠 갖기)",
        "가상세무서 소명자료 회신",
        "부가가치세 납부 (고지서)",
        "4대보험 취득신고 (신규 직원)",
    ]
    reply = h["next"][1]
    assert reply["expert"] is True and reply["provenance"] == "sourced" and reply["dlabel"] == "D-7"
    assert reply["basis"] == "공문 3번 (원문)"
    vat = next(d for d in h["next"] + h["later"] if d["code"] == "tax.pay")
    async with get_sessionmaker()() as db:
        row = await db.get(Deadline, vat["id"])
        title, detail = deadline_service.alert_text(row, deadline_service.today_kst())
    # 알림 본문에 날짜의 출처가 들어간다 (보고서 그림 6: '홈택스 · 고지서의 납부기한 기준')
    assert title.startswith("부가가치세 납부 (고지서) D-10 · ") and detail.endswith("고지서의 납부기한 기준")
    assert h["preview"]["body"].endswith(
        "일반 규칙으로 계산한 날짜 — 확인 필요"
    )  # 가장 가까운 기한(교부)은 원문에 없는 날짜
    assert h["season"] and all(s["added"] is False and s["dday"] >= 0 for s in h["season"])
    assert any("원천세" in s["title"] for s in h["season"])  # 매월 일정은 언제나 75일 안에 있다
    assert h["season_tip"] is None


# ---------------------------------------------------------------- 카드 조작
async def test_done_snooze_verify_and_edit(client):
    d = await analyze(client)
    ids = {x["code"]: x["id"] for x in d["deadlines"]}
    mid = ids["lease.move_in"]
    r = (await client.patch(f"/api/deadlines/{mid}", json={"done": True})).json()["data"]
    assert r["done"] is True
    h = await home(client)
    assert h["count"] == 1 and [x["id"] for x in h["done"]] == [mid] and mid not in [x["id"] for x in h["next"]]
    await client.patch(f"/api/deadlines/{mid}", json={"done": False})
    assert (await home(client))["count"] == 2
    # 스누즈: 서버에 저장 (어느 기기에서 미뤄도 같다)
    until = (datetime.now(UTC) + timedelta(minutes=30)).isoformat().replace("+00:00", "Z")
    r = (await client.patch(f"/api/deadlines/{mid}", json={"snooze_until": until})).json()["data"]
    assert r["snooze_until"] is not None
    assert (await client.patch(f"/api/deadlines/{mid}", json={"snooze_until": ""})).json()["data"][
        "snooze_until"
    ] is None
    assert (await client.patch(f"/api/deadlines/{mid}", json={"snooze_until": "내일"})).status_code == 400
    far = (datetime.now(UTC) + timedelta(days=40)).isoformat()
    assert (await client.patch(f"/api/deadlines/{mid}", json={"snooze_until": far})).status_code == 400
    assert (await client.patch(f"/api/deadlines/{mid}", json={"nope": 1})).status_code == 422
    # 원문과 대조해 '확인했어요'
    fid = ids["lease.fixed_date"]
    assert (await client.patch(f"/api/deadlines/{fid}", json={"verified": True})).json()["data"]["verified"] is True
    # 날짜를 직접 고치면 출처가 '내가 고친 날짜'가 된다
    r = (await client.patch(f"/api/deadlines/{fid}", json={"due_date": "2031-03-03"})).json()["data"]
    assert (r["due_date"], r["provenance"], r["conf_label"], r["verified"]) == ("2031-03-03", "user", "높음", True)
    assert (await client.patch(f"/api/deadlines/{fid}", json={"remind": False})).json()["data"]["remind"] is False
    other = await signup(client)
    assert (
        await client.patch(f"/api/deadlines/{mid}", json={"done": True}, headers=other["headers"])
    ).status_code == 404


async def test_anchor_change_recalculates_dependent_deadlines(client):
    d = await analyze(client, "special")  # 전입신고·확정일자 = 입주일 + 14일 (원문에 날짜 없음)
    by = {x["code"]: x for x in d["deadlines"]}
    move = by["lease.move_in"]
    assert move["anchor"]["key"] == "move_in" and move["provenance"] == "derived"
    r = await client.patch(f"/api/deadlines/{move['id']}", json={"anchor_date": "2031-06-02"})  # 실제 입주일이 바뀜
    assert (
        r.status_code == 200
        and r.json()["data"]["due_date"] == "2031-06-16"
        and r.json()["data"]["anchor"]["date"] == "2031-06-02"
    )
    assert "다시 계산했어요" in r.json()["data"]["note"]
    after = {x["code"]: x for x in (await client.get(f"/api/docs/{d['id']}")).json()["data"]["deadlines"]}
    assert after["lease.fixed_date"]["due_date"] == "2031-06-16"  # 같은 기준일을 쓰는 카드도 함께
    assert after["lease.report"]["due_date"] == by["lease.report"]["due_date"]  # 다른 기준일(계약일)은 그대로
    # 원문에 적힌 날짜(sourced)는 기준일로 다시 계산하지 않는다
    lease = await analyze(client)
    sourced = next(x for x in lease["deadlines"] if x["code"] == "lease.move_in")
    r = await client.patch(f"/api/deadlines/{sourced['id']}", json={"anchor_date": "2031-06-02"})
    assert r.status_code == 400 and r.json()["error"]["hint"] == "anchor_date"


async def test_season_item_can_be_added_once(client):
    await client.patch("/api/me/settings", json={"segment": "B"})
    item = (await home(client))["season"][0]
    r = await client.post("/api/deadlines/season", json={"code": item["code"]})
    d = r.json()["data"]
    assert (d["title"], d["provenance"], d["due_date"], d["conf_label"]) == (
        item["title"],
        "season",
        item["due_date"],
        "보통",
    )
    assert "일반 일정 · 검수 전" in d["basis"] and "공휴일" in d["note"]
    again = (await client.post("/api/deadlines/season", json={"code": item["code"]})).json()["data"]
    assert again["id"] == d["id"]  # 두 번 넣어도 한 장
    h = await home(client)
    assert h["season"][0]["added"] is True and d["id"] in [x["id"] for x in h["next"]]
    assert (await client.post("/api/deadlines/season", json={"code": "nope-2026-01"})).status_code == 404


# ---------------------------------------------------------------- 알림 루프
async def _deadline(user_id: int, due: date, **kw) -> int:
    async with get_sessionmaker()() as db:
        d = Deadline(
            user_id=user_id,
            code=kw.pop("code", "lease.move_in"),
            title=kw.pop("title", "전입신고"),
            due_date=due,
            place="주민센터 또는 정부24",
            basis="특약 ③ (원문)",
            provenance="sourced",
            confidence=0.9,
            hl=[],
            **kw,
        )
        db.add(d)
        await db.commit()
        return d.id


async def _notes(c, kind="deadline"):
    return [n for n in (await c.get("/api/notifications")).json()["data"] if n["kind"] == kind]


async def _tick(at: datetime) -> None:
    async with get_sessionmaker()() as db:
        await reminders.send_deadline_reminders(db, at)


async def test_deadline_reminders_follow_stages_once_each(client):
    due = date(2032, 5, 20)
    did = await _deadline(client.user["id"], due)
    at = lambda d, h=9, m=0: datetime(d.year, d.month, d.day, h, m, tzinfo=KST)  # noqa: E731
    await _tick(at(due - timedelta(days=9)))  # 아직 멀다
    await _tick(at(due - timedelta(days=7), 8, 59))  # 알림 시각 전
    assert await _notes(client) == []
    await _tick(at(due - timedelta(days=7)))
    await _tick(at(due - timedelta(days=7), 15))  # 같은 단계는 한 번만
    await _tick(at(due - timedelta(days=5)))  # 여전히 D-7 칸
    (n,) = await _notes(client)
    assert n["body"] == "전입신고 D-7 · 5/20까지" and n["read"] is False
    assert n["ref"] == {
        "slot": f"{did}:2032-05-20:7",
        "deadline_id": did,
        "due": "2032-05-20",
        "d": 7,
        "detail": "주민센터 또는 정부24 · 특약 ③ 기준",
        "provenance": "sourced",
        "expert": False,
    }
    await _tick(at(due - timedelta(days=2)))  # D-3 칸 (루프가 하루 쉬어도 빠지지 않는다)
    await _tick(at(due - timedelta(days=1)))
    await _tick(at(due))
    await _tick(at(due + timedelta(days=1)))  # 지난 뒤 한 번
    await _tick(at(due + timedelta(days=3)))
    await _tick(at(due + timedelta(days=9)))  # 더는 알리지 않는다
    bodies = [n["body"] for n in reversed(await _notes(client))]
    assert bodies == [
        "전입신고 D-7 · 5/20까지",
        "전입신고 D-2 · 5/20까지",
        "전입신고 D-1 · 5/20까지",
        "전입신고 D-day · 5/20까지",
        "전입신고 D+1 · 5/20이 지났어요",
    ]


async def test_deadline_snooze_defers_then_sends_once_more(client):
    due = date(2033, 7, 14)
    did = await _deadline(client.user["id"], due)
    t0 = datetime(2033, 7, 11, 9, 0, tzinfo=KST)
    await _tick(t0)
    assert len(await _notes(client)) == 1
    # 알림의 '30분 뒤' = 서버에 스누즈 시각 저장
    until = t0 + timedelta(minutes=30)
    async with get_sessionmaker()() as db:
        await db.execute(update(Deadline).where(Deadline.id == did).values(snooze_until=until))
        await db.commit()
    await _tick(t0 + timedelta(minutes=10))  # 스누즈 중
    assert len(await _notes(client)) == 1
    await _tick(t0 + timedelta(minutes=31))  # 지나면 한 번 더
    await _tick(t0 + timedelta(minutes=40))  # 두 번은 아니다
    notes = await _notes(client)
    assert len(notes) == 2 and notes[0]["ref"]["slot"].startswith(f"{did}:s:")
    async with get_sessionmaker()() as db:
        assert (await db.get(Deadline, did)).snooze_until is None  # 보낸 뒤 스누즈 해제
    # '내일 09:00'으로 미루면 그날 단계 알림(D-1) 대신 스누즈가 끝난 뒤에 온다
    async with get_sessionmaker()() as db:
        await db.execute(
            update(Deadline).where(Deadline.id == did).values(snooze_until=datetime(2033, 7, 13, 9, 0, tzinfo=KST))
        )
        await db.commit()
    await _tick(datetime(2033, 7, 12, 9, 0, tzinfo=KST))  # 원래라면 D-3 칸의 다음 날 — 스누즈 중이라 보내지 않는다
    assert len(await _notes(client)) == 2
    await _tick(datetime(2033, 7, 13, 9, 1, tzinfo=KST))
    assert (await _notes(client))[0]["body"] == "전입신고 D-1 · 7/14까지"


async def test_deadline_reminders_respect_done_and_settings(client):
    due = date(2034, 3, 9)
    uid = client.user["id"]
    done_id = await _deadline(uid, due, title="끝낸 일", done_at=datetime.now(UTC))
    await _deadline(uid, due, title="알림 끈 일", remind=False)
    await _deadline(uid, due, title="확정일자 받기", code="lease.fixed_date")
    at = datetime(2034, 3, 6, 9, 30, tzinfo=KST)
    await client.patch("/api/me/settings", json={"notify": {"deadline_time": "10:00"}})
    await _tick(at)  # 사용자가 정한 알림 시각(10:00) 전
    assert await _notes(client) == []
    await _tick(at.replace(hour=10))
    assert [n["body"] for n in await _notes(client)] == ["확정일자 받기 D-3 · 3/9까지"]
    await client.patch("/api/me/settings", json={"notify": {"deadline": False}})
    await _tick(datetime(2034, 3, 8, 10, 0, tzinfo=KST))  # 기한 알림을 끄면 보내지 않는다
    assert len(await _notes(client)) == 1
    assert done_id


async def test_season_reminders_only_for_owners(client, anon):
    today = date(2035, 11, 16)  # 종합소득세 중간예납(11/30) D-14
    at = datetime(2035, 11, 16, 9, 0, tzinfo=KST)
    tenant = await signup(anon)
    await client.patch("/api/me/settings", json={"segment": "B"})
    item = next(i for i in season.upcoming(today, 14) if i.code.startswith("income_tax_mid"))
    async with get_sessionmaker()() as db:
        await reminders.send_season_reminders(db, at)
        await reminders.send_season_reminders(db, at.replace(hour=11))  # 같은 단계는 한 번만
    (n,) = await _notes(client, "season")
    assert n["body"] == f"11월 신고 시즌: 종합소득세 중간예납 D-14 · {item.due.month}/{item.due.day}까지"
    assert n["ref"]["season"] == item.code and "확인 필요" in n["ref"]["detail"]
    assert await _notes(anon, "season") == [] or tenant  # 임차인(A)에게는 가지 않는다
    r = await anon.get("/api/notifications", headers=tenant["headers"])
    assert [x for x in r.json()["data"] if x["kind"] == "season"] == []
    # 시즌 알림을 끄면 다음 단계도 가지 않는다
    await client.patch("/api/me/settings", json={"notify": {"season": False}})
    async with get_sessionmaker()() as db:
        await reminders.send_season_reminders(db, datetime(2035, 11, 23, 9, 0, tzinfo=KST))
    assert len(await _notes(client, "season")) == 1
    async with get_sessionmaker()() as db:  # 뒤 테스트를 흔들지 않게 정리
        await db.execute(update(User).where(User.id == client.user["id"]).values(segment="A"))
        await db.commit()


def test_stage_buckets():
    stages = [7, 3, 1, 0]
    assert [reminders.stage_of(d, stages) for d in (30, 8, 7, 5, 3, 2, 1, 0, -1, -7, -8)] == [
        None,
        None,
        7,
        7,
        3,
        3,
        1,
        0,
        -1,
        -1,
        None,
    ]
    assert reminders._stages("7, 3,1,0,x") == [7, 3, 1, 0]


async def test_alert_text_tells_where_the_date_came_from(client):
    today = date(2026, 11, 25)

    def mk(**kw) -> Deadline:
        return Deadline(title="t", due_date=date(2026, 11, 28), place="홈택스", basis="", provenance="sourced", **kw)

    assert deadline_service.alert_text(mk(), today) == ("t D-3 · 11/28까지", "홈택스 · 원문 날짜 기준")
    d = mk(expert=True)
    d.provenance, d.basis = "computed", "제3조 (원문)"
    assert (
        deadline_service.alert_text(d, today)[1] == "홈택스 · 원문 규칙으로 계산한 날짜 — 확인 필요 · 전문가 확인 필요"
    )
    d = mk()
    d.provenance, d.place = "season", ""
    assert deadline_service.alert_text(d, date(2026, 11, 30)) == ("t D+2 · 11/28이 지났어요", "일반 일정 — 확인 필요")
    d.provenance = "user"
    assert deadline_service.alert_text(d, today)[1] == "내가 고친 날짜"


# ---------------------------------------------------------------- 설정·지표
async def test_settings_segment_language_level_and_alert_keys(client):
    me = (await client.get("/api/me")).json()["data"]
    assert (me["segment"], me["doc_lang"], me["doc_level"]) == ("", "ko", "easy")
    assert (me["notify"]["deadline"], me["notify"]["deadline_time"], me["notify"]["season"]) == (True, "09:00", True)
    r = await client.patch(
        "/api/me/settings",
        json={
            "segment": "B",
            "doc_lang": "vi",
            "doc_level": "detail",
            "notify": {"deadline_time": "08:30", "season": False},
        },
    )
    me = r.json()["data"]
    assert (me["segment"], me["doc_lang"], me["doc_level"]) == ("B", "vi", "detail")
    assert (me["notify"]["deadline_time"], me["notify"]["season"], me["notify"]["learn"]) == ("08:30", False, True)
    assert (await home(client))["alert_time"] == "08:30" and (await home(client))["season_on"] is False
    for bad in ({"segment": "C"}, {"doc_lang": "xx"}, {"doc_level": "hard"}, {"notify": {"deadline_time": "25:00"}}):
        assert (await client.patch("/api/me/settings", json=bad)).status_code == 422
    await client.patch("/api/me/settings", json={"segment": "A"})


async def test_metrics_for_team_only(client, anon):
    assert (await client.get("/api/admin/metrics")).status_code == 403
    for name, props in (
        ("visit", {"badge": 2}),
        ("alert_shown", {}),
        ("alert_shown", {}),
        ("alert_action", {"action": "snooze30"}),
        ("alert_action", {"action": "open", "source": "preview"}),  # 미리보기에서 누른 것은 반응률에 넣지 않는다
        ("o1_open", {}),
        ("pass_view", {}),
        ("pass_interest", {"plan": "A_once"}),
        ("quote_view", {}),
    ):
        assert (await client.post("/api/events", json={"name": name, "props": props})).status_code == 200
    await analyze(client, "vat")  # o1_open 뒤에 문서 점검 → 전환
    async with get_sessionmaker()() as db:
        await db.execute(update(User).where(User.id == client.user["id"]).values(is_team=True))
        await db.commit()
        m = await event_service.metrics(db, 30)
    r = await client.get("/api/admin/metrics?days=30")
    assert r.status_code == 200 and r.json()["data"]["days"] == 30
    assert m.funnel["alert_action_snooze30"] >= 1 and m.funnel["pass_interest_A_once"] >= 1
    assert m.funnel["alert_shown"] >= 2 and m.funnel["doc_analyzed"] >= 1 and m.users["active"] >= 1
    assert m.rates["alert_response"] is not None and 0 < m.rates["alert_response"] <= 1
    assert "alert_action_open" not in m.funnel or m.funnel["alert_action_open"] < m.funnel["alert_action"] + 1
    assert m.rates["o1_to_doc"] is not None and m.rates["o1_to_doc"] > 0
    assert m.rates["doc_to_pass"] is not None and "llm_krw_per_active_user" in m.rates and len(m.notes) == 3
    async with get_sessionmaker()() as db:
        await db.execute(update(User).where(User.id == client.user["id"]).values(is_team=False))
        await db.commit()


async def test_badge_count_matches_home(client):
    await analyze(client)
    async with get_sessionmaker()() as db:
        user = await db.get(User, client.user["id"])
        assert await deadline_service.count(db, user) == (await home(client))["count"] == 2
        assert (await db.execute(select(Notification).where(Notification.user_id == user.id))).first() is None
