"""회원가입·로그인 (S12, CR-14, ADR-002)."""

import json
import logging

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import api_error
from app.models import User
from app.schemas import Tokens
from app.security import TokenError, create_token, decode_token, hash_password, verify_password
from app.services import mail
from app.settings import get_settings

log = logging.getLogger("alss.auth")


def issue(user: User) -> Tokens:
    s = get_settings()
    return Tokens(
        access_token=create_token(user.id, "access", user.token_version),
        refresh_token=create_token(user.id, "refresh", user.token_version),
        expires_in=s.JWT_ACCESS_MIN * 60,
    )


async def by_email(db: AsyncSession, email: str) -> User | None:
    q = select(User).where(func.lower(User.email) == email.strip().lower())
    return (await db.execute(q)).scalar_one_or_none()


def _link(path: str, token: str) -> str:
    return f"{get_settings().APP_BASE_URL.rstrip('/')}/{path}?token={token}"


async def send_verify(user: User) -> str:
    link = _link("verify", create_token(user.id, "verify", user.token_version))
    await mail.send(user.email or "", "[알쓸말] 이메일 인증", f"아래 링크를 눌러 인증을 마쳐 주세요.\n{link}", link)
    return link


async def signup(db: AsyncSession, email: str, password: str, nickname: str | None) -> tuple[User, str]:
    email = email.strip()
    if await by_email(db, email):
        raise api_error(409, "EMAIL_TAKEN", "이미 가입한 이메일이에요", "로그인하거나 비밀번호를 재설정하세요")
    user = User(
        email=email,
        password_hash=hash_password(password),
        nickname=(nickname or email.split("@")[0])[:40],
        my_groups=[],
        target_groups=[],
    )
    db.add(user)
    await db.flush()
    link = await send_verify(user)
    await db.commit()
    log.info(json.dumps({"event": "signup", "user": user.id}))
    return user, link


async def login(db: AsyncSession, email: str, password: str) -> User:
    user = await by_email(db, email)
    if user is None or not verify_password(password, user.password_hash):
        raise api_error(401, "INVALID_CREDENTIALS", "이메일 또는 비밀번호가 맞지 않아요")
    return user


async def refresh(db: AsyncSession, token: str) -> Tokens:
    try:
        data = decode_token(token, "refresh")
    except TokenError as e:
        raise api_error(401, "UNAUTHORIZED", str(e), "다시 로그인해 주세요") from e
    user = await db.get(User, int(data["sub"]))
    if user is None or user.token_version != data.get("ver"):
        raise api_error(401, "UNAUTHORIZED", "다시 로그인해 주세요")
    return issue(user)


async def verify_email(db: AsyncSession, token: str) -> User:
    try:
        data = decode_token(token, "verify")
    except TokenError as e:
        raise api_error(400, "INVALID_TOKEN", str(e)) from e
    user = await db.get(User, int(data["sub"]))
    if user is None:
        raise api_error(400, "INVALID_TOKEN", "사용자를 찾을 수 없어요")
    if user.email_verified_at is None:
        user.email_verified_at = func.now()
        await db.commit()
        await db.refresh(user)
    return user


async def forgot(db: AsyncSession, email: str) -> str | None:
    """존재 여부를 응답으로 알려 주지 않는다. dev에서만 링크를 돌려준다."""
    user = await by_email(db, email)
    if user is None or not user.password_hash:
        return None
    link = _link("reset", create_token(user.id, "reset", user.token_version))
    await mail.send(
        user.email or "",
        "[알쓸말] 비밀번호 재설정",
        f"1시간 안에 아래 링크에서 새 비밀번호를 정해 주세요.\n{link}",
        link,
    )
    return link


async def reset_password(db: AsyncSession, token: str, password: str) -> User:
    try:
        data = decode_token(token, "reset")
    except TokenError as e:
        raise api_error(400, "INVALID_TOKEN", str(e)) from e
    user = await db.get(User, int(data["sub"]))
    if user is None or user.token_version != data.get("ver"):
        raise api_error(400, "INVALID_TOKEN", "이미 사용했거나 만료된 링크예요")
    user.password_hash = hash_password(password)
    user.token_version += 1  # 기존 세션·재설정 링크 모두 무효
    await db.commit()
    return user


async def logout(db: AsyncSession, user: User) -> None:
    user.token_version += 1
    await db.commit()


def oauth_configured(provider: str) -> bool:
    s = get_settings()
    return bool(getattr(s, f"OAUTH_{provider.upper()}_CLIENT_ID", ""))


async def claim_trial(db: AsyncSession, user: User, trial_token: str | None) -> int:
    """체험 중(X-Trial-Token) 만든 번역을 가입·로그인한 계정으로 옮긴다 — 그 뒤 저장·카드 생성 가능."""
    if not trial_token:
        return 0
    from sqlalchemy import update

    from app.models import Translation

    r = await db.execute(
        update(Translation)
        .where(Translation.trial_token == trial_token, Translation.user_id.is_(None))
        .values(user_id=user.id)
    )
    await db.commit()
    return int(r.rowcount or 0)  # type: ignore[attr-defined]
