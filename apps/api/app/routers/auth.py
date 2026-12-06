from fastapi import APIRouter, Depends, Header, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth_deps import current_user
from app.db import get_db
from app.errors import api_error
from app.models import User
from app.schemas import (
    AuthOut,
    DevLinkOut,
    Envelope,
    ForgotIn,
    LoginIn,
    MeOut,
    OAuthIn,
    OAuthUrlOut,
    OkOut,
    RefreshIn,
    ResetIn,
    SignupIn,
    TokenIn,
    Tokens,
)
from app.services import auth_service, me_service, oauth, ratelimit
from app.settings import get_settings

router = APIRouter(prefix="/auth", tags=["auth"])


def _dev(link: str | None) -> str | None:
    s = get_settings()
    return link if (s.APP_ENV == "dev" and s.MAIL_PROVIDER == "console") else None


@router.post("/signup", status_code=201)
async def signup(
    body: SignupIn, db: AsyncSession = Depends(get_db), x_trial_token: str | None = Header(default=None)
) -> Envelope[AuthOut]:
    if not body.agree_terms:
        raise api_error(400, "VALIDATION_ERROR", "필수 약관에 동의해 주세요", "agree_terms")
    user, link = await auth_service.signup(db, body.email, body.password, body.nickname)
    await auth_service.claim_trial(db, user, x_trial_token)
    return Envelope(
        data=AuthOut(user=await me_service.me_out(db, user), tokens=auth_service.issue(user), dev_link=_dev(link))
    )


@router.post("/login")
async def login(
    body: LoginIn,
    request: Request,
    db: AsyncSession = Depends(get_db),
    x_trial_token: str | None = Header(default=None),
) -> Envelope[AuthOut]:
    key = f"{body.email.strip().lower()}|{request.client.host if request.client else '?'}"
    try:  # 비밀번호 대입 방지
        ratelimit.check("login", key, get_settings().LOGIN_ATTEMPTS_PER_10MIN, 600)
    except ratelimit.RateLimited as e:
        raise api_error(
            429,
            "RATE_LIMITED",
            "로그인 시도가 너무 많아요",
            "잠시 후 다시 시도해 주세요",
            {"Retry-After": str(e.retry_after)},
        ) from e
    user = await auth_service.login(db, body.email, body.password)
    await auth_service.claim_trial(db, user, x_trial_token)
    return Envelope(data=AuthOut(user=await me_service.me_out(db, user), tokens=auth_service.issue(user)))


@router.post("/refresh")
async def refresh(body: RefreshIn, db: AsyncSession = Depends(get_db)) -> Envelope[Tokens]:
    return Envelope(data=await auth_service.refresh(db, body.refresh_token))


@router.post("/logout")
async def logout(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> Envelope[OkOut]:
    await auth_service.logout(db, user)
    return Envelope(data=OkOut())


@router.post("/verify")
async def verify(body: TokenIn, db: AsyncSession = Depends(get_db)) -> Envelope[MeOut]:
    user = await auth_service.verify_email(db, body.token)
    return Envelope(data=await me_service.me_out(db, user))


@router.post("/verify/resend")
async def resend(user: User = Depends(current_user)) -> Envelope[DevLinkOut]:
    link = await auth_service.send_verify(user)
    return Envelope(data=DevLinkOut(dev_link=_dev(link)))


@router.post("/password/forgot")
async def forgot(body: ForgotIn, db: AsyncSession = Depends(get_db)) -> Envelope[DevLinkOut]:
    link = await auth_service.forgot(db, body.email)
    return Envelope(data=DevLinkOut(dev_link=_dev(link)))  # 가입 여부는 알려 주지 않는다


@router.post("/password/reset")
async def reset(body: ResetIn, db: AsyncSession = Depends(get_db)) -> Envelope[AuthOut]:
    user = await auth_service.reset_password(db, body.token, body.password)
    return Envelope(data=AuthOut(user=await me_service.me_out(db, user), tokens=auth_service.issue(user)))


@router.get("/oauth/{provider}/url")
async def oauth_url(provider: str, redirect_uri: str) -> Envelope[OAuthUrlOut]:
    return Envelope(data=OAuthUrlOut(url=oauth.authorize_url(provider, redirect_uri)))


@router.post("/oauth/{provider}")
async def oauth_login(
    provider: str,
    body: OAuthIn,
    db: AsyncSession = Depends(get_db),
    x_trial_token: str | None = Header(default=None),
) -> Envelope[AuthOut]:
    oauth._creds(provider)  # 키 없으면 501 먼저
    oauth.check_state(body.state, provider, body.redirect_uri)
    prof = await oauth.fetch_profile(provider, body.code, body.redirect_uri)
    user = await oauth.login_or_create(db, provider, prof)
    await auth_service.claim_trial(db, user, x_trial_token)  # 소셜 로그인도 체험 번역을 계정으로
    return Envelope(data=AuthOut(user=await me_service.me_out(db, user), tokens=auth_service.issue(user)))
