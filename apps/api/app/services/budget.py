"""비용 상한 (LOS-6): 월 API 비용을 settings 테이블에 누적, 한도 초과면 사전 결과만 (BUDGET_EXCEEDED)."""

from datetime import UTC, datetime

from sqlalchemy import text as sql
from sqlalchemy.ext.asyncio import AsyncSession

from app.settings import get_settings


def _key() -> str:
    return "budget." + datetime.now(UTC).strftime("%Y%m")


def cost_krw(tokens_in: int, tokens_out: int) -> float:
    s = get_settings()
    return tokens_in / 1000 * s.LLM_PRICE_IN_PER_1K_KRW + tokens_out / 1000 * s.LLM_PRICE_OUT_PER_1K_KRW


async def used_krw(db: AsyncSession) -> float:
    v = (await db.execute(sql("SELECT value FROM settings WHERE key = :k"), {"k": _key()})).scalar()
    return float((v or {}).get("krw", 0.0)) if isinstance(v, dict) else 0.0


async def exceeded(db: AsyncSession) -> bool:
    limit = get_settings().MONTHLY_API_BUDGET_KRW
    return limit > 0 and await used_krw(db) >= limit


async def record(db: AsyncSession, tokens_in: int, tokens_out: int) -> None:
    await record_krw(db, cost_krw(tokens_in, tokens_out))


async def record_krw(db: AsyncSession, c: float) -> None:
    if c <= 0:
        return
    await db.execute(
        sql(
            """
            INSERT INTO settings (key, value) VALUES (:k, jsonb_build_object('krw', CAST(:c AS float8)))
            ON CONFLICT (key) DO UPDATE
              SET value = jsonb_build_object('krw', coalesce((settings.value->>'krw')::float8, 0) + CAST(:c AS float8))
            """
        ),
        {"k": _key(), "c": c},
    )
