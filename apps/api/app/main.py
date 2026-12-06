"""알쓸말 API — 라우터 등록, /health (개발명세서 5장)."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi

from app import errors
from app.ai.embed import get_embedder
from app.ai.llm import get_llm
from app.db import ping
from app.routers import admin, auth, cards, community, context, docs, groups, learn, lookup, me, stt, translate
from app.routers import dict as dict_router
from app.schemas import Envelope, ErrorEnvelope, HealthOut
from app.services import card_service, embed_jobs, reminders, stt_jobs  # noqa: F401 — 작업 핸들러 등록
from app.settings import get_settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")


async def _warmup() -> None:
    """렉시콘 인덱스(kiwi 1~2초) + 로컬 임베딩 모델 로드 + (Ollama면) 모델을 메모리에 올려 둔다. 실패해도 무시."""
    try:
        from app.db import get_sessionmaker
        from app.services import lexicon_service

        async with get_sessionmaker()() as db:
            await lexicon_service.get_index(db)
        emb = get_embedder()
        if emb.enabled and emb.provider == "local":
            await emb.embed(["준비"], kind="query")
        llm = get_llm()
        if llm.enabled and llm.provider == "ollama":
            await llm.complete_json('{"ok": true} 를 그대로 출력', name="warmup", timeout=120, max_tokens=8)
    except Exception:  # noqa: BLE001
        logging.getLogger("alss").info('{"event": "warmup", "ok": false}')


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    stop = asyncio.Event()
    task = asyncio.create_task(reminders.loop(stop)) if get_settings().REMINDERS_ENABLED else None
    warm = asyncio.create_task(_warmup())  # 첫 요청이 모델 로딩(수 초)을 떠안지 않게
    yield
    warm.cancel()
    stop.set()
    if task:
        await task


app = FastAPI(
    title="알쓸말 API",
    version="1.5.0",
    description="문서 읽기(임대차·세무·노무 — 위험 신호·원문 대조·기한 카드) + 옵션 모듈 O1(조직 말 학습) "
    "— 개발명세서 부록 v1.5",
    lifespan=lifespan,
)
errors.install(app)

# 에러 응답도 {data:null, error} 봉투 (OpenAPI에 표시 → 프런트 타입 생성)
_ERRORS: dict[int | str, dict] = {c: {"model": ErrorEnvelope} for c in (400, 401, 403, 404, 409, 413, 429, 501)}

for r in (
    auth.router,
    me.router,
    groups.router,
    translate.router,
    context.router,
    stt.router,
    cards.router,
    dict_router.router,
    lookup.router,
    learn.router,
    docs.router,
    community.router,
    admin.router,
):
    app.include_router(r, prefix="/api", responses=_ERRORS)


async def _health() -> dict:
    llm = get_llm()
    return {"ok": True, "db": await ping(), "llm": llm.enabled}


@app.get("/health")
async def health_raw() -> dict:
    return await _health()


@app.get("/api/health")
async def health() -> Envelope[HealthOut]:
    return Envelope(data=HealthOut(**await _health()))


def _openapi() -> dict:
    """422도 FastAPI 기본(HTTPValidationError)이 아니라 실제로 보내는 봉투로 문서화."""
    if app.openapi_schema:
        return app.openapi_schema
    spec = get_openapi(title=app.title, version=app.version, description=app.description, routes=app.routes)
    ref = {"$ref": "#/components/schemas/ErrorEnvelope"}
    for ops in spec.get("paths", {}).values():
        for op in ops.values():
            if isinstance(op, dict) and "422" in op.get("responses", {}):
                op["responses"]["422"] = {
                    "description": "VALIDATION_ERROR",
                    "content": {"application/json": {"schema": ref}},
                }
    spec.get("components", {}).get("schemas", {}).pop("HTTPValidationError", None)
    spec.get("components", {}).get("schemas", {}).pop("ValidationError", None)
    app.openapi_schema = spec
    return spec


app.openapi = _openapi  # type: ignore[method-assign]
