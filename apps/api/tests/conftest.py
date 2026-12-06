"""테스트 공용: 별도 DB + 실제 시드 CSV + fake 임베딩 + FakeLLM. 실제 LLM 호출 없음.

client 픽스처는 매 테스트 새 사용자로 가입해 Authorization 헤더를 기본으로 붙인다.
"""

import itertools
import os
import sys
from pathlib import Path

_base = os.environ.get("DATABASE_URL", "postgresql+psycopg://alss:change-me@db:5432/alsseulmal")
TEST_DB = os.environ.get("TEST_DB_NAME", "alsseulmal_test")  # 병렬 실행 시 이름을 달리
TEST_URL = _base.rsplit("/", 1)[0] + "/" + TEST_DB
os.environ.update(
    {
        "DATABASE_URL": TEST_URL,
        "LLM_PROVIDER": "none",
        "EMBED_PROVIDER": "fake",
        "STT_PROVIDER": "none",
        "OCR_PROVIDER": "none",  # 글자 인식은 전용 테스트가 켠다 (fake · tesseract)
        "PIPELINE_STAGE": "full",
        "LLM_TIMEOUT_S": "8",
        "RAG_MAX_DISTANCE": "0.6",
        "CONF_COS_FLOOR": "0",
        "VERIFY_MEANING_COS": "0",  # 해시 벡터(fake)로는 뜻 보존을 판정할 수 없다 — 게이트 테스트가 직접 켠다
        "MONTHLY_API_BUDGET_KRW": "0",
        "APP_ENV": "dev",
        "MAIL_PROVIDER": "console",
        "JWT_SECRET": "test-secret-0123456789-abcdefghijklmnop",
        # ADR-010: 심판·캐시·즉시 학습은 호출 수를 세는 기존 테스트를 흔들므로 기본 끔 (전용 테스트에서 켠다)
        "JUDGE_ENABLED": "0",
        "TRANSLATE_CACHE_TTL_S": "0",
        "LEARN_ENABLED": "0",
        "RESEARCH_ENABLED": "0",
        # .env(ADR-009 권장값 true)가 컨테이너 환경으로 들어와도 테스트는 설정 기본값(false)으로 — 전용 테스트가 켠다
        "TEMPLATE_ONLY_IF_BETTER": "0",
    }
)

import psycopg  # noqa: E402
import pytest  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402

API = Path(__file__).resolve().parents[1]
ROOT = API.parents[1]
sys.path.insert(0, str(ROOT / "data" / "scripts"))

CODE2ID: dict[str, int] = {}
_n = itertools.count(1)


def _admin_dsn() -> str:
    return _base.replace("postgresql+psycopg://", "postgresql://")


@pytest.fixture(scope="session", autouse=True)
async def database():
    with psycopg.connect(_admin_dsn(), autocommit=True) as conn:
        conn.execute(f'DROP DATABASE IF EXISTS "{TEST_DB}" WITH (FORCE)')
        conn.execute(f'CREATE DATABASE "{TEST_DB}"')
    from alembic.config import Config

    from alembic import command

    cfg = Config(str(API / "alembic.ini"))
    cfg.set_main_option("script_location", str(API / "alembic"))
    cfg.cmd_opts = type("o", (), {"x": [f"url={TEST_URL}"]})()
    command.upgrade(cfg, "head")
    from seed_db import seed

    await seed(with_embed=True)
    from sqlalchemy import select

    from app.db import get_sessionmaker
    from app.models import Group

    async with get_sessionmaker()() as db:
        CODE2ID.update({g.code: g.id for g in (await db.execute(select(Group))).scalars()})
    yield
    from app.db import get_engine

    await get_engine().dispose()


@pytest.fixture(autouse=True)
def _reset_limits():
    from app.services import ratelimit

    ratelimit.reset()
    yield
    ratelimit.reset()


@pytest.fixture
def fake_llm():
    """요청 의존성뿐 아니라 백그라운드 작업(get_llm 직접 호출)에도 같은 FakeLLM이 쓰이게 싱글턴을 바꿔 끼운다."""
    from app.ai import llm as llm_mod

    fake = llm_mod.FakeLLM()
    prev = llm_mod._llm
    llm_mod._llm = fake
    yield fake
    llm_mod._llm = prev


@pytest.fixture
async def anon(fake_llm):
    """로그인 안 한 클라이언트."""
    from app.ai.llm import get_llm
    from app.main import app

    app.dependency_overrides[get_llm] = lambda: fake_llm
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
async def client(anon):
    """기본: 새 사용자로 가입·로그인된 클라이언트 (Authorization 헤더 기본값)."""
    i = next(_n)
    r = await anon.post(
        "/api/auth/signup", json={"email": f"base{i}@test.local", "password": "password123", "nickname": f"b{i}"}
    )
    assert r.status_code == 201, r.text
    anon.headers["Authorization"] = f"Bearer {r.json()['data']['tokens']['access_token']}"
    anon.user = r.json()["data"]["user"]  # type: ignore[attr-defined]
    return anon


def tr_body(text: str, src=("gen20", "org_new"), tgt=("gen50", "org_dev"), mode="type", stream=False) -> dict:
    return {
        "text": text,
        "src_group_ids": [CODE2ID[c] for c in src],
        "tgt_group_ids": [CODE2ID[c] for c in tgt],
        "input_mode": mode,
        "stream": stream,
    }


def ctx_body(text: str, src=("gen20", "org_plan"), tgt=("gen50", "org_dev"), **chips) -> dict:
    return {
        "text": text,
        "src_group_ids": [CODE2ID[c] for c in src],
        "tgt_group_ids": [CODE2ID[c] for c in tgt],
        **chips,
    }
