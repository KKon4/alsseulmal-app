"""QA(Phase 2) 발견 사항 회귀 테스트 — 퀴즈 우회, 검증 권한·등가 표현, 임베딩 작업, 체험 동시성,
OAuth 선점, 예산 가드 범위, 질문 표현·채택 내용, 빈 입력, 닫힌 질문, 로그인 한도, 전사문 보관, LOS-4 전수."""

import asyncio
import json
import logging

from sqlalchemy import select

from app.db import get_sessionmaker
from app.models import Job, SlangTerm, TermEmbedding
from app.services import budget
from app.settings import get_settings
from tests.conftest import CODE2ID, tr_body
from tests.helpers import gid, set_groups, signup, walk
from tests.test_v2_community import _certify

PROV = {
    "term": "",
    "known": True,
    "meaning": "AI가 지어낸 뜻",
    "origin": "밈",
    "as_my_group": "AI 등가",
    "confidence": 0.3,
}


async def _quiz(client, u, group="gen50"):
    return (await client.get("/api/me/quiz", params={"group": group}, headers=u["headers"])).json()["data"]


async def test_quiz_duplicates_and_token_reuse_rejected(client):
    u = await signup(client)
    quiz = await _quiz(client, u)
    q0 = quiz["questions"][0]
    rows = (await client.get("/api/dict", params={"q": q0["term"], "group": "gen50"}, headers=u["headers"])).json()[
        "data"
    ]
    right = next(r["meaning"] for r in rows if r["term"] == q0["term"])
    dup = [{"id": q0["id"], "choice": right}] * 6
    r = await client.post(
        "/api/me/quiz", json={"group": "gen50", "quiz_token": quiz["quiz_token"], "answers": dup}, headers=u["headers"]
    )
    assert r.status_code == 400  # 받은 5문항에 한 번씩만
    fake = [{"id": 999999, "choice": "x"}] + [{"id": q["id"], "choice": "x"} for q in quiz["questions"][1:]]
    r = await client.post(
        "/api/me/quiz", json={"group": "gen50", "quiz_token": quiz["quiz_token"], "answers": fake}, headers=u["headers"]
    )
    assert r.status_code == 400  # 발급 안 한 문항
    ok = [{"id": q["id"], "choice": "x"} for q in quiz["questions"]]
    body = {"group": "gen50", "quiz_token": quiz["quiz_token"], "answers": ok}
    assert (await client.post("/api/me/quiz", json=body, headers=u["headers"])).status_code == 200
    r = await client.post("/api/me/quiz", json=body, headers=u["headers"])
    assert r.status_code == 409  # 1회용
    other = await signup(client)
    r = await client.post("/api/me/quiz", json=body, headers=other["headers"])
    assert r.status_code == 400  # 남의 토큰


async def test_quiz_attempt_limit_per_day(client):
    u = await signup(client)
    for _ in range(3):
        quiz = await _quiz(client, u)
        await client.post(
            "/api/me/quiz",
            json={
                "group": "gen50",
                "quiz_token": quiz["quiz_token"],
                "answers": [{"id": q["id"], "choice": "x"} for q in quiz["questions"]],
            },
            headers=u["headers"],
        )
    r = await client.get("/api/me/quiz", params={"group": "gen50"}, headers=u["headers"])
    assert r.status_code == 429


