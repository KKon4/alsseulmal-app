"""예문 임베딩 계산. 기본은 비어 있는 것만, --all이면 전부 다시 (임베딩 모델을 바꿨을 때).

사용: (apps/api에서) uv run python ../../data/scripts/embed_all.py [--all]
"""

import asyncio
import sys

import _bootstrap  # noqa: F401
from scripts_common import embed_missing, embed_terms_missing

from app.db import get_sessionmaker


async def main() -> None:
    async with get_sessionmaker()() as db:
        n = await embed_missing(db, recompute_all="--all" in sys.argv)
        m = await embed_terms_missing(db, recompute_all="--all" in sys.argv)
    print(f"embedded examples {n}, terms {m}")


if __name__ == "__main__":
    asyncio.run(main())
