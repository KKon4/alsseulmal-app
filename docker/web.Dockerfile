# 운영 웹: Vite 정적 빌드 → Caddy (자동 HTTPS, /api 역프록시, SPA fallback)
FROM node:20-slim AS build
RUN npm i -g pnpm@9
WORKDIR /web
COPY apps/web/package.json apps/web/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY apps/web/ ./
# 데모 무대(?demo=1, 일회 계정 생성)는 운영 빌드에서 기본으로 끈다 — 발표용 서버만 --build-arg VITE_ENABLE_DEMO=true
ARG VITE_ENABLE_DEMO=false
ENV VITE_ENABLE_DEMO=$VITE_ENABLE_DEMO
RUN pnpm run build

FROM caddy:2-alpine
COPY docker/Caddyfile /etc/caddy/Caddyfile
COPY --from=build /web/dist /srv/www
