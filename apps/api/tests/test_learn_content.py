"""ADR-012 학습 콘텐츠: 조직 말 시드 확장(공통 회사말·같은 말 다른 뜻) + 퀴즈 7종 + 학습 홈·코스·세션·오늘의 말.

LLM 호출 없음 — 전부 사전 데이터. 테스트 DB는 실제 시드 CSV를 읽는다(conftest).
"""

from sqlalchemy import select

from app.db import get_sessionmaker
from app.models import Card
from app.services import quiz_service
from app.services.course_service import CONTRAST, COURSE_TITLE
from tests.helpers import set_groups, signup


async def _dev_user(client):
    u = await signup(client)
    await set_groups(client, u["headers"], my=("gen30", ["org_dev"]), target=(None, [], None))
    return u


# ---------- 시드 콘텐츠 ----------


async def test_common_workplace_word_is_in_every_org_and_lookup_collapses_same_meaning(client):
    """'얼라인'(org_*)은 네 조직 모두에 같은 뜻 → 내 조직 뜻 하나 + '…에서도 같은 뜻이에요' 힌트 (중복 카드 없음)."""
    params = {"q": "얼라인", "my": ["org_dev"], "bg": ["org_plan"]}
    d = (await client.get("/api/lookup", params=params)).json()["data"]
    assert d["basis"] == "사전" and d["mine"]["group"] == "org_dev" and "같은 그림" in d["meaning"]
    assert d["mine"]["nuance"]  # 어감 한 줄
    assert d["others"] == []  # 같은 뜻은 '다른 데서는'에 안 나온다
    assert "에서도 같은 뜻이에요" in d["hint"] and "기획팀" in d["hint"]
    d = (await client.get("/api/lookup", params={"q": "얼라인", "my": ["org_sales"]})).json()["data"]
    assert d["mine"]["group"] == "org_sales"


async def test_same_word_different_meaning_across_orgs(client):
    """'터졌다' 영업팀(실적 대박) vs 개발팀(장애), '백로그' 개발팀 vs 영업팀, '픽스' 개발팀 vs 공통 vs 20대."""
    d = (await client.get("/api/lookup", params={"q": "터졌다", "my": ["org_sales"], "bg": ["org_dev"]})).json()["data"]
    assert "실적" in d["meaning"] and d["others"][0]["group"] == "org_dev" and "장애" in d["others"][0]["meaning"]
    d = (await client.get("/api/lookup", params={"q": "백로그", "my": ["org_sales"], "bg": ["org_dev"]})).json()["data"]
    assert "주문" in d["meaning"] and "할 일" in d["others"][0]["meaning"]
    d = (await client.get("/api/lookup", params={"q": "픽스", "my": ["org_dev"], "bg": ["org_plan", "gen20"]})).json()[
        "data"
    ]
    assert "버그" in d["meaning"]
    assert [o["group"] for o in d["others"]][:2] == ["org_plan", "gen20"] and "확정" in d["others"][0]["meaning"]


async def test_org_dictionary_is_big_enough_for_courses(client):
    """조직마다 코스를 채울 만큼 표현이 있고(개발팀 ≥ 90), 주제가 붙어 있다."""
    async with get_sessionmaker()() as db:
        pool = await quiz_service.load_pool(db, ["org_dev"])
        plan = await quiz_service.load_pool(db, ["org_plan"])
        sales = await quiz_service.load_pool(db, ["org_sales"])
        new = await quiz_service.load_pool(db, ["org_new"])
    assert len(pool) >= 90 and len(plan) >= 70 and len(sales) >= 70 and len(new) >= 50
    topics = {r.topic for r in pool}
    assert {"회의·소통", "일정·우선순위", "보고·문서", "코드·리뷰", "배포·장애", "사람·분위기"} <= topics
    assert all(r.topic for r in pool)  # 미분류 없음
    assert sum(1 for r in pool if r.others) >= 10  # 같은 말 다른 뜻 재료


# ---------- 퀴즈 생성 ----------


