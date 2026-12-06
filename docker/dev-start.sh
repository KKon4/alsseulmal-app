#!/usr/bin/env bash
# dev 컨테이너 시작 스크립트.
# - 이름 있는 볼륨(.venv, node_modules, 캐시)은 root 소유로 만들어지므로 dev 소유로 바꾼다.
# - AUTOSTART=1이면 의존성 설치 → 마이그레이션 → (비어 있으면) 시드 → API·웹 서버를 띄운다.
#   AUTOSTART=0이면 셸만 열어 두고 `make api` / `make web`으로 직접 띄운다(명세 2.4 방식).
set -u
sudo chown dev:dev /workspace/apps/api/.venv /workspace/apps/web/node_modules /home/dev/.cache 2>/dev/null || true

if [ "${AUTOSTART:-0}" = "1" ]; then
  (
    set -e
    cd /workspace/apps/api
    echo "[dev-start] uv sync"; uv sync --frozen 2>/dev/null || uv sync
    # 마이그레이션·시드는 `make seed`와 겹치지 않게 같은 잠금으로 직렬화 (seed는 upsert라 두 번 돌아도 안전)
    flock /tmp/alss-seed.lock bash -c '
      echo "[dev-start] alembic upgrade head" && uv run alembic upgrade head &&
      n=$(uv run python -c "from app.db import count_terms_sync; print(count_terms_sync())" 2>/dev/null || echo 0) &&
      if [ "$n" = "0" ]; then echo "[dev-start] seed"; uv run python ../../data/scripts/seed_db.py; fi'

    echo "[dev-start] api :8000"
    uv run uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload &
    cd /workspace/apps/web
    echo "[dev-start] pnpm install"; pnpm install --frozen-lockfile 2>/dev/null || pnpm install
    echo "[dev-start] web :5173"
    pnpm dev --host 0.0.0.0 --port 5173 &
    wait
  ) &
fi
exec sleep infinity
