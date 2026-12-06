"""S9~S11 커뮤니티 + LOS-4: 질문자 id·이메일·닉네임이 답변자 쪽 어떤 응답에도 없음."""

from sqlalchemy import select

from app.db import get_sessionmaker
from app.models import Sense, SlangTerm, User
from tests.helpers import gid, set_groups, signup, walk

PROV = {
    "known": True,
    "meaning": "안 좋은 일도 긍정으로 해석",
    "origin": "2024 밈",
    "as_my_group": "전화위복이네",
    "confidence": 0.35,
}


async def _certify(client, u, group="gen20"):
    quiz = (await client.get("/api/me/quiz", params={"group": group}, headers=u["headers"])).json()["data"]
    # 정답을 DB에서 찾아 제출 (실제 사용자는 화면에서 고른다)
    async with get_sessionmaker()() as db:
        meanings = {q["id"]: (await db.get(Sense, q["id"])).meaning for q in quiz["questions"]}
    r = await client.post(
        "/api/me/quiz",
        json={
            "group": group,
            "quiz_token": quiz["quiz_token"],
            "answers": [{"id": q["id"], "choice": meanings[q["id"]]} for q in quiz["questions"]],
        },
        headers=u["headers"],
    )
    return r.json()["data"]


async def test_quiz_certifies_level1(client):
    u = await signup(client)
    res = await _certify(client, u)
    assert res["passed"] and res["level"] == 1
    me = (await client.get("/api/me", headers=u["headers"])).json()["data"]
    assert any(lv["group"] == "gen20" and lv["level"] == 1 for lv in me["levels"])
    # 틀리면 통과 못 함
    v = await signup(client)
    quiz = (await client.get("/api/me/quiz", params={"group": "gen50"}, headers=v["headers"])).json()["data"]
    r = (
        await client.post(
            "/api/me/quiz",
            json={
                "group": "gen50",
                "quiz_token": quiz["quiz_token"],
                "answers": [{"id": q["id"], "choice": "아무거나"} for q in quiz["questions"]],
            },
            headers=v["headers"],
        )
    ).json()["data"]
    assert r["passed"] is False and r["level"] == 0