async def test_verify_requires_certified_and_agreed_equivalent(client, fake_llm):
    fake_llm.responder = lambda n, p: {
        "phrase": "아 진짜 짜증나네",
        "meaning": "약 올라 화남",
        "mood": "불만",
        "key_terms": ["킹받쥬"],
    }
    a = await signup(client)
    await set_groups(client, a["headers"])
    tid = (await client.post("/api/translate", json=tr_body("킹받쥬 오늘 회의"), headers=a["headers"])).json()["data"][
        "id"
    ]
    assert (await client.post(f"/api/translate/{tid}/save", headers=a["headers"])).status_code == 202
    claimer = await signup(client)
    await set_groups(client, claimer["headers"], my=("gen20", ["org_new"]))  # 자기 신고 소속
    assert (await client.get("/api/admin/candidates", headers=claimer["headers"])).json()["data"] == []
    v1, v2 = await signup(client), await signup(client)
    for v in (v1, v2):
        assert (await _certify(client, v, "gen20"))["passed"]
    c = next(
        x
        for x in (await client.get("/api/admin/candidates", headers=v1["headers"])).json()["data"]
        if x["term"] == "킹받쥬"
    )
    r = await client.post(
        f"/api/admin/candidates/{c['sense_id']}/vote", json={"vote": "use"}, headers=claimer["headers"]
    )
    assert r.status_code == 403
    # 두 사람이 '쓴다'지만 등가 표현 문구가 다르면 문구는 바뀌지 않는다
    await client.post(
        f"/api/admin/candidates/{c['sense_id']}/vote",
        json={"vote": "use", "equivalent": "임의로 바꾼 문장"},
        headers=v1["headers"],
    )
    res = (
        await client.post(
            f"/api/admin/candidates/{c['sense_id']}/vote",
            json={"vote": "use", "equivalent": "다른 문장"},
            headers=v2["headers"],
        )
    ).json()["data"]
    assert all(e["phrase"] not in ("임의로 바꾼 문장", "다른 문장") for e in res["equivalents"])
    async with get_sessionmaker()() as db:
        t = await db.get(SlangTerm, c["term_id"])
        job = (await db.execute(select(Job).where(Job.kind == "embed").order_by(Job.id.desc()))).scalars().first()
        emb = (await db.execute(select(TermEmbedding).where(TermEmbedding.term_id == c["term_id"]))).first()
    assert t.status == "verified" and job.status == "done" and emb is not None  # verified → 임베딩 작업이 실제로 돈다


async def test_adopt_term_from_llm_content_from_human_and_embed_runs(client, fake_llm):
    fake_llm.responder = lambda n, p: {**PROV, "term": "쀼쀼"}
    asker, ans = await signup(client), await signup(client)
    await set_groups(client, asker["headers"])
    assert (await _certify(client, ans))["passed"]
    q = (
        await client.post(
            "/api/community/questions",
            json={"text": "요즘 애들이 쓰는 쀼쀼 무슨 뜻이에요?", "target_group_id": CODE2ID["gen20"]},
            headers=asker["headers"],
        )
    ).json()["data"]
    assert q["term"] == "쀼쀼"  # 따옴표가 없으면 LLM이 질문에서 뽑은 표현 (첫 어절 '요즘' 아님)
    a = (
        await client.post(
            f"/api/community/questions/{q['id']}/answers",
            json={"text": "맞아요. 쀼쀼는 부부를 귀엽게 부르는 말이에요."},
            headers=ans["headers"],
        )
    ).json()["data"]
    ad = (await client.post(f"/api/community/answers/{a['id']}/adopt", headers=asker["headers"])).json()["data"]
    det = (await client.get(f"/api/dict/{ad['dictionary_entry_id']}", headers=asker["headers"])).json()["data"]
    s = next(x for x in det["senses"] if x["group"] == "gen20")
    assert "부부" in s["meaning"] and "AI가 지어낸" not in s["meaning"]
    assert all(e["phrase"] != "AI 등가" for e in s["equivalents"])  # AI 잠정 답은 사전에 안 들어감
    async with get_sessionmaker()() as db:
        emb = (
            await db.execute(select(TermEmbedding).where(TermEmbedding.term_id == ad["dictionary_entry_id"]))
        ).first()
    assert emb is not None
    # 채택 끝난 질문에는 더 답할 수 없다
    r = await client.post(
        f"/api/community/questions/{q['id']}/answers", json={"text": "늦은 답"}, headers=ans["headers"]
    )
    assert r.status_code == 409


