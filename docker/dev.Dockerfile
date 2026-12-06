FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive TZ=Asia/Seoul LANG=C.UTF-8
RUN apt-get update && apt-get install -y --no-install-recommends \
    git curl ca-certificates build-essential pkg-config \
    python3.12 python3.12-venv python3-pip libpq-dev \
    ffmpeg sudo locales postgresql-client \
    tesseract-ocr tesseract-ocr-kor tesseract-ocr-eng poppler-utils fonts-nanum \
    && rm -rf /var/lib/apt/lists/*
# ↑ tesseract(kor)·poppler: 서류 사진·스캔 PDF 글자 인식 (R1, ADR-015, app/ai/ocr.py). 이미 떠 있는 컨테이너에는
#   `docker compose exec dev sudo apt-get install -y tesseract-ocr tesseract-ocr-kor poppler-utils` 로 넣는다(재생성 불필요)
# Node 20 (NodeSource) + pnpm
RUN curl -fsSL https://deb.nodesource.com/setup_20.x | bash - && apt-get install -y nodejs && npm i -g pnpm@9 && rm -rf /var/lib/apt/lists/*
# uv (Python 패키지 관리)
RUN curl -LsSf https://astral.sh/uv/install.sh | sh && mv /root/.local/bin/uv /usr/local/bin/
# 일반 사용자 (호스트 UID와 맞춰 파일 권한 문제 방지)
# ubuntu:24.04 이미지에는 UID 1000인 'ubuntu' 사용자가 이미 있으므로 먼저 지운다
ARG UID=1000
RUN (userdel -r ubuntu 2>/dev/null || true) && useradd -m -u ${UID} -s /bin/bash dev && echo 'dev ALL=(ALL) NOPASSWD:ALL' >> /etc/sudoers
# uv: 시스템 python3.12 사용, 캐시 볼륨이 다른 파일시스템이라 copy 모드
ENV UV_PYTHON=python3.12 UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy \
    PNPM_HOME=/home/dev/.local/share/pnpm HF_HOME=/home/dev/.cache/huggingface
# 리포가 마운트되지 않았을 때의 대비용 사본
COPY docker/dev-start.sh /usr/local/bin/dev-start
USER dev
RUN mkdir -p /home/dev/.cache
WORKDIR /workspace
# 마운트된 리포의 스크립트를 실행 → 스크립트를 고쳐도 이미지 재빌드 불필요
CMD ["bash", "-c", "if [ -f /workspace/docker/dev-start.sh ]; then exec bash /workspace/docker/dev-start.sh; else exec dev-start; fi"]
