"""카카오·Google OAuth 2.0 (S12, ADR-002). 앱 키가 설정돼야 동작한다 — 없으면 501 OAUTH_DISABLED.

흐름: 프런트가 authorize_url로 보냄 → 공급사가 redirect_uri?code=…로 돌려보냄 →
POST /auth/oauth/{provider} {code, redirect_uri} → 여기서 코드 교환 → 프로필 → 사용자 연결/생성.
"""

import secrets
import time
from dataclasses import dataclass
from urllib.parse import urlencode

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import api_error
from app.models import User
from app.security import TokenError, create_token, decode_token
from app.settings import get_settings

PROVIDERS = {
    "kakao": {
        "authorize": "https://kauth.kakao.com/oauth/authorize",
        "token": "https://kauth.kakao.com/oauth/token",
        "profile": "https://kapi.kakao.com/v2/user/me",
        "scope": "profile_nickname account_email",
    },
    "google": {
        "authorize": "https://accounts.google.com/o/oauth2/v2/auth",
        "token": "https://oauth2.googleapis.com/token",
        "profile": "https://openidconnect.googleapis.com/v1/userinfo",
        "scope": "openid email profile",
    },
}

# 테스트에서 httpx.MockTransport로 바꿔 끼운다
transport: httpx.AsyncBaseTransport | None = None


@dataclass
class Profile:
    sub: str
    email: str | None
    nickname: str


def _creds(provider: str) -> tuple[str, str]:
    s = get_settings()
    if provider not in PROVIDERS:
        raise api_error(404, "NOT_FOUND", "지원하지 않는 로그인 방식이에요")
    cid = getattr(s, f"OAUTH_{provider.upper()}_CLIENT_ID", "")
    secret = getattr(s, f"OAUTH_{provider.upper()}_CLIENT_SECRET", "")
    if not cid:
        raise api_error(
            501, "OAUTH_DISABLED", f"{provider} 로그인이 아직 설정되지 않았어요", "이메일로 로그인해 주세요"
        )
    return cid, secret


def authorize_url(provider: str, redirect_uri: str) -> str:
    cid, _ = _creds(provider)
    p = PROVIDERS[provider]
    q = {"client_id": cid, "redirect_uri": redirect_uri, "response_type": "code", "scope": p["scope"]}
    q["state"] = make_state(provider, redirect_uri)
    return f"{p['authorize']}?{urlencode(q)}"


def make_state(provider: str, redirect_uri: str) -> str:
    """CSRF 방지용 state: 공급사·redirect_uri에 묶인 10분짜리 서명 토큰 (서버에 저장하지 않음)."""
    return create_token(0, "oauth_state", 0, {"p": provider, "r": redirect_uri, "n": secrets.token_urlsafe(8)})


# 사용한 state (1회용). 단일 프로세스 메모리, 10분 TTL — 여러 대로 늘리면 Redis로
_used_states: dict[str, float] = {}


def check_state(state: str, provider: str, redirect_uri: str) -> None:
    try:
        data = decode_token(state, "oauth_state")
    except TokenError as e:
        raise api_error(400, "INVALID_TOKEN", "로그인 요청이 만료됐어요. 다시 시도해 주세요") from e
    if data.get("p") != provider or data.get("r") != redirect_uri:
        raise api_error(400, "INVALID_TOKEN", "로그인 요청이 일치하지 않아요")
    now = time.time()
    for k in [k for k, exp in _used_states.items() if exp < now]:
        _used_states.pop(k, None)
    nonce = str(data.get("n"))
    if nonce in _used_states:
        raise api_error(400, "INVALID_TOKEN", "이미 사용한 로그인 요청이에요. 다시 시도해 주세요")
    _used_states[nonce] = float(data.get("exp", now + 600))


async def fetch_profile(provider: str, code: str, redirect_uri: str) -> Profile:
    cid, secret = _creds(provider)
    p = PROVIDERS[provider]
    data = {"grant_type": "authorization_code", "client_id": cid, "redirect_uri": redirect_uri, "code": code}
    if secret:
        data["client_secret"] = secret
    try:
        async with httpx.AsyncClient(timeout=10, transport=transport) as c:
            tok = await c.post(p["token"], data=data)
            if tok.status_code != 200:
                raise api_error(
                    401, "OAUTH_FAILED", "소셜 로그인 인증에 실패했어요", "다시 시도하거나 이메일로 로그인해 주세요"
                )
            access = tok.json().get("access_token")
            prof = await c.get(p["profile"], headers={"Authorization": f"Bearer {access}"})
            if prof.status_code != 200:
                raise api_error(401, "OAUTH_FAILED", "소셜 계정 정보를 가져오지 못했어요")
            j = prof.json()
    except httpx.HTTPError as e:
        raise api_error(502, "OAUTH_FAILED", "소셜 로그인 서버에 연결하지 못했어요") from e
    if provider == "kakao":
        acc = j.get("kakao_account") or {}
        nick = (
            (acc.get("profile") or {}).get("nickname") or (j.get("properties") or {}).get("nickname") or "카카오 사용자"
        )
        return Profile(
            sub=str(j["id"]), email=acc.get("email") if acc.get("is_email_verified") else None, nickname=nick
        )
    return Profile(
        sub=str(j["sub"]),
        email=j.get("email") if j.get("email_verified") else None,
        nickname=j.get("name") or "Google 사용자",
    )


async def login_or_create(db: AsyncSession, provider: str, prof: Profile) -> User:
    user = (
        await db.execute(select(User).where(User.oauth_provider == provider, User.oauth_sub == prof.sub))
    ).scalar_one_or_none()
    if user is None and prof.email:
        # 같은 이메일(인증된)로 가입한 계정이 있으면 연결
        user = (await db.execute(select(User).where(func.lower(User.email) == prof.email.lower()))).scalar_one_or_none()
        if user is not None:
            user.oauth_provider, user.oauth_sub = provider, prof.sub
            if user.email_verified_at is None:
                # 이메일 인증을 안 한 계정 = 그 주소의 주인이 만든 계정이라는 보장이 없다 (선점 공격, QA2-7).
                # 인증된 소셜 신원이 주인이므로 기존 비밀번호·세션과, 선점자가 미리 바꿔 둔 설정을 모두 초기화한다.
                user.password_hash = None
                user.token_version += 1
                user.email_verified_at = func.now()
                user.save_original = False
                user.notify = {"learn": True, "learn_time": "09:00", "transcribe": True, "answer": True}
                user.my_groups, user.target_groups = [], []
                user.my_group_id = user.target_group_id = None
                user.nickname = prof.nickname[:40]
    if user is None:
        user = User(
            email=prof.email,
            oauth_provider=provider,
            oauth_sub=prof.sub,
            nickname=prof.nickname[:40],
            my_groups=[],
            target_groups=[],
            email_verified_at=func.now() if prof.email else None,
        )
        db.add(user)
    await db.commit()
    await db.refresh(user)
    return user
