# 운영 API 이미지 (테스트 배포용: 단일 서버 compose 또는 Fly.io/Railway). API LLM·임베딩·Whisper 전제 → torch 없음
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 TZ=Asia/Seoul LANG=C.UTF-8 \
    UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/srv/.venv
# ffprobe: 녹음 파일 길이 검사(10분) · tesseract(kor)+poppler: 서류 사진·스캔 PDF 글자 인식 (R1, ADR-015)
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg tesseract-ocr tesseract-ocr-kor poppler-utils \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.5 /uv /usr/local/bin/uv
RUN useradd -m -u 10001 app && mkdir -p /srv && chown app /srv
USER app
WORKDIR /srv/apps/api
COPY --chown=app apps/api/pyproject.toml apps/api/uv.lock ./
RUN uv sync --frozen --no-dev --no-group local
COPY --chown=app apps/api/ ./
COPY --chown=app data/ /srv/data/
ENV PATH=/srv/.venv/bin:$PATH
EXPOSE 8000
# 마이그레이션 후 기동. 시드는 처음 한 번: docker compose -f docker-compose.prod.yml run --rm api python /srv/data/scripts/seed_db.py
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips='*'"]