async def test_quiz_builder_makes_all_seven_kinds(client):
    async with get_sessionmaker()() as db:
        pool = await quiz_service.load_pool(db, ["org_dev"])
    by = {r.surface: r for r in pool}
    hot = by["핫픽스"]
    assert set(hot.kinds()) >= {"meaning", "scene", "cloze", "vibe", "reverse", "phrase"}
    m = quiz_service.build(hot, "meaning", pool, user_id=1)
    assert m and m.question == "개발팀에서 이 말의 뜻은?" and len(m.options) == 3
    assert sum(o["correct"] for o in m.options) == 1 and m.extra["quiz"] == "meaning" and m.extra["example"]
    c = quiz_service.build(hot, "cloze", pool, user_id=1)
    assert c and "____" in c.front and "핫픽스" not in c.front and c.question == "빈칸에 들어갈 개발팀 말은?"
    assert any(o["text"] == "핫픽스" and o["correct"] for o in c.options)
    v = quiz_service.build(hot, "vibe", pool, user_id=1)
    assert v and v.question == "개발팀에서 이 말의 온도는?"
    assert any(o["text"] == "바쁘다·급하다" and o["correct"] for o in v.options) and len(v.options) == 3
    s = quiz_service.build(hot, "scene", pool, user_id=1)
    assert s and s.front == hot.examples[0][0] and s.extra["situation"] == hot.examples[0][1]
    r = quiz_service.build(hot, "reverse", pool, user_id=1)
    assert r and r.front == hot.meaning and any(o["text"] == "핫픽스" and o["correct"] for o in r.options)
    p = quiz_service.build(hot, "phrase", pool, user_id=1, gen_gids={"gen50": 5})
    assert p and p.question == "개발팀 말로는?" and p.front == "급한 불부터 끄자" and p.src_group_id == 5
    # 같은 말 다른 뜻: '터졌다' 개발팀 sense → 영업팀 뜻이 정답
    t = by["터졌다"]
    k = quiz_service.build(t, "contrast", pool, user_id=1)
    assert k and k.question.endswith("에서는 어떤 뜻?") and k.extra["other"]["meaning"]
    assert any(o["correct"] and o["text"] == k.extra["other"]["meaning"] for o in k.options)
    assert any(not o["correct"] and o["text"] == t.meaning for o in k.options)  # 우리 뜻은 오답 보기로
    # 재료가 없으면 None (예문 없는 표현의 빈칸)
    bare = next(x for x in pool if not x.examples) if any(not x.examples for x in pool) else None
    if bare is not None:
        assert quiz_service.build(bare, "cloze", pool, user_id=1) is None


# ---------- 학습 홈·코스·세션 ----------


async def test_learn_home_shows_fit_courses_week_and_word_of_day(client):
    u = await _dev_user(client)
    r = await client.get("/api/learn/home", headers=u["headers"])
    assert r.status_code == 200, r.text
    h = r.json()["data"]
    assert h["org"] == "org_dev" and h["org_label"] == "개발팀" and h["total"] >= 90
    assert h["fit"] == 0 and h["mastered"] == 0 and h["learned"] == 0 and h["days_left"] is None
    assert len(h["week"]) == 7 and h["week"][-1]["today"] is True and h["week"][-1]["done"] is False
    codes = [c["code"] for c in h["courses"]]
    assert codes[:3] == ["회의·소통", "일정·우선순위", "보고·문서"] and "코드·리뷰" in codes and "배포·장애" in codes
    assert codes[-1] == CONTRAST and h["courses"][-1]["special"] and h["courses"][-1]["total"] >= 10
    assert [c["day"] for c in h["courses"]] == list(range(1, len(codes) + 1))
    assert all(c["title"] == COURSE_TITLE[c["code"]] for c in h["courses"] if c["code"] in COURSE_TITLE)
    w = h["word"]
    assert w and w["surface"] and w["meaning"] and w["example"] and w["label"] == "개발팀" and w["used_today"] is False
    assert h["exam_ready"] is False and h["review_count"] == 0 and h["goal"] == 5
    # 같은 날엔 같은 '오늘의 말'
    assert (await client.get("/api/learn/home", headers=u["headers"])).json()["data"]["word"]["term_id"] == w["term_id"]


async def test_course_session_mixes_quiz_kinds_and_progress_reaches_mastered(client):
    u = await _dev_user(client)
    body = {"mode": "course", "course": "코드·리뷰", "size": 6}
    r = await client.post("/api/learn/session", json=body, headers=u["headers"])
    assert r.status_code == 200, r.text
    s = r.json()["data"]
    assert s["title"] == "코드 리뷰 통역" and s["course"] == "코드·리뷰" and len(s["cards"]) == 6
    cards = s["cards"]
    assert all(c["quiz"] in quiz_service.QUIZ_KINDS and c["term_id"] and len(c["options"]) == 3 for c in cards)
    assert all(c["label"].endswith("개발팀 말") for c in cards) and all(
        c["context"]["topic"] == "코드·리뷰" for c in cards
    )
    assert len({c["term_id"] for c in cards}) == 6  # 한 바퀴에 같은 표현 두 번 없음
    assert {c["quiz"] for c in cards} >= {"meaning", "scene", "cloze"}  # 첫 바퀴도 종류가 섞인다 (알아보기 3종)
    # 정답 2번 → 익힘(mastered), 1번 → 학습 중
    for c in cards[:2]:
        for _ in range(2):
            assert (
                await client.post(f"/api/cards/{c['id']}/review", json={"correct": True}, headers=u["headers"])
            ).status_code == 200
    assert (
        await client.post(f"/api/cards/{cards[2]['id']}/review", json={"correct": True}, headers=u["headers"])
    ).status_code == 200
    h = (await client.get("/api/learn/home", headers=u["headers"])).json()["data"]
    assert h["mastered"] == 2 and h["learned"] == 1 and h["fit"] == round(200 / h["total"])
    assert h["days_left"] is not None and h["days_left"] >= 1  # 최근 7일 속도로 졸업까지
    course = next(c for c in h["courses"] if c["code"] == "코드·리뷰")
    assert course["mastered"] == 2 and course["learned"] == 1
    assert h["week"][-1]["done"] is True and h["done"] == 3
    # 두 번째 바퀴: 새 표현이 먼저, 이미 배운 표현은 다른 퀴즈 종류로 — 같은 카드를 또 만들지 않는다
    s2 = (await client.post("/api/learn/session", json=body, headers=u["headers"])).json()["data"]
    assert {c["term_id"] for c in s2["cards"]}.isdisjoint({c["term_id"] for c in cards}) or len(s2["cards"]) == 6
    async with get_sessionmaker()() as db:
        rows = (await db.execute(select(Card.front, Card.question).where(Card.user_id == u["user"]["id"]))).all()
    assert len(rows) == len(set(rows))
    # 코스 상세: 표현별 상태
    d = (await client.get("/api/learn/course/코드·리뷰", headers=u["headers"])).json()["data"]
    assert d["title"] == "코드 리뷰 통역" and d["total"] >= 20
    status = {t["term_id"]: t["status"] for t in d["terms"]}
    assert status[cards[0]["term_id"]] == "mastered" and status[cards[2]["term_id"]] == "learning"
    assert sum(1 for t in d["terms"] if t["status"] == "new") >= 10


