# compose 프로젝트 이름 (볼륨 접두어). 디렉터리 이름이 달라도 맞게
PROJECT := $(shell docker compose config --format json 2>/dev/null | sed -n 's/^ *"name": *"\([^"]*\)".*/\1/p' | head -1)

# 컨테이너 env는 만들 때의 .env 값 — LLM·RAG 설정(ADR-009)은 실행할 때 .env에서 다시 넘긴다 (수집·태깅이 돌고 있어 컨테이너를 다시 만들지 않으므로)
LLM_ENV = $$(grep -E '^(LLM_[A-Z_]+|CONTEXT_TIMEOUT_S|CARDS_TIMEOUT_S|STYLE_K|PLAN_TGT_K|STYLE_TERM_SENTS|STYLE_EVIDENCE_PER_SENSE|TEMPLATE_ONLY_IF_BETTER|GLOSS_LEN_RATIO)=' .env | sed 's/^/-e /')

up:      ; docker compose up -d db dev
sh:      ; docker compose exec dev bash
api:     ; docker compose exec $(LLM_ENV) dev bash -lc 'cd apps/api && uv run uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload'
web:     ; docker compose exec dev bash -lc 'cd apps/web && pnpm dev --host 0.0.0.0 --port 5173'
seed:    ; docker compose exec dev bash -lc 'cd apps/api && flock /tmp/alss-seed.lock bash -c "uv run alembic upgrade head && uv run python ../../data/scripts/seed_db.py"'
eval:    ; docker compose exec $(LLM_ENV) dev bash -lc 'cd apps/api && uv run python ../../data/scripts/run_eval.py $(ARGS)'
test:    ; docker compose exec dev bash -lc 'cd apps/api && uv run pytest -q && cd ../web && pnpm run test --run'
psql:    ; docker compose exec db psql -U alss alsseulmal
down:    ; docker compose down
reset-db:; docker compose stop dev && docker compose rm -sf db && docker volume rm -f $(PROJECT)_db-data && docker compose up -d --wait db && docker compose up -d dev   # 명세는 down -v지만 Ollama 모델·venv까지 지워져 db 볼륨만 지움. AUTOSTART=1이면 dev가 마이그레이션·시드
# --- 추가 (명세 밖, 편의) ---
logs:    ; docker compose logs -f dev
llm:     ; docker compose --profile local-llm up -d ollama && docker compose exec ollama ollama pull $${LLM_MODEL:-exaone3.5:7.8b}
lint:    ; docker compose exec dev bash -lc 'cd apps/api && uv run ruff check . ../../data/scripts ../../data/collect && uv run ruff format --check . ../../data/collect && uv run mypy && cd ../web && pnpm run lint'
cov:     ; docker compose exec dev bash -lc 'cd apps/api && uv run pytest -q --cov --cov-report=term'
gen-api: ; docker compose exec dev bash -lc 'cd apps/web && pnpm run gen:api'
cands:   ; docker compose exec dev bash -lc 'cd apps/api && uv run python ../../data/scripts/gen_candidates.py --group $${GROUP:-gen20} --n $${N:-20}'
# --- 렉시콘 채굴 (ADR-008 3.2, README '렉시콘 채굴') ---
tag-corpus:    ; docker compose exec dev bash -lc 'cd apps/api && uv run python ../../data/scripts/tag_corpus.py $(ARGS)'
mine-terms:    ; docker compose exec dev bash -lc 'cd apps/api && uv run python ../../data/scripts/mine_terms.py $(ARGS)'
draft-senses:  ; docker compose exec dev bash -lc 'cd apps/api && uv run python ../../data/scripts/draft_senses.py $(ARGS)'
promote-terms: ; docker compose exec dev bash -lc 'cd apps/api && uv run python ../../data/scripts/promote_terms.py $(ARGS)'
lexicon:       ; $(MAKE) tag-corpus && $(MAKE) mine-terms && $(MAKE) draft-senses ARGS="--limit $${N:-200}" && $(MAKE) promote-terms
# 호스트에서(claude 로그인이 호스트에 있음): Claude CLI로 뜻 초안 (Ollama draft-senses 대체, 작업자 6 × 30건)
draft-claude:  ; uv run --with "psycopg[binary]" python data/scripts/draft_senses_claude.py --limit $${N:-30000} --batch 30 --workers $${W:-6} $(ARGS)
# 호스트에서: Claude CLI 브리지 — LLM_PROVIDER=claude_cli 이면 컨테이너 API가 172.17.0.1:8765 로 부른다 (ADR-009). 토큰 = .env LLM_API_KEY
llm-bridge:      ; CLAUDE_BRIDGE_TOKEN=$$(sed -n 's/^LLM_API_KEY=//p' .env) setsid nohup python3 data/scripts/claude_bridge.py >> data/raw/logs/claude_bridge.log 2>&1 & echo "claude bridge → data/raw/logs/claude_bridge.log"
llm-bridge-stop: ; pkill -f 'python3 data/scripts/claude_[b]ridge.py' || true  # [b]: 이 make 셸 자신은 안 잡히게
# API(uvicorn)만 .env의 LLM 설정으로 다시 띄운다 — 컨테이너 재시작·재부팅 뒤 (컨테이너를 다시 만들면 수집 작업이 죽는다). 로그는 컨테이너 /tmp/api.log
api-restart:     ; docker compose exec dev pkill -f 'uvicorn app.main:app --host 0.0.0.0 --port 8000' || true; docker compose exec -d $(LLM_ENV) dev bash -lc 'cd /workspace/apps/api && exec uv run uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload >> /tmp/api.log 2>&1'
# 호스트에서: 렉시콘 잡음 정리 — 표현마다 Claude 판정 (ADR-009 3.1). ARGS="--lang ko --dry-run" | "--lang ko --apply" | "--report" | "--restore"
lexicon-audit:   ; uv run --with "psycopg[binary]" python data/scripts/audit_lexicon_claude.py $(ARGS)
# 평가 v2 (ADR-008 3.3): 탐지율·뜻풀이·잔존·뜻 보존·말투 / 말투 분류기 학습
eval2:         ; docker compose exec $(LLM_ENV) dev bash -lc 'cd apps/api && uv run python ../../data/scripts/run_eval2.py $(ARGS)'
eval-lookup:   ; docker compose exec $(LLM_ENV) dev bash -lc 'cd apps/api && uv run python ../../data/scripts/run_eval_lookup.py $(ARGS)'   # 조회 AI 조사 품질 (10주차 QLT-002)
audit-seed:    ; docker compose exec $(LLM_ENV) dev bash -lc 'cd apps/api && uv run python ../../data/scripts/audit_seed_meanings.py $(ARGS)'   # 시드 뜻 감사 (10주차 HAL-003)
train-style:   ; docker compose exec dev bash -lc 'cd apps/api && uv run python ../../data/scripts/train_style.py $(ARGS)'
# --- 문서 읽기 (11주차 피벗, ADR-015) ---
# 범용 AI 요약 대비 위험 발견률·기한 재현 (ARGS="--no-llm" 이면 규칙만 = CI 게이트) / MVP2 지표 요약
eval-docs:     ; docker compose exec $(LLM_ENV) dev bash -lc 'cd apps/api && uv run python ../../data/scripts/run_eval_docs.py $(ARGS)'
metrics:       ; docker compose exec dev bash -lc 'cd apps/api && uv run python ../../data/scripts/mvp2_metrics.py $(ARGS)'
prod-up: ; docker compose -f docker-compose.prod.yml --env-file .env.prod up -d --build
prod-seed:; docker compose -f docker-compose.prod.yml --env-file .env.prod run --rm api python /srv/data/scripts/seed_db.py
# --- 말뭉치·렉시콘 수집 (ADR-008 3장, README 7b) ---
collect:        ; docker compose exec dev bash -lc 'cd apps/api && uv run python ../../data/collect/collect.py run $${SRC:-all} $${ARGS}'
collect-bg:     ; docker compose exec -d dev bash -lc 'cd apps/api && mkdir -p ../../data/raw/logs && nohup uv run python ../../data/collect/collect.py run $${SRC:?SRC=<code>} $${ARGS} > ../../data/raw/logs/$${SRC}.log 2>&1'
collect-status: ; docker compose exec dev bash -lc 'cd apps/api && uv run python ../../data/collect/collect.py status'
collect-sources:; docker compose exec dev bash -lc 'cd apps/api && uv run python ../../data/collect/collect.py sources'
collect-stop:   ; docker compose exec dev bash -lc 'pkill -f "collect.py ru[n] $${SRC:-}" || true'
.PHONY: eval-docs metrics up sh api web seed eval test psql down reset-db logs llm lint cov gen-api cands prod-up prod-seed draft-claude llm-bridge llm-bridge-stop api-restart lexicon-audit eval2 train-style collect collect-bg collect-status collect-sources collect-stop tag-corpus mine-terms draft-senses promote-terms lexicon
