"""본 개발 인증 의존성: Authorization: Bearer <JWT> 또는 X-Trial-Token(비회원 번역 체험)."""

import re
from dataclasses import dataclass

from fastapi import Depends, Header
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.errors import api_error
from app.models import User
from app.security import TokenError, decode_token

_TRIAL = re.compile(r"^[A-Za-z0-9-]{8,64}$")


@dataclass
class Principal:
    user: User | None
    trial_token: str | None

    @property
    def key(self) -> str:
        """요청 한도·로그용 키 (원문·이메일 아님)."""
        return f"u{self.user.id}" if self.user else f"t{self.trial_token}"


async def _user_from_bearer(db: AsyncSession, authorization: str | None) -> User | None:
    if not authorization:
        return None
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise api_error(401, "UNAUTHORIZED", "로그인이 필요해요")
    try:
        data = decode_token(token.strip(), "access")
    except TokenError as e:
        raise api_error(401, "UNAUTHORIZED", str(e), "토큰을 새로 받으세요 (POST /auth/refresh)") from e
    user = await db.get(User, int(data["sub"]))
    if user is None or user.token_version != data.get("ver"):
        raise api_error(401, "UNAUTHORIZED", "다시 로그인해 주세요")
    return user


async def current_user(authorization: str | None = Header(default=None), db: AsyncSession = Depends(get_db)) -> User:
    user = await _user_from_bearer(db, authorization)
    if user is None:
        raise api_error(401, "UNAUTHORIZED", "로그인이 필요해요")
    return user


async def optional_user(
    authorization: str | None = Header(default=None), db: AsyncSession = Depends(get_db)
) -> User | None:
    return await _user_from_bearer(db, authorization)


async def user_or_trial(
    authorization: str | None = Header(default=None),
    x_trial_token: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),
) -> Principal:
    user = await _user_from_bearer(db, authorization)
    if user:
        return Principal(user=user, trial_token=None)
    if x_trial_token and _TRIAL.match(x_trial_token):
        return Principal(user=None, trial_token=x_trial_token)
    raise api_error(401, "UNAUTHORIZED", "로그인하거나 체험 토큰(X-Trial-Token)이 필요해요")
