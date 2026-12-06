"""카카오·Google OAuth: 키 없으면 501, 있으면 코드 교환 → 사용자 생성/연결 (공급사는 MockTransport)."""

from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from app.services import oauth
from app.settings import get_settings


def _mock(provider_json: dict, token_status: int = 200) -> httpx.MockTransport:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/token"):
            body = dict(x.split("=") for x in req.content.decode().split("&"))
            assert body["grant_type"] == "authorization_code" and body["code"] == "the-code"
            return httpx.Response(token_status, json={"access_token": "at-1"})
        assert req.headers["Authorization"] == "Bearer at-1"
        return httpx.Response(200, json=provider_json)

    return httpx.MockTransport(handler)


@pytest.fixture
def configured(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "OAUTH_KAKAO_CLIENT_ID", "kakao-id")
    monkeypatch.setattr(s, "OAUTH_GOOGLE_CLIENT_ID", "google-id")
    monkeypatch.setattr(s, "OAUTH_GOOGLE_CLIENT_SECRET", "google-secret")
    yield
    oauth.transport = None


async def test_disabled_without_keys(anon):
    r = await anon.post(
        "/api/auth/oauth/kakao", json={"code": "x", "redirect_uri": "http://x/oauth/kakao", "state": "s"}
    )
    assert r.status_code == 501 and r.json()["error"]["code"] == "OAUTH_DISABLED"
    r = await anon.get("/api/auth/oauth/google/url", params={"redirect_uri": "http://localhost:5173/oauth/google"})
    assert r.status_code == 501


async def test_kakao_creates_user_then_logs_in_same(anon, configured):
    r = await anon.get("/api/auth/oauth/kakao/url", params={"redirect_uri": "http://x/oauth/kakao"})
    url = r.json()["data"]["url"]
    assert url.startswith("https://kauth.kakao.com/oauth/authorize?") and "client_id=kakao-id" in url
    state = parse_qs(urlparse(url).query)["state"][0]
    profile = {
        "id": 777,
        "kakao_account": {"email": "k@kakao.test", "is_email_verified": True, "profile": {"nickname": "카카오지우"}},
    }
    oauth.transport = _mock(profile)
    body = {"code": "the-code", "redirect_uri": "http://x/oauth/kakao", "state": state}
    a = (await anon.post("/api/auth/oauth/kakao", json=body)).json()["data"]
    assert a["user"]["nickname"] == "카카오지우" and a["user"]["email_verified"] is True and a["tokens"]["access_token"]
    again = await anon.post("/api/auth/oauth/kakao", json=body)
    assert again.status_code == 400  # state는 1회용
    r2 = await anon.get("/api/auth/oauth/kakao/url", params={"redirect_uri": "http://x/oauth/kakao"})
    state2 = parse_qs(urlparse(r2.json()["data"]["url"]).query)["state"][0]
    b = (await anon.post("/api/auth/oauth/kakao", json={**body, "state": state2})).json()["data"]
    assert b["user"]["id"] == a["user"]["id"]
    body = {**body, "state": state2}
    # state가 다른 redirect_uri용이거나 위조면 거절 (CSRF)
    bad = await anon.post("/api/auth/oauth/kakao", json={**body, "redirect_uri": "http://evil/oauth/kakao"})
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "INVALID_TOKEN"
    bad = await anon.post("/api/auth/oauth/kakao", json={**body, "state": "forged"})
    assert bad.status_code == 400


def _gbody(redirect: str = "http://x/oauth/google") -> dict:
    return {"code": "the-code", "redirect_uri": redirect, "state": oauth.make_state("google", redirect)}


async def test_google_links_existing_email_account(anon, configured):
    r = await anon.post("/api/auth/signup", json={"email": "link@test.local", "password": "password123"})
    uid = r.json()["data"]["user"]["id"]
    token = r.json()["data"]["tokens"]["access_token"]
    oauth.transport = _mock({"sub": "g-1", "email": "LINK@test.local", "email_verified": True, "name": "링크"})
    a = (await anon.post("/api/auth/oauth/google", json=_gbody())).json()["data"]
    assert a["user"]["id"] == uid
    # 이메일 인증 안 된 기존 계정(선점 가능)을 연결하면 기존 비밀번호·세션 무효 (QA2-7)
    assert (
        await anon.post("/api/auth/login", json={"email": "link@test.local", "password": "password123"})
    ).status_code == 401
    assert (await anon.get("/api/me", headers={"Authorization": f"Bearer {token}"})).status_code == 401


async def test_link_resets_squatter_settings(anon, configured):
    r = await anon.post(
        "/api/auth/signup", json={"email": "squat@test.local", "password": "password123", "nickname": "선점자"}
    )
    h = {"Authorization": f"Bearer {r.json()['data']['tokens']['access_token']}"}
    await anon.patch("/api/me/settings", json={"save_original": True}, headers=h)
    oauth.transport = _mock({"sub": "g-2", "email": "squat@test.local", "email_verified": True, "name": "진짜주인"})
    a = (await anon.post("/api/auth/oauth/google", json=_gbody())).json()["data"]
    assert a["user"]["save_original"] is False and a["user"]["nickname"] == "진짜주인"


async def test_provider_failure_is_401(anon, configured):
    oauth.transport = _mock({}, token_status=400)
    r = await anon.post("/api/auth/oauth/google", json=_gbody())
    assert r.status_code == 401 and r.json()["error"]["code"] == "OAUTH_FAILED"