async def test_no_term_no_dictionary_entry(client, fake_llm):
    fake_llm.enabled = False
    asker, ans = await signup(client), await signup(client)
    assert (await _certify(client, ans))["passed"]
    q = (
        await client.post(
            "/api/community/questions",
            json={"text": "요즘 애들이 쓰는 말 뭐가 있어요?", "target_group_id": CODE2ID["gen20"]},
            headers=asker["headers"],
        )
    ).json()["data"]
    assert q["term"] is None
    a = (
        await client.post(
            f"/api/community/questions/{q['id']}/answers", json={"text": "여러 가지가 있어요"}, headers=ans["headers"]
        )
    ).json()["data"]
    ad = (await client.post(f"/api/community/answers/{a['id']}/adopt", headers=asker["headers"])).json()["data"]
    assert ad["dictionary_entry_id"] is None and ad["reward"] == 10


async def test_trial_limit_parallel(anon, fake_llm):
    orig = fake_llm.complete_json

    async def slow(prompt, **kw):
        await asyncio.sleep(0.3)
        return await orig(prompt, **kw)

    fake_llm.complete_json = slow  # type: ignore[method-assign]
    fake_llm.responder = lambda n, p: {"phrase": "오늘 잘했네", "meaning": "칭찬", "mood": "칭찬"}
    h = {"X-Trial-Token": "qa2-parallel-000002"}
    rs = await asyncio.gather(
        *[anon.post("/api/translate", json=tr_body("오늘 회의 진짜 잘 끝났다"), headers=h) for _ in range(8)]
    )
    assert sum(1 for r in rs if r.status_code == 200) == get_settings().TRIAL_FREE_TRANSLATIONS


async def test_budget_guard_covers_all_llm_paths(client, fake_llm, monkeypatch):
    async def yes(db):
        return True

    monkeypatch.setattr(budget, "exceeded", yes)
    fake_llm.responder = lambda n, p: PROV
    await client.post(
        "/api/context",
        json={
            "text": "다음 분기에 다시 얘기해 봅시다",
            "src_group_ids": [CODE2ID["gen50"]],
            "tgt_group_ids": [CODE2ID["gen20"]],
        },
    )
    await client.post(
        "/api/community/questions", json={"text": "'뿌링뿌링'이 뭐예요?", "target_group_id": CODE2ID["gen20"]}
    )
    tid = (await client.post("/api/translate", json=tr_body("폼 미쳤다 오늘 찢었음"))).json()["data"]["id"]
    await client.post(f"/api/translate/{tid}/save")
    assert fake_llm.prompts == []  # 해설·잠정 답·카드 생성 모두 LLM 미호출


async def test_emoji_only_is_validation_error(client, fake_llm):
    r = await client.post("/api/translate", json=tr_body("😀😀😀"))
    assert r.status_code == 400 and r.json()["error"]["code"] == "VALIDATION_ERROR" and not fake_llm.prompts
    r = await client.post("/api/translate", json=tr_body("ㅋㅋㅋㅋ"))
    assert r.status_code == 400


async def test_login_rate_limit(anon, monkeypatch):
    monkeypatch.setattr(get_settings(), "LOGIN_ATTEMPTS_PER_10MIN", 3)
    for _ in range(3):
        await anon.post("/api/auth/login", json={"email": "nobody@test.local", "password": "wrong-pass"})
    r = await anon.post("/api/auth/login", json={"email": "nobody@test.local", "password": "wrong-pass"})
    assert r.status_code == 429 and int(r.headers["Retry-After"]) >= 1


async def test_transcript_delivered_once(client, monkeypatch):
    import io

    from app.services import stt_service
    from tests.test_v2_misc import _wav

    monkeypatch.setattr(get_settings(), "STT_PROVIDER", "local")

    async def fake(data: bytes, name: str, lang: str = "ko") -> str:
        return "회의에서 한 말 원문"

    monkeypatch.setattr(stt_service, "transcribe", fake)
    r = await client.post("/api/stt/upload", files={"audio": ("a.wav", io.BytesIO(_wav(1)), "audio/wav")})
    jid = r.json()["data"]["job_id"]
    first = (await client.get(f"/api/jobs/{jid}")).json()["data"]
    assert first["result"]["text"] == "회의에서 한 말 원문"
    second = (await client.get(f"/api/jobs/{jid}")).json()["data"]
    assert "text" not in (second["result"] or {})  # 전사문(원문)은 한 번 건넨 뒤 지운다


