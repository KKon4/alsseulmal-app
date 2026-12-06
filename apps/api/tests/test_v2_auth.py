"""S12 가입·로그인·토큰·비밀번호 재설정, 체험 3회."""

from tests.helpers import gid, signup


async def test_signup_login_me_refresh_logout(client):
    u = await signup(client, "지우")
    assert u["user"]["nickname"] == "지우" and u["user"]["email_verified"] is False
    assert u["dev_link"] and "/verify?token=" in u["dev_link"]
    me = await client.get("/api/me", headers=u["headers"])
    assert me.status_code == 200 and me.json()["data"]["id"] == u["user"]["id"]
    # 로그인
    r = await client.post("/api/auth/login", json={"email": u["email"], "password": "password123"})
    assert r.status_code == 200
    bad = await client.post("/api/auth/login", json={"email": u["email"], "password": "wrong-pass"})
    assert bad.status_code == 401 and bad.json()["error"]["code"] == "INVALID_CREDENTIALS"
    # refresh
    r = await client.post("/api/auth/refresh", json={"refresh_token": u["tokens"]["refresh_token"]})
    assert r.status_code == 200 and r.json()["data"]["access_token"]
    # 로그아웃 → 기존 토큰 무효
    assert (await client.post("/api/auth/logout", headers=u["headers"])).status_code == 200
    assert (await client.get("/api/me", headers=u["headers"])).status_code == 401
    r = await client.post("/api/auth/refresh", json={"refresh_token": u["tokens"]["refresh_token"]})
    assert r.status_code == 401


async def test_duplicate_email_and_validation(client):
    u = await signup(client)
    r = await client.post("/api/auth/signup", json={"email": u["email"].upper(), "password": "password123"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "EMAIL_TAKEN"
    r = await client.post("/api/auth/signup", json={"email": "x@y.z", "password": "short"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_verify_email_and_password_reset(client):
    u = await signup(client)
    token = u["dev_link"].split("token=")[1]
    r = await client.post("/api/auth/verify", json={"token": token})
    assert r.json()["data"]["email_verified"] is True
    r = await client.post("/api/auth/password/forgot", json={"email": u["email"]})
    link = r.json()["data"]["dev_link"]
    # 없는 이메일도 같은 응답 (가입 여부 비노출)
    r2 = await client.post("/api/auth/password/forgot", json={"email": "nobody@test.local"})
    assert r2.status_code == 200 and r2.json()["data"]["ok"] is True
    r = await client.post(
        "/api/auth/password/reset", json={"token": link.split("token=")[1], "password": "newpassword1"}
    )
    assert r.status_code == 200
    assert (await client.get("/api/me", headers=u["headers"])).status_code == 401  # 기존 세션 무효
    r = await client.post("/api/auth/login", json={"email": u["email"], "password": "newpassword1"})
    assert r.status_code == 200
    # 같은 재설정 링크 재사용 불가
    r = await client.post("/api/auth/password/reset", json={"token": link.split("token=")[1], "password": "another12"})
    assert r.status_code == 400


async def test_protected_routes_need_login(anon):
    client = anon
    for method, path in [
        ("get", "/api/me"),
        ("get", "/api/cards/today"),
        ("get", "/api/dict"),
        ("post", "/api/context"),
    ]:
        r = await getattr(client, method)(path) if method == "get" else await client.post(path, json={})
        assert r.status_code in (401, 422), path
    assert (await client.get("/api/me")).json()["error"]["code"] == "UNAUTHORIZED"


async def test_trial_three_translations_then_exhausted(anon, fake_llm):
    client = anon
    g20, g50 = await gid(client, "gen20"), await gid(client, "gen50")
    h = {"X-Trial-Token": "trial-device-000001"}
    body = {"text": "폼 미쳤다", "src_group_ids": [g20], "tgt_group_ids": [g50]}
    for _ in range(3):
        r = await client.post("/api/translate", json=body, headers=h)
        assert r.status_code == 200, r.text
    r = await client.post("/api/translate", json=body, headers=h)
    assert r.status_code == 403 and r.json()["error"]["code"] == "TRIAL_EXHAUSTED"
    # 체험 사용자는 저장 불가 (로그인 필요)
    tid = (await client.post("/api/translate", json=body, headers={"X-Trial-Token": "trial-device-000002"})).json()[
        "data"
    ]["id"]
    assert (await client.post(f"/api/translate/{tid}/save", headers=h)).status_code == 401


async def test_trial_translations_claimed_on_signup(anon, fake_llm):
    g20, g50 = await gid(anon, "gen20"), await gid(anon, "gen50")
    h = {"X-Trial-Token": "trial-claim-000001"}
    tid = (
        await anon.post(
            "/api/translate", json={"text": "폼 미쳤다", "src_group_ids": [g20], "tgt_group_ids": [g50]}, headers=h
        )
    ).json()["data"]["id"]
    r = await anon.post("/api/auth/signup", json={"email": "claim@test.local", "password": "password123"}, headers=h)
    auth = {"Authorization": f"Bearer {r.json()['data']['tokens']['access_token']}"}
    assert (await anon.get(f"/api/translate/{tid}", headers=auth)).status_code == 200
    assert (await anon.post(f"/api/translate/{tid}/save", headers=auth)).status_code == 202


async def test_me_next_level_and_typed_notify(client):
    me = (await client.get("/api/me")).json()["data"]
    assert me["notify"] == {
        "learn": True,
        "learn_time": "09:00",
        "transcribe": True,
        "answer": True,
        "os": False,
        "snooze_until": None,
        # 11주차 피벗(ADR-015): 기한 알림·시각·시즌 알림
        "deadline": True,
        "deadline_time": "09:00",
        "season": True,
    }
    r = await client.patch("/api/me/settings", json={"notify": {"learn_time": "25:00"}})
    assert r.status_code == 422 and r.json()["error"]["code"] == "VALIDATION_ERROR"
    today = (await client.get("/api/cards/today")).json()["data"]
    assert today["goal"] == 5