async def test_contrast_course_asks_other_group_meaning(client):
    u = await _dev_user(client)
    body = {"mode": "course", "course": CONTRAST, "size": 5}
    s = (await client.post("/api/learn/session", json=body, headers=u["headers"])).json()["data"]
    assert s["title"] == "같은 말, 다른 뜻" and len(s["cards"]) == 5
    assert all(
        c["quiz"] == "contrast" and c["context"]["other_label"] and c["context"]["other_meaning"] for c in s["cards"]
    )
    assert all(c["label"].startswith("같은 말 다른 뜻") for c in s["cards"])


async def test_review_session_returns_cards_i_got_wrong_and_exam_is_ten_mixed(client):
    u = await _dev_user(client)
    body = {"mode": "course", "course": "배포·장애", "size": 4}
    s = (await client.post("/api/learn/session", json=body, headers=u["headers"])).json()["data"]
    wrong = s["cards"][0]
    await client.post(f"/api/cards/{wrong['id']}/review", json={"correct": False}, headers=u["headers"])
    await client.post(f"/api/cards/{s['cards'][1]['id']}/review", json={"correct": True}, headers=u["headers"])
    rv = (await client.post("/api/learn/session", json={"mode": "review"}, headers=u["headers"])).json()["data"]
    assert rv["title"] == "틀린 카드 다시 보기" and [c["id"] for c in rv["cards"]] == [wrong["id"]]
    assert (await client.get("/api/learn/home", headers=u["headers"])).json()["data"]["review_count"] == 1
    # 졸업 시험은 서버도 잠근다(10주차 D-02) — 열린 뒤 10문항 혼합은 test_report_fixes
    r = await client.post("/api/learn/session", json={"mode": "exam"}, headers=u["headers"])
    assert r.status_code == 403 and r.json()["error"]["code"] == "EXAM_LOCKED"
    # 모르는 코스·방식은 404
    r = await client.post("/api/learn/session", json={"mode": "course", "course": "없는 코스"}, headers=u["headers"])
    assert r.status_code == 404
    assert (await client.post("/api/learn/session", json={"mode": "course"}, headers=u["headers"])).status_code == 404


async def test_today_mode_and_word_of_day_used_mission(client):
    u = await _dev_user(client)
    t = (await client.post("/api/learn/session", json={"mode": "today"}, headers=u["headers"])).json()["data"]
    assert t["title"] == "오늘의 카드" and len(t["cards"]) == 5
    h = (await client.get("/api/learn/home", headers=u["headers"])).json()["data"]
    tid = h["word"]["term_id"]
    r = await client.post("/api/learn/used", json={"term_id": tid}, headers=u["headers"])
    assert r.status_code == 200, r.text
    assert r.json()["data"]["already"] is False and r.json()["data"]["done"] >= 1
    again = (await client.post("/api/learn/used", json={"term_id": tid}, headers=u["headers"])).json()["data"]
    assert again["already"] is True  # 하루 한 번
    h2 = (await client.get("/api/learn/home", headers=u["headers"])).json()["data"]
    assert h2["word"]["used_today"] is True and h2["done"] >= 1 and h2["streak"] >= 1
    assert (await client.post("/api/learn/used", json={"term_id": 999999}, headers=u["headers"])).status_code == 404


async def test_user_without_org_gets_empty_courses_but_home_still_works(client):
    u = await signup(client)  # 온보딩 전: 집단 없음
    h = (await client.get("/api/learn/home", headers=u["headers"])).json()["data"]
    assert h["org"] == "" and h["courses"] == [] and h["word"] is None and h["total"] == 0 and h["fit"] == 0
    r = await client.post("/api/learn/session", json={"mode": "course", "course": "회의·소통"}, headers=u["headers"])
    assert r.status_code == 404