async def test_los4_answerer_side_full_walk(client, fake_llm, caplog):
    caplog.set_level(logging.INFO)
    fake_llm.responder = lambda n, p: PROV
    asker = await signup(client, "질문자닉QA2")
    await set_groups(client, asker["headers"])
    ans = await signup(client, "답변자QA2")
    assert (await _certify(client, ans))["passed"]
    reps = [await signup(client) for _ in range(2)]
    for r in reps:
        await _certify(client, r)
    caplog.clear()
    q = (
        await client.post(
            "/api/community/questions",
            json={"text": "'퀘퀘퀘'가 뭐예요?", "target_group_id": await gid(client, "gen20")},
            headers=asker["headers"],
        )
    ).json()["data"]
    seen = [
        (await client.get("/api/community/questions", params={"scope": "open"}, headers=ans["headers"])).json(),
        (await client.get("/api/community/questions", params={"scope": "inbox"}, headers=ans["headers"])).json(),
    ]
    a = await client.post(
        f"/api/community/questions/{q['id']}/answers", json={"text": "퀘퀘퀘는 웃음 소리"}, headers=ans["headers"]
    )
    seen.append(a.json())
    aid = a.json()["data"]["id"]
    await client.post(f"/api/community/answers/{aid}/adopt", headers=asker["headers"])
    for r in reps:
        await client.post(f"/api/community/answers/{aid}/report", json={"reason": "x"}, headers=r["headers"])
    seen.append((await client.get(f"/api/community/questions/{q['id']}", headers=ans["headers"])).json())
    seen.append((await client.get("/api/notifications", headers=ans["headers"])).json())
    seen.append((await client.get("/api/me", headers=ans["headers"])).json())
    for r in reps:
        seen.append((await client.get(f"/api/community/questions/{q['id']}", headers=r["headers"])).json())
    forbidden = {asker["email"], asker["user"]["nickname"]}
    for payload in seen:
        for k, v in walk(payload):
            assert k not in ("asker_id", "asker"), (k, v)
            assert not (isinstance(v, str) and any(f in v for f in forbidden)), v
            assert not (k.endswith("user_id") and v == asker["user"]["id"]), (k, v)
    for rec in caplog.records:
        msg = rec.getMessage()
        assert asker["email"] not in msg and asker["user"]["nickname"] not in msg, msg
        try:
            d = json.loads(msg)
        except ValueError:
            continue
        assert asker["user"]["id"] not in [d.get("user"), d.get("user_id"), d.get("asker")], msg


async def test_quiz_parallel_single_use_and_daily_limit(client):
    u = await signup(client)
    quiz = await _quiz(client, u)
    body = {
        "group": "gen50",
        "quiz_token": quiz["quiz_token"],
        "answers": [{"id": q["id"], "choice": "x"} for q in quiz["questions"]],
    }
    rs = await asyncio.gather(*[client.post("/api/me/quiz", json=body, headers=u["headers"]) for _ in range(6)])
    assert sum(1 for r in rs if r.status_code == 200) == 1  # 같은 토큰 동시 제출도 한 번만
    v = await signup(client)
    quizzes = [await _quiz(client, v) for _ in range(3)]  # 발급은 하루 3회까지
    assert (await client.get("/api/me/quiz", params={"group": "gen50"}, headers=v["headers"])).status_code in (200, 429)
    bodies = [
        {
            "group": "gen50",
            "quiz_token": z["quiz_token"],
            "answers": [{"id": q["id"], "choice": "x"} for q in z["questions"]],
        }
        for z in quizzes
    ]
    rs = await asyncio.gather(*[client.post("/api/me/quiz", json=b, headers=v["headers"]) for b in bodies + bodies])
    assert sum(1 for r in rs if r.status_code == 200) <= 3