async def test_full_flow_ask_route_answer_adopt_dictionary(client, fake_llm):
    fake_llm.responder = lambda n, p: PROV
    asker = await signup(client, "질문하는지우")
    await set_groups(client, asker["headers"])
    answerer = await signup(client, "답하는민")
    await _certify(client, answerer)
    # 질문 (이름·숫자 마스킹)
    r = await client.post(
        "/api/community/questions",
        json={
            "text": "'럭키비키'가 뭐예요? 김민수 대리님이 단톡에서 썼어요 010-1234-5678",
            "target_group_id": await gid(client, "gen20"),
        },
        headers=asker["headers"],
    )
    assert r.status_code == 201, r.text
    q = r.json()["data"]
    assert q["term"] == "럭키비키" and "김민수" not in q["text"] and "1234" not in q["text"] and q["is_mine"] is True
    assert q["ai_answer"]["label"] == "낮음" and q["ai_answer"]["known"] is True
    # 답변자에게 라우팅 + 알림
    # 라우팅: 대상 집단 인증 회원 중 활동 상위 3명 (다른 테스트의 회원이 있으면 이 답변자가 빠질 수 있다)
    from app.models import QuestionRoute

    async with get_sessionmaker()() as db:
        routed = [
            r.answerer_id
            for r in (await db.execute(select(QuestionRoute).where(QuestionRoute.question_id == q["id"]))).scalars()
        ]
    assert len(routed) == 3 and asker["user"]["id"] not in routed
    if answerer["user"]["id"] in routed:
        notes = (await client.get("/api/notifications", headers=answerer["headers"])).json()["data"]
        assert notes and notes[0]["kind"] == "routed"
    # 인증 회원이면 라우팅되지 않아도 '열린 질문'에서 보고 답할 수 있다
    opened = (
        await client.get("/api/community/questions", params={"scope": "open"}, headers=answerer["headers"])
    ).json()["data"]
    assert any(i["id"] == q["id"] and i["is_mine"] is False for i in opened)
    # 답변
    a = (
        await client.post(
            f"/api/community/questions/{q['id']}/answers",
            json={
                "text": "맞아요. 단톡에선 '그래도 다행이다' 정도의 가벼운 긍정이에요. 50대 말로는 '전화위복이네' 느낌."
            },
            headers=answerer["headers"],
        )
    ).json()["data"]
    assert a["answerer"]["level"] == 1 and a["is_mine"] is True
    # LOS-4: 답변자 쪽 응답·알림 어디에도 질문자 식별 정보 없음
    seen = [
        (await client.get(f"/api/community/questions/{q['id']}", headers=answerer["headers"])).json(),
        (await client.get("/api/community/questions", params={"scope": "inbox"}, headers=answerer["headers"])).json(),
        (await client.get("/api/notifications", headers=answerer["headers"])).json(),
    ]
    forbidden = {asker["email"], asker["user"]["nickname"], "asker_id"}
    for payload in seen:
        for k, v in walk(payload):
            assert k not in ("asker_id", "asker", "email"), k
            assert not (isinstance(v, str) and any(f in v for f in forbidden)), v
            assert not (k in ("user_id",) and v == asker["user"]["id"])
    # 답변 도착 알림 → 질문자
    assert any(
        n["kind"] == "answer" for n in (await client.get("/api/notifications", headers=asker["headers"])).json()["data"]
    )
    # 채택: 질문자만
    assert (
        await client.post(f"/api/community/answers/{a['id']}/adopt", headers=answerer["headers"])
    ).status_code == 403
    ad = (await client.post(f"/api/community/answers/{a['id']}/adopt", headers=asker["headers"])).json()["data"]
    assert ad["reward"] == 10 and ad["dictionary_entry_id"] and ad["answer"]["adopted"] is True
    assert (await client.post(f"/api/community/answers/{a['id']}/adopt", headers=asker["headers"])).status_code == 409
    # 사전 반영 (CR-13): 럭키비키 gen20 sense verified + 질문자 세대 등가 표현
    async with get_sessionmaker()() as db:
        t = (await db.execute(select(SlangTerm).where(SlangTerm.surface == "럭키비키"))).scalar_one()
        assert t.status == "verified"
    det = (await client.get(f"/api/dict/{ad['dictionary_entry_id']}", headers=asker["headers"])).json()["data"]
    assert any(e["phrase"] == "전화위복이네" and e["group"] == "gen50" for s in det["senses"] for e in s["equivalents"])
    sense = next(s for s in det["senses"] if s["group"] == "gen20")
    assert sense["meaning"].startswith("단톡에선") and sense["verified"]  # 뜻은 채택된 사람 답 (AI 잠정 답 아님)
    # 답변자 레벨 점수 +10, 인증됨
    me = (await client.get("/api/me", headers=answerer["headers"])).json()["data"]
    lv = next(x for x in me["levels"] if x["group"] == "gen20")
    assert lv["points"] == 10 and lv["certified"] is True and me["stats"]["adopted"] == 1


async def test_answer_requires_level_and_not_own(client, fake_llm):
    fake_llm.enabled = False
    asker, nobody = await signup(client), await signup(client)
    q = (
        await client.post(
            "/api/community/questions",
            json={"text": "'오운완'이 뭐예요?", "target_group_id": await gid(client, "gen20")},
            headers=asker["headers"],
        )
    ).json()["data"]
    r = await client.post(
        f"/api/community/questions/{q['id']}/answers", json={"text": "오늘 운동 완료"}, headers=nobody["headers"]
    )
    assert r.status_code == 403 and r.json()["error"]["code"] == "NOT_ELIGIBLE_ANSWERER"
    r = await client.post(
        f"/api/community/questions/{q['id']}/answers", json={"text": "자문자답"}, headers=asker["headers"]
    )
    assert r.status_code == 403


