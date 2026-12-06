"""비밀번호(argon2)·JWT (ADR-002). access 1h / refresh 14d, typ로 용도 구분, ver로 일괄 무효화."""

import time
from typing import Any, Literal

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.settings import get_settings

TokenType = Literal["access", "refresh", "verify", "reset", "quiz", "oauth_state"]
_ph = PasswordHasher()


def hash_password(pw: str) -> str:
    return _ph.hash(pw)


def verify_password(pw: str, hashed: str | None) -> bool:
    if not hashed:
        return False
    try:
        return _ph.verify(hashed, pw)
    except (VerificationError, InvalidHashError):
        return False


def _ttl(typ: TokenType) -> int:
    s = get_settings()
    return {
        "access": s.JWT_ACCESS_MIN * 60,
        "refresh": s.JWT_REFRESH_DAYS * 86400,
        "verify": 3 * 86400,
        "reset": 3600,
        "quiz": 1800,
        "oauth_state": 600,
    }[typ]


def create_token(user_id: int, typ: TokenType, version: int, extra: dict[str, Any] | None = None) -> str:
    now = int(time.time())
    payload = {"sub": str(user_id), "typ": typ, "ver": version, "iat": now, "exp": now + _ttl(typ), **(extra or {})}
    return jwt.encode(payload, get_settings().JWT_SECRET, algorithm="HS256")


class TokenError(Exception):
    pass


def decode_token(token: str, typ: TokenType) -> dict[str, Any]:
    try:
        data = jwt.decode(token, get_settings().JWT_SECRET, algorithms=["HS256"])
    except jwt.ExpiredSignatureError as e:
        raise TokenError("토큰이 만료됐어요") from e
    except jwt.PyJWTError as e:
        raise TokenError("잘못된 토큰이에요") from e
    if data.get("typ") != typ:
        raise TokenError("토큰 용도가 달라요")
    return data