async def test_adopt_does_not_overwrite_seed_meaning(client, fake_llm):
    fake_llm.enabled = False
    asker, ans = await signup(client), await signup(client)
    await set_groups(client, asker["headers"])
    assert (await _certify(client, ans))["passed"]
    q = (
        await client.post(
            "/api/community/questions",
            json={"text": "'폼 미쳤다'가 뭐예요?", "target_group_id": CODE2ID["gen20"]},
            headers=asker["headers"],
        )
    ).json()["data"]
    assert q["in_dictionary"]
    a = (
        await client.post(
            f"/api/community/questions/{q['id']}/answers",
            json={"text": "그냥 아무 뜻 없는 말이에요."},
            headers=ans["headers"],
        )
    ).json()["data"]
    ad = (await client.post(f"/api/community/answers/{a['id']}/adopt", headers=asker["headers"])).json()["data"]
    det = (await client.get(f"/api/dict/{ad['dictionary_entry_id']}", headers=asker["headers"])).json()["data"]
    s = next(x for x in det["senses"] if x["group"] == "gen20")
    assert s["meaning"] == "실력·상태가 최고조다"  # 시드 뜻은 그대로


async def test_housekeeping_recovers_stuck_running_job(client, fake_llm):
    from datetime import UTC, datetime, timedelta

    from app.ai.llm import LLMTimeout
    from app.services import jobs as jobs_mod

    fake_llm.responder = lambda n, p: (
        {"phrase": "오늘 물이 올랐네", "meaning": "칭찬", "mood": "칭찬"} if n == "translate" else LLMTimeout("x")
    )
    tid = (await client.post("/api/translate", json=tr_body("폼 미쳤다 오늘 찢었음"))).json()["data"]["id"]
    job_id = (await client.post(f"/api/translate/{tid}/save")).json()["data"]["job_id"]
    async with get_sessionmaker()() as db:
        j = await db.get(Job, job_id)
        j.status, j.finished_at, j.result = "running", None, None  # 재시작으로 멈춘 상태 흉내
        j.created_at = datetime.now(UTC) - timedelta(minutes=30)
        await db.commit()
        await jobs_mod.housekeeping(db)
    async with get_sessionmaker()() as db:
        assert (await db.get(Job, job_id)).status == "done"


async def test_can_report_flag_matches_server_rule(client, fake_llm):
    """퀴즈만 통과한 인증 회원(아직 채택 0회)도 신고 가능 — UI는 서버가 준 can_report만 본다 (QA2 프런트 1)."""
    fake_llm.enabled = False
    asker, ans, quizzer, stranger = [await signup(client) for _ in range(4)]
    for u in (ans, quizzer):
        assert (await _certify(client, u))["passed"]
    q = (
        await client.post(
            "/api/community/questions",
            json={"text": "'뽀짝'이 뭐예요?", "target_group_id": CODE2ID["gen20"]},
            headers=asker["headers"],
        )
    ).json()["data"]
    aid = (
        await client.post(
            f"/api/community/questions/{q['id']}/answers", json={"text": "작고 귀엽다는 말"}, headers=ans["headers"]
        )
    ).json()["data"]["id"]

    async def flag(u):
        d = (await client.get(f"/api/community/questions/{q['id']}", headers=u["headers"])).json()["data"]
        return next(a["can_report"] for a in d["answers"] if a["id"] == aid)

    assert await flag(asker) and await flag(quizzer)  # 질문자, 퀴즈 통과 회원(채택 0회)
    assert not await flag(stranger) and not await flag(ans)  # 미인증, 자기 답
    assert (
        await client.post(f"/api/community/answers/{aid}/report", json={"reason": "x"}, headers=quizzer["headers"])
    ).status_code == 200
    assert not await flag(quizzer)  # 이미 신고함