async def test_cold_start_routes_to_team_accounts(client, fake_llm):
    fake_llm.enabled = False
    async with get_sessionmaker()() as db:
        teams = list((await db.execute(select(User).where(User.is_team.is_(True)))).scalars())
    assert len(teams) >= 3  # 시드 팀 계정
    asker = await signup(client)
    q = (
        await client.post(
            "/api/community/questions",
            json={"text": "'중꺾마'가 뭐예요?", "target_group_id": await gid(client, "gen10")},
            headers=asker["headers"],
        )
    ).json()["data"]
    assert q["status"] == "open"


async def test_in_dictionary_short_circuits(client, fake_llm):
    asker = await signup(client)
    q = (
        await client.post(
            "/api/community/questions",
            json={"text": "'폼 미쳤다'가 무슨 뜻이에요?", "target_group_id": await gid(client, "gen20")},
            headers=asker["headers"],
        )
    ).json()["data"]
    assert q["in_dictionary"]["term"] == "폼 미쳤다" and q["status"] == "answered" and fake_llm.calls == 0


async def test_reports_suspend_after_three(client, fake_llm):
    fake_llm.enabled = False
    asker = await signup(client)
    bad = await signup(client)
    await _certify(client, bad)
    q = (
        await client.post(
            "/api/community/questions",
            json={"text": "'갓생'이 뭐예요?", "target_group_id": await gid(client, "gen20")},
            headers=asker["headers"],
        )
    ).json()["data"]
    a = (
        await client.post(
            f"/api/community/questions/{q['id']}/answers", json={"text": "몰라요 ㅋ"}, headers=bad["headers"]
        )
    ).json()["data"]
    # 신고 자격: 질문자 또는 그 집단 인증 회원 (아무 계정이나 신고 못 함)
    rogue = await signup(client)
    r = await client.post(f"/api/community/answers/{a['id']}/report", json={"reason": "x"}, headers=rogue["headers"])
    assert r.status_code == 403
    r2, r3 = await signup(client), await signup(client)
    await _certify(client, r2)
    await _certify(client, r3)
    reporters = [asker, r2, r3]
    for i, rep in enumerate(reporters):
        r = await client.post(
            f"/api/community/answers/{a['id']}/report", json={"reason": "성의 없음"}, headers=rep["headers"]
        )
        assert r.status_code == 200
        if i == 0:
            dup = await client.post(
                f"/api/community/answers/{a['id']}/report", json={"reason": "다시"}, headers=rep["headers"]
            )
            assert dup.status_code == 409
    me = (await client.get("/api/me", headers=bad["headers"])).json()["data"]
    lv = next(x for x in me["levels"] if x["group"] == "gen20")
    assert lv["points"] == -20 and lv["suspended_until"]
    q2 = (
        await client.post(
            "/api/community/questions",
            json={"text": "'킹받네'가 뭐예요?", "target_group_id": await gid(client, "gen20")},
            headers=asker["headers"],
        )
    ).json()["data"]
    r = await client.post(
        f"/api/community/questions/{q2['id']}/answers", json={"text": "화난다는 뜻"}, headers=bad["headers"]
    )
    assert r.status_code == 403 and r.json()["error"]["code"] == "NOT_ELIGIBLE_ANSWERER"


async def test_question_rate_limit(client, fake_llm, monkeypatch):
    from app.services import ratelimit
    from app.settings import get_settings

    fake_llm.enabled = False
    ratelimit.reset()
    monkeypatch.setattr(get_settings(), "RATE_QUESTIONS_PER_DAY", 2)
    u = await signup(client)
    g = await gid(client, "gen20")
    for i in range(2):
        assert (
            await client.post(
                "/api/community/questions",
                json={"text": f"'말{i}'이 뭐예요?", "target_group_id": g},
                headers=u["headers"],
            )
        ).status_code == 201
    r = await client.post(
        "/api/community/questions", json={"text": "'말9'가 뭐예요?", "target_group_id": g}, headers=u["headers"]
    )
    assert r.status_code == 429
    ratelimit.reset()
