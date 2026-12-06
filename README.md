# 알쓸말 — 받은 서류, 위험과 기한까지 읽기 (웹)

> **이 저장소에 담은 것**: 실제 앱의 코드(서버 `apps/api` · 웹 `apps/web`), 마이그레이션, 시험, 실행·배포 설정, 데이터 스크립트와 시험에 필요한 시드·평가 자료.
> **담지 않은 것**: 비밀 값(`.env` — `.env.example`을 복사해 직접 채운다), 설계·회의·사용자 조사 문서(`docs/`), HTML 프로토타입(`prototype/`), 말뭉치·모델·스냅숏(`data/raw` · `data/models` · `snapshots/`), 개발 도구용 지시문.
> 아래 본문에 나오는 `docs/…` · `prototype/…` 경로는 원래 작업 폴더 기준이라 이 저장소에는 없다.
> 개발용 DB 비밀번호도 저장소에 두지 않는다 — `.env`의 `POSTGRES_PASSWORD`에 정한다(`docker-compose.yml`이 읽는다).

**지금(11주차 피벗, 2026-11-25 — ADR-015):** 임대차·세무·노무 서류를 받은 **임차인(A)과 소규모 사업주(B)**가 서명·납부 전에 위험을 알아보고 기한을 놓치지 않게 돕는 문서 읽기 서비스.
① **서류 넣기**(촬영·사진 / PDF / 붙여넣기 / 말로 입력, 설명 언어 5개·수준 2개, 종류 자동 인식) → ② **점검 결과**(위험 신호 → 쉬운 설명 + 원문 발췌의 쉼표·'및/또는'·'미만/이하'·날짜·금액 강조 + 근거·확신도) → ③ **기한 카드·알림**(날짜가 어디서 왔는지: 원문 발췌·근거 / "확인 필요" / "전문가 확인 필요", 지금 확인·30분 뒤·내일 09:00, 배지 = 처리할 기한 수, 사업주 시즌 일정).
규칙이 먼저(LLM 0회로 0.1초 안에 결과), LLM은 쉬운 설명·다국어·추가 발견·질문 답변에만 — 인용이 원문에 없거나 원문에 없는 숫자가 섞이면 버린다. 서류 원문과 발췌는 서버에 남기지 않는다(원문 저장을 켜지 않는 한, 발췌는 서류를 넣은 기기에만).
정보를 쉽게 풀어 주는 서비스이며 전문 자문·대행이 아니다 — 규칙과 근거는 전문가 검수 전. 분석·계획·반영 추적표는 `docs/pivot-w11/`.
⑤ **유저테스트 반영**(2026-11-28, ADR-018 — 응답 13건) — 점검 결과는 접힌 줄로 시작해 두 화면 안에(누르면 쉬운 설명 · 원문 · 근거, 글 안의 용어는 밑줄 — 누르면 뜻), 기한은 한 줄씩, 서명·납부 전 체크는 누르는 체크 · 글자가 정확한 파일(글 · 워드 · 한글 · 글자 PDF)은 고르면 바로 결과까지 · **화면의 말이 설명 언어를 따른다**(영어 사전, 기기 언어가 한국어가 아니면 영어로 시작) · 내 서류가 어떻게 되는지 한 줄 · "어떻게 찾았나요?" · 서명 전에 볼 것 · 캘린더로 내보내기 · 캐릭터 '살피'(`?mascot=0`으로 끔) · **원문과 번역을 함께**(2026-11-29, ADR-019 — 근거로 보여 주는 발췌 아래에 고른 언어의 번역, 숫자·날짜·부정 표현이 원문과 같은 것만 · 서버에 남기지 않는다). 분석·계획·결과는 `docs/usertest-1128/`.
④ **용어**(2026-11-26, ADR-016) — 넣은 서류에 실제로 나온 어려운 말을 서류별로 모아, 쉬운 뜻·확인할 것·근거와 함께 **그 말이 적힌 원문 문장**을 보여 준다. 뜻풀이는 사람이 쓴 서류 용어 사전(135개)에서만 온다(LLM 0회) — 사전에 없는 말의 뜻은 지어내지 않는다.
아래의 조직 말 학습 앱(**옵션 모듈 O1**)은 코드·API를 그대로 두고 기능 스위치 뒤로 옮겼다 — 기본 빌드에서는 어디에도 보이지 않고 `VITE_FEATURES=o1`로 켠다.

**옵션 모듈 O1 (Cycle 1, 2026-11-01 피벗 — ADR-011 · 2026-11-26부터 기본 숨김):** 새로 들어온 사람이 **우리 조직에서 쓰는 말을 맥락까지** 익히는 온보딩 학습 앱.
**학습 콘텐츠(ADR-012, 같은 날 저녁):** 조직 사전 시드 143행(공통 회사말 55 × 4조직 + 조직별 + 같은 말 다른 뜻 — 개발팀 115·기획팀 81·영업팀 86·신입/이직 55 표현), 퀴즈 7종, 학습 홈(적응 지수·오늘의 말 미션·출근 Day n 코스·졸업 시험). 콘텐츠는 `data/seed/slang_seed.csv` 한 곳 — 어색한 뜻·예문은 CSV 한 줄 고치고 `make seed`.
핵심 플로우 4단계만 데모에 남겼다 — ① 모르는 말 입력(찾기) → ② 우리 조직에서의 뜻 + 다른 데서는 어떻게 다른지 → ③ 카드로 저장 → ④ 퀴즈로 복습(학습).
단어 단위 조회(`GET /api/lookup`)라 사전에 있는 말은 LLM 호출 없이 즉시, 없는 말만 Claude가 조사해 지식DB에 쌓는다(ADR-010).
번역기(Slang→Slang 문장 변환·해설)·음성·외국어·커뮤니티, 그리고 조직 말 학습(O1) 자체도 코드를 그대로 두고 `apps/web/src/lib/features.ts` 스위치로 숨겼다(`VITE_FEATURES=o1` — 조직 말 학습만, `VITE_FEATURES=all` — 전부).

이전까지(Phase 1~3): 세대·조직·국가가 달라 '같은 말, 다른 뜻'을 겪는 사람에게 **뜻풀이가 아니라 상대 집단의 말(Slang→Slang)** 을 돌려주는 웹 앱 (모바일·PC).
`docs/개발명세서.md` v1.0(+부록 v1.1·v1.2 구현 반영)을 웹 버전으로 구현했다. 프로토타입 단계(`docs/프로토타입명세서.md`) 산출물은 `snapshots/phase1-prototype-20261016.tar.gz`.

```
입력(타이핑·실시간 음성·녹음 파일) → 사전 조회 → 벡터 검색(RAG) → LLM(SSE 스트리밍) → 뜻풀이 검출·재생성 → 확신도 → 기록
   → 저장 → 카드 생성(작업) → 간격 반복 학습  ·  모르는 말 → 익명 질문 → AI 잠정 답 → 레벨 회원 답변 → 채택 → 사전(verified)
```

## 1. 빠른 시작 (개발 — Ubuntu 서버 + Docker 개발 컨테이너)

```bash
git clone <팀 리포> ~/alsseulmal && cd ~/alsseulmal
cp .env.example .env          # API 키를 넣거나, 3장의 '키 없이 로컬' 설정
docker compose up -d          # AUTOSTART=1: 의존성 → 마이그레이션 → 시드(비었을 때) → API(8000)·웹(5173)
docker compose logs -f dev
```

- 브라우저 `http://<서버IP>:5173` → 가입(개발 모드는 인증 메일 링크가 화면에 뜸) 또는 '로그인 없이 둘러보기'(번역 3회 체험)
- 화면: 모바일은 전체 화면 + 하단 탭, PC(폭 900px 이상)는 왼쪽 사이드 메뉴 + 가운데 본문. 발표용 데모 무대(폰 프레임·자동 재생·자막)는 `http://<서버IP>:5173/?demo=1` — 운영 빌드에선 꺼짐 (ADR-007)
- 상태 `curl http://<서버IP>:8000/health` → `{"ok":true,"db":true,"llm":true}` · API 문서 `http://<서버IP>:8000/docs`
- LLM은 호스트 Claude CLI 브리지(3장, ADR-009): 처음 띄울 때와 **재부팅·컨테이너 재시작 뒤마다** 호스트에서 `make llm-bridge && make api-restart` (브리지 먼저, 그다음 API만 다시 — 컨테이너를 다시 만들면 수집 작업이 죽는다).
- 방화벽: 팀 내부망에서만 `ufw allow 5173,8000/tcp`. 공개 서버면 `ssh -L 5173:localhost:5173 -L 8000:localhost:8000 user@server`.
- 마이크(실시간 음성)는 HTTPS·localhost에서만 열린다: PC는 `ssh -L` 후 `http://localhost:5173`, 폰은 `.env`에 `VITE_HTTPS=1` → `https://<서버IP>:5173`(자체 서명 허용).

## 1b. HTML 한 장짜리 프로토타입 (서버 없이)

- **v3 (현재 제품 — 11주차 피벗, ADR-015·016 · 지금 https://alsseulmal.kro.kr 에 올라가 있는 것, 2026-11-26 갱신)**: `prototype/alsseulmal-v3.html`(한 파일 403KB) — 시작(임차인 A · 사업주 B) → 서류 넣기(촬영·사진 글자 인식 · PDF · 글 파일 · 붙여넣기 · 말로 입력 · 가상 예시 7종) → 점검 결과(위험 신호 · 쉬운 설명 · 원문 대조 강조 · 근거 · 확신도 · 이 서류에 나온 용어 · 원문 전체 대조 · 질문) → 기한 카드(날짜의 출처 태그 · 원문과 대조했어요 · 기준일 재계산 · 날짜 고치기 · 전문가에게 확인하기) → 알림(지금 확인 · 30분 뒤 · 내일 09:00) → 사업주 시즌 일정 → **용어(넣은 서류에 나온 말 · 찾기 · 전체 사전 135개)** → 설정. ▶ 데모 자동 재생 약 95초. 스크린샷 `docs/demo/prototype-v3/`.
  - 서버의 문서 분석 엔진(`apps/api/app/docs`)을 브라우저로 옮긴 `prototype/v3/engine.js`가 이 창 안에서 점검한다(위험 규칙 53개 · 서류 용어 135개, AI 0회, 서류는 어디에도 보내지 않음). 규칙 문안·용어 뜻풀이·정규식·예시 문서는 빌드할 때 파이썬 원본에서 뽑는다 — 고칠 곳은 파이썬 한 곳.
  - **넣은 파일은 이 기기 안에서 읽는다**(`prototype/v3/reader.js`): 글 파일(UTF-8·UTF-16·CP949), PDF의 글자층(여러 쪽), 스캔 PDF·사진(글자 인식, 한국어). PDF를 여는 도구(pdf.js)와 글자 인식 도구(tesseract.js)만 처음 쓸 때 공개 CDN에서 내려받는다. 문단 한가운데서 끊긴 줄은 줄의 자리 정보로 이어 붙인다. 한글(HWP)·워드는 PDF로 저장해 넣으라고 안내.
  - 피벗 전의 조직 말 학습(조직·세대 고르기 → 찾기 · 학습 · 사전)은 이 파일에 없다(2026-11-26, ADR-016). 그 화면은 v2에 남아 있다.
  - 서버가 있어야 되는 것은 화면에 "프로토타입:"으로 적었다: AI 설명·추가 발견·질문 답변·中文/Tiếng Việt/日本語, 로그인·저장, 정한 시각의 알림 발송('30분 뒤'는 6초로 줄였다).
  - 다시 만들기: `python3 prototype/build_v3.py`. 규칙·용어를 고친 뒤에는 `python3 prototype/check_v3.py`(파이썬 엔진 ↔ 브라우저 엔진 결과 대조, node 필요)와 `node prototype/v3/smoke.mjs`(브라우저 스모크, playwright — 파일 읽기 확인은 인터넷 필요, 없으면 `--offline`). 실제 브라우저 안 대조는 `check_v3.py --out <폴더>` 뒤 `BROWSER=chromium|webkit|firefox node prototype/v3/check_browser.mjs <폴더>`. 시험 파일(PDF·사진·글 파일)은 `node prototype/v3/make_fixtures.mjs`.
  - 공개 사이트에 올리기: 다시 만든 파일을 `../alsseulmal-pages/index.html`로 복사해 그 저장소(GitHub Pages, `CNAME` 그대로)에서 커밋·push한다. 올라간 뒤 확인: `PROTO_URL=https://alsseulmal.kro.kr/ node prototype/v3/smoke.mjs` (`check_browser.mjs`·`ocr_stress.mjs`도 `PROTO_URL`을 받는다).
  - 검증(2026-11-26): 엔진 대조 2,151건(용어 24,717개 포함) 모두 같음 — node와 Chromium 131 · WebKit 18.2(Safari 엔진) · Firefox 132 안에서 · 화면 스모크 세 엔진 각 105/105(데모 자동 재생 · PDF·사진 읽기 포함, 브라우저 오류 0) · 공개 사이트의 실제 주소에서도 같은 검사를 돌렸다. 자세한 것은 `docs/pivot-w11/04-terms-tab.md`(용어 탭·파일 읽기)와 `03-result.md` 8장.
- v2 (11주차 피벗 전 — 조직 말 학습 앱, ADR-011·012 · 2026-11-25까지 https://alsseulmal.kro.kr 에 올라가 있던 것): `prototype/alsseulmal-v2.html` — 온보딩(조직 먼저) → 찾기(사전 히트·같은 뜻 접기·AI 조사 흉내) → 카드 저장 → 학습 홈(적응 지수·오늘의 말 미션·Day n 코스·졸업 시험) → 퀴즈 7종 → 사전 상세. 데이터는 실제 시드(조직 말 334 + 세대 비교 33)를 품고 있고 학습 진도는 브라우저 안에서만 기억한다. ▶ 데모 자동 재생 약 60초. 다시 만들기: `python3 prototype/build_v2.py` (시드 CSV → `alsseulmal-v2.template.html`의 `__DATA__`). 스크린샷 `docs/demo/prototype-v2/`.
- v1 (첫 번역기 컨셉): `prototype/alsseulmal.html`.

## 2. 명령 (호스트에서)

| 명령 | 하는 일 |
| --- | --- |
| `make up` / `make down` / `make logs` / `make sh` | 컨테이너 올리기·내리기·로그·셸 |
| `make api` / `make web` | 수동 기동 (AUTOSTART=0일 때) |
| `make seed` | 마이그레이션 + 시드 upsert(사전 100행·시드 카드·정책 값·팀 계정 3) + 임베딩 |
| `make test` / `make cov` / `make lint` | pytest+vitest / 커버리지(게이트 60%) / ruff·mypy·tsc |
| `make eval-docs` / `make metrics` | 문서 점검 평가 13건 — 범용 AI 요약 대비 위험 발견률·기한 재현·디테일 보존(`ARGS="--no-llm"`이면 규칙만, CI 게이트 90%) / MVP2 지표 요약(알림 반응률·전환·지불의사 관심) — ADR-015 |
| `make audit-seed` / `make eval-lookup` | 시드 뜻 감사(Claude, `senses.audit`) / 조회 AI 조사 평가 20어(게이트 70%) — 10주차 테스트 보고서 지적 반영(ADR-013) |
| `make eval` | 평가 20문장 → `data/eval/reports/` (단계별: `run_eval.py --stage dict|llm|llm_dict|llm_dict_rag|full`) |
| `make gen-api` | FastAPI OpenAPI → `apps/web/src/api/schema.d.ts` (프런트 타입은 손으로 쓰지 않음) |
| `make cands GROUP=gen20 N=20` | LLM 후보 생성(7.4) → ai_candidate (사전 비노출, `/admin/verify`에서 2명 일치 시 verified) |
| `make tag-corpus` / `make mine-terms` / `make draft-senses` / `make promote-terms` / `make lexicon` | 렉시콘 채굴 4단계 (7.5장). `ARGS="--loop"` 식으로 인자 전달 |
| `make reset-db && make seed` | DB만 초기화 (Ollama 모델·venv 유지) |
| `make llm` | 로컬 LLM(Ollama) + 모델 받기 |
| `make prod-up` / `make prod-seed` | 테스트 배포 (9장) |

## 3. 설정 — 어댑터 한 곳에서 교체 (`app/ai/llm.py`, `app/ai/embed.py`, `services/stt_service.py`, `services/mail.py`, `services/oauth.py`)

| 구성 | `.env` | 비고 |
| --- | --- | --- |
| API (권장) | `LLM_PROVIDER=openai_compatible` `LLM_API_KEY=…` `EMBED_PROVIDER=openai_compatible` `EMBED_DIM=1536` `STT_PROVIDER=openai` | 명세 기준 타임아웃 8초 |
| **호스트 Claude CLI (이 서버, 현재)** | `LLM_PROVIDER=claude_cli` `LLM_BASE_URL=http://172.17.0.1:8765/v1` `LLM_MODEL=sonnet` `LLM_API_KEY=<브리지 토큰>` `LLM_TIMEOUT_S=30` + RAG 분량 `STYLE_K=10` `PLAN_TGT_K=6` `STYLE_TERM_SENTS=5` `STYLE_EVIDENCE_PER_SENSE=3` `TEMPLATE_ONLY_IF_BETTER=true` | 호스트에서 `make llm-bridge` 먼저. 번역 평균 약 3.8초, 구독 한도 공유 (ADR-009) |
| 키 없이 로컬 (예전 기본) | `LLM_PROVIDER=ollama` `LLM_BASE_URL=http://ollama:11434/v1` `LLM_MODEL=exaone3.5:7.8b` `LLM_TIMEOUT_S=60` `EMBED_PROVIDER=local` `EMBED_MODEL=intfloat/multilingual-e5-small` `EMBED_DIM=384` `RAG_MAX_DISTANCE=0.11` `EVAL_EMB_PASS=0.93` `CONF_COS_FLOOR=0.8` `LLM_PRICE_*=0` `STT_PROVIDER=local` | CPU라 번역 10~25초 (ADR-001) |
| LLM 없음 | 키 비움 | 사전 결과만으로 동작 (`LLM_UNAVAILABLE` 안내), 화면 그대로 |
| 메일 | `MAIL_PROVIDER=console`(개발: 로그+응답 `dev_link`) / `smtp` + `SMTP_*` | 인증·비밀번호 재설정 |
| 소셜 로그인 | `OAUTH_KAKAO_CLIENT_ID/SECRET`, `OAUTH_GOOGLE_CLIENT_ID/SECRET` | 비우면 501 `OAUTH_DISABLED`. 리디렉트 URI: `{APP_BASE_URL}/oauth/{kakao|google}` |
| 비용·한도 | `MONTHLY_API_BUDGET_KRW`(LOS-6, 넘으면 사전만 `BUDGET_EXCEEDED`) · `RATE_TRANSLATE_PER_MIN=30` · `RATE_QUESTIONS_PER_DAY=10` · `TRIAL_FREE_TRANSLATIONS=3` | |
| 정책 값 | DB `settings` 테이블: 레벨 경계 `[0,30,100,300,800]`, 채택 보상 10, 신고 −20·3회 30일 정지, 퀴즈 5문항 중 4 | ER-7, TBD-3 확정 시 테이블만 바꿈 |

`EMBED_DIM`은 첫 마이그레이션에서 `vector(N)`으로 고정 — 바꾸면 `make reset-db && make seed`.

## 4. 기능 (CR) 과 화면

| CR | 화면 | API |
| --- | --- | --- |
| **R1 서류 넣기 (ADR-015·016)** | 서류 넣기 — 촬영·사진 / PDF(글자 PDF는 끝 쪽까지) / 글 파일(.txt — 기기에서 바로, CP949도) / 붙여넣기 / 말로 입력, 파일 끌어다 놓기, 인식 결과 확인, 종류 자동 인식, 설명 언어·수준, 예시 문서 7종. 어디서든 앱바 "서류 넣기"·Ctrl/⌘+K | `POST /docs/extract`(OCR), `GET /docs/samples`, `POST /docs/analyze` |
| **R2 점검 결과 (ADR-015)** | 한눈에 → 위험 신호(높음→알아 두기) → 쉬운 설명 + 원문 발췌(결정적 디테일 강조) + 확인할 것 + 근거·확신도, 서명·납부 전 체크, 원문 전체 대조, 질문(타이핑·음성, 근거 원문이 확인된 답만) | `POST /docs/analyze`(`llm=false` → `true`), `POST /docs/qa`, `GET /docs`, `GET·DELETE /docs/{id}` |
| **R3 기한 카드·알림 (ADR-015)** | 기한 — 띠(이번 주/달 처리할 기한 n건) · 다음 3건 · 출처 태그 · 완료/스누즈/원문과 대조했어요/기준일 재계산 · 시즌 일정(사업주) · 알림 미리보기. 탭 배지·탭 제목·앱 아이콘 = 처리할 기한 수 | `GET /deadlines`, `PATCH /deadlines/{id}`, `POST /deadlines/season`, `/notifications`(종류 `deadline`·`season`) |
| **용어 = 서류 용어 (ADR-016)** | 용어 — 내 서류(서류마다 나온 말 · 횟수) / 전체 사전 135개(분야 7개) / 찾기(사전 + 지금 보는 서류의 문장, 없는 말은 지어내지 않음). 용어 시트: 쉬운 뜻 · 자세히 · 확인할 것 · 내 서류의 문장 · 근거(검수 전) · 원문에서 보기. 점검 결과의 "이 서류에 나온 용어" | `POST /docs/analyze`(`terms[]`), `GET /docs/glossary`, `GET /docs/terms` |
| 시작·세그먼트 (ADR-015) | 시작(임차인 A / 사업주 B, 설명 언어·수준), 설정(읽는 서류·알림·원문 저장·요금 안내[추정]) | `PATCH /me/settings`(`segment`·`doc_lang`·`doc_level`·`notify.deadline…`), `POST /events` |
| — 이하 옵션 모듈 O1(조직 말 학습 — 기능 스위치 `o1`, 기본 숨김) — | | |
| CR-1 집단 설정 | 온보딩 1(우리 조직 + 세대)·2(이전 조직·세대, 선택), 설정 | `GET /groups`, `PUT /me/groups` (target 비어도 됨) |
| **찾기 (ADR-011)** | 찾기 — 우리 조직 뜻·어감·예문, 다른 데서는(조직·세대별), 우리 팀 말로는, 출처, 학습 카드로 저장, 수위 높은 표현 가리기 토글, 오늘 진도 줄 | `GET /lookup?safe=`, `POST /lookup/save` |
| CR-2·3 타이핑·실시간 음성 | 번역 (Web Speech, 최종 결과만) | `POST /translate` (`stream:true` → SSE) |
| CR-4 녹음 파일 | 번역 '📁 녹음' | `POST /stt/upload` → `GET /jobs/{id}` 폴링 → 알림 |
| CR-5 Slang→Slang | 번역 결과 (첫 토큰부터, 확신도 글자, '사전 응답' 배지, 확신도 낮음 → 커뮤니티에 묻기) | 위 |
| CR-6 맥락 해설 | 해설 (지금 조직·이전 직장 비교, 관계·상황·분위기 칩 → 추천만 재생성, 참고용) | `POST /context` |
| CR-7·8 카드·학습 | 학습 (오늘 n/5, 연속일, SM-2) | `POST /translate/{id}/save`, `GET /cards/today`, `POST /cards/{id}/review` |
| **학습 콘텐츠 (ADR-012)** | 학습 홈 — 적응 지수(익힌 말/조직 사전)·졸업 예상일·주간 점, 오늘의 말 + '오늘 써 봤어요' 미션, 출근 Day n 코스(회의에서 살아남기 → … → 팀 분위기 읽기, 특별 코스 '같은 말, 다른 뜻'), 틀린 카드 다시 보기, 졸업 시험 10문 → 세션(퀴즈 7종: 뜻 고르기·상황·빈칸·눈치·같은 말 다른 뜻·말 고르기·우리 팀 말로는, 정답 뒤 맥락) | `GET /learn/home`, `POST /learn/session`, `GET /learn/course/{code}`, `POST /learn/used` |
| CR-9 우리 조직 말 사전 | 사전 (집단 필터·검색·상세, '내 저장') | `GET /dict`, `GET /dict/{term_id}` |
| CR-10·11 익명 질문·AI 잠정 답 | 질문하기·답변 | `POST /community/questions`, `GET /community/questions[/{id}]` |
| CR-12·13 레벨·채택·사전 반영 | 답변(채택·신고), 마이페이지(레벨·인증 퀴즈) | `…/answers`, `…/adopt`, `…/report`, `GET·POST /me/quiz` |
| CR-14 가입·로그인 | 로그인·회원가입·인증·비밀번호 재설정 | `/auth/*` |
| CR-15 설정 | 설정 (알림·원문 저장·구독 표시·로그아웃) | `GET /me`, `PATCH /me/settings`, `/notifications` |
| 7.3 사람 검증 | `/admin/verify` | `GET /admin/candidates`, `POST /admin/candidates/{sense_id}/vote` |

API 전체(52 경로)와 에러 코드는 `docs/개발명세서.md` 부록 v1.1~v1.5, 실제 스키마는 `/docs`.

## 5. 구조

```
alsseulmal/
├─ docker/  dev.Dockerfile · dev-start.sh · api.Dockerfile · web.Dockerfile · Caddyfile
├─ docker-compose.yml (개발) · docker-compose.prod.yml (테스트 배포) · Makefile · .env.example · .env.prod.example
├─ apps/api/app/   docs/(text types rules deadlines contrast glossary engine llm season samples — 문서 읽기 엔진, ADR-015 · glossary = 서류 용어 사전, ADR-016) · ai/ocr.py(글자 인식)
│                  routers/docs.py · services/(doc_service deadline_service event_service) · alembic 0008
│                  main.py · routers/(auth me groups translate context stt cards dict community admin)
│                  services/(translate context card dict community level me verify auth oauth stt_jobs jobs notify budget ratelimit reminders …)
│                  ai/(llm embed gloss_detector confidence stream_extract prompts/*.md) · models.py · schemas.py · alembic/(0001 7테이블, 0002 본 개발)
├─ apps/web/src/   screens/(Start Docs DocNew DocView Deadlines Terms + O1 화면) · components/(DeadlineCard Excerpt QuickEntry AddDocButton TermsNav Sheets …)
│                  lib/(docs docCache osNotify desktop badge useVoice tabs) · api/(schema.d.ts 생성물 + client) · store · styles/tokens.css(프로토타입 그대로)
├─ data/ seed/(groups.csv slang_seed.csv seed_cards.json) · eval/(eval_set_v1.jsonl reports/) · scripts/(seed_db embed_all run_eval gen_candidates)
├─ prompts/  context_pack · team_lead · backend · frontend · ai_data · qa · templates · selfcheck (10장)  — prototype/ 에 프로토타입판
├─ prototype/  alsseulmal-v3.html(문서 읽기, 11주차 피벗) · v3/(조각 + 브라우저 엔진 + 스모크) · build_v3.py · check_v3.py · alsseulmal-v2.html(학습 앱) · alsseulmal.html(v1)
├─ docs/     개발명세서(+v1.1) · 프로토타입명세서 · SSRD · Scrum · adr/ · phase2-plan · qa-phase1-report · demo/(영상·스크린샷, product/ = 현재 화면)
└─ .github/workflows/ci.yml
```

## 6. 품질

- **유저테스트 반영(2026-11-28, ADR-018 — 응답 13건)**: 결과 화면 4.8 → 2.36화면(예시 7종 모두 2.5 이하, 실제 앱 1.52~2.24) · 영어 화면에 남은 한글 87~99% → 0~3% · 파일 → 결과 누르는 횟수 2 → 1. pytest **388 통과·1 skip** · Vitest **185** · ruff·mypy·tsc·ESLint·운영 빌드 통과 · 실제 서버 스모크 **26/26**(영어로 쓰는 사람 E1 포함) · 보이는 글자 훑기 171개 화면 0건 + 영어 훑기 빠진 말 0 · 엔진 대조 751건 모두 같음. 분석·계획·결과 `docs/usertest-1128/`, 화면 `docs/demo/usertest-1128/`·`docs/demo/mascot/`.
- **화면 간결화(2026-11-26, ADR-017 — 리뷰 반영)**: 문서 화면은 '서류 넣기' + 넣는 방법 버튼 4개(누르면 바로 시작), 고르지 않고 '시작하기'·내용 없이 '점검하기'를 누르면 무엇이 빠졌는지 안내, 기본값이 있는 선택은 한 줄로 접음. Vitest **141** · 실제 서버 스모크 **25/25** · 보이는 글자 훑기 144개 화면 0건 · 프로토타입 화면 스모크 Chromium·WebKit **119/119**, Firefox **118/118**(공개 사이트에서도 같음). 전후 화면 `docs/demo/ux-pass/`, 요약 `docs/pivot-w11/05-ux-pass.md`.
- **용어 탭·파일 읽기(2026-11-26, ADR-016)**: pytest **385 통과·1 skip**(용어 사전 34·줄 잇기 15·API 8건 추가), 커버리지 91.9% · Vitest **136**(용어 탭 11건 · 기본 빌드에 피벗 전 것이 없다 9건 · 학습 알림 1건 추가) · ruff·mypy·tsc·ESLint·운영 빌드 통과 · 실제 서버 스모크 **25/25** · 실제 앱 보이는 글자 훑기(`apps/web/e2e/sweep.mjs`) 화면 128개에서 피벗 전 낱말 0건 · 문서 평가 게이트(규칙) 위험·기한 100% · 프로토타입: 엔진 대조 2,151건 모두 같음(node·Chromium·WebKit·Firefox), 화면 스모크 세 엔진 각 105/105. 증거 `docs/pivot-w11/evidence/*_adr016.txt`·`prototype_v3_*.txt`, 요약 `docs/pivot-w11/04-terms-tab.md`.
- **프로토타입 v3(2026-11-25)**: 파이썬 엔진 ↔ 브라우저 엔진 결과 대조 2,151건 모두 같음(node · Chromium 131 · WebKit 18.2 · Firefox 132) · 화면 스모크 세 엔진 각 78/78(데모 자동 재생 포함) · 이식 중 찾은 금액 읽기 결함 수정으로 백엔드 pytest 328 통과. 증거 `docs/pivot-w11/evidence/prototype_v3_*.txt`.
- **11주차 피벗 빌드(2026-11-25, ADR-015)**: pytest **326 통과·1 skip**(문서 관련 +80: 엔진 49·문서 API 17·기한/알림 14), 커버리지 91.8% · Vitest **115**(문서 11·기한 8·기기 통합 13) · ruff·mypy·tsc·ESLint · 운영 빌드 통과(PWA 워커·매니페스트 충돌 수정) · 브라우저 스모크 **20/20**(실제 API·LLM 브리지·OCR — 비회원 체험, 사진 글자 인식, 회원 기한·스누즈·재계산, 사업주 시즌, 빠른 입력, 용어 모듈) · 문서 평가 13건. 증거는 `docs/pivot-w11/evidence/`, 추적표는 `docs/pivot-w11/03-result.md`. 아래 수치는 피벗 이전 빌드의 기록이다.
- 백엔드: pytest **245개**(2026-11-08 10주차 보고서 지적 반영 3개 — 저장 근거 검사·졸업 시험 서버 잠금·시드 뜻 감사 `tests/test_report_fixes.py`; 2026-11-01 저녁 학습 콘텐츠 10·찾기 15·수위 가리기 3·근거 기반 11 포함; 이전 168개) (FakeLLM, 실제 LLM 호출 없음; 번역 v2 23·스포터 10·채굴 18·수집기 29 포함), 커버리지 게이트 60%(LOS-10), ruff·`ruff format --check`·mypy 통과.
  회귀: '폼 미쳤다' 뜻풀이 없음 · 사전 정확 일치 LLM 미호출 · 예산 초과 사전 응답(번역·해설·잠정 답·카드·Whisper) · 질문 응답 익명(답변자 쪽 응답·알림·로그 전수 재귀 검사) · 원문 미저장(카드·사전·기록·로그·전사문).
  보안 회귀(QA2): 검증 권한·등가 표현 합의, 퀴즈 1회용·하루 3회(동시 요청 포함), 체험 3회(동시 요청·IP), OAuth state·선점 계정, 시드 뜻 보호.
- 프런트: Vitest + Testing Library **82개**(학습 홈·코스 세션 6, 찾기 7 포함 — 조회·저장·비회원 로그인 안내·지식DB/모름·빈 입력; 화면별 흐름, SSE 파서, 401 refresh, OAuth 콜백, 제품 레이아웃, 상황 칩) · tsc · ESLint.
- 브라우저 E2E: `apps/web/e2e/smoke.mjs` (Playwright) — 2026-11-01 찾기 플로우로 고쳐 써서 **18/18 통과**(저녁에 B8 학습 홈·B8b 코스 세션 추가; 데모 녹화 D는 `SKIP_DEMO=1`로 생략; 수위 토글·진도 줄·저장됨·조직 카드·적응 지수·퀴즈 종류 섞임·정답 뒤 맥락 확인 포함; 비회원 찾기→로그인 안내, 가입→인증→찾기 '나중에' 사전 히트 58ms→카드 저장→'야르렁' 지식DB→학습 퀴즈(내 카드)→사전 기본 필터→마이페이지→설정→로그아웃, 데스크톱·모바일 레이아웃). 실행은 호스트에서 `node_modules`에 playwright만 있으면 된다(`BASE=http://<서버IP>:5173 node e2e/smoke.mjs`). 스크린샷 `docs/demo/product/`(A2·B5·B7·B8·B9·B10·C1·C2가 피벗 후 화면). 피벗 전 결과 **20/20** — 체험 3회→로그인, 가입→인증 링크→SSE 번역→저장(작업)→해설 칩→학습→사전 '내 저장'→질문→마이페이지→검증→설정→로그아웃, 제품 레이아웃(데스크톱 사이드 메뉴·모바일 하단 탭, 폰 프레임 없음), `?demo=1` 데모 자동 재생 81초 완주. 스크린샷 `docs/demo/product/`(현재 화면), `docs/demo/phase2/`(이전 데모 무대·녹화).
- 리뷰: 역할 분리(개발·QA 세션 분리) — Phase 1 QA(`docs/qa-phase1-report.md`), Phase 2 QA 2회 + 재검증 (`docs/adr/006`).
- CI: `.github/workflows/ci.yml` — ruff·mypy·pytest+커버리지·eval(사전 단계)·tsc·ESLint·vitest·build.
- 역공학 과제(ADR-014, 2026-11-15): Todoist 데스크톱 역공학 분석서 `benchmark/todoist/todoist-reverse-engineering-analysis.md`(ida-mcp) → 알쓸말에 기기 알림+스누즈·배지·퀵 룩업·재동기화 반영, Before/After 보고서 `benchmark/report/`. 테스트 `tests/test_reminders_snooze.py`(백엔드), `tests/desktop.test.tsx`(프런트 8개).
- 10주차 테스트 계획서·보고서(docx v1.1, 2026-11-08): 실행 로그·API 프로브·문서 생성 스크립트는 `docs/test-report-10w/`. 검토 지적 반영은 ADR-013(저장 근거 검사 400·졸업 시험 403 `EXAM_LOCKED`·시드 뜻 감사·조회 AI 조사 평가 18/20).

## 7. 평가 (이 서버, 로컬 CPU 모델)

`data/eval/reports/SUMMARY.md` §7. 2026-10-17 렉시콘 ~10k표현·번역 v2·**Claude 브리지(ADR-009)** 기준: 20문장 full **60~65%**(로컬 Ollama 40%), 사전만 55% · 평가 v2 60문장: 표현 탐지율 48 → **90.5%**(정밀도 95.8%), 뜻풀이 0%, 뜻 보존 89~95%, 응답 **3.8초**(로컬 22초). 명세 게이트 70%는 아직 미달 — 실행마다 ±5%p라 2~3회 평균으로 볼 것. 진단용 `probe-*`·`*-dbg` 리포트는 비교에서 제외.
지연: 사전 정확 일치 0.01초, LLM 경로 첫 토큰 약 12초·전체 17초(CPU) — LOS-1(첫 토큰 2초)은 API LLM 전제.

### 7.0 모르는 말은 모른다고 답한다 (ADR-010)
사전에 없는 표현은 말뭉치 600만 문장에서 **실제 사용례**를 찾아(pg_trgm `<%`, 수 ms) LLM에 근거로만 주고, 근거가 없으면 추측하지 않는다
(철자 비슷한 말의 뜻 차용·축자 해석 금지). 독립 **심판** 호출이 "근거 없는 뜻을 단언했는가"를 보고 재생성 → 그래도 지어내면 '모름'으로
(뜻 빈칸, 확신도 ≤ 0.25, 안내문, 커뮤니티에 묻기). 사용례가 3건 이상인 표현은 응답 뒤 백그라운드에서 Claude 초안 → 사전 승격(**즉시 학습**).
같은 입력·집단·상황은 1시간 캐시. 손잡이: `EVIDENCE_*`, `JUDGE_ENABLED`, `UNKNOWN_CONF_MAX`, `CORPUS_EST_CONF_MAX`, `LEARN_*`, `TRANSLATE_CACHE_TTL_S`.
평가 v2에 `expect_unknown` 문장과 **fabrication_rate**(모르는 말에 뜻을 단언한 비율) 지표가 있다 — 목표 0%. 2026-10-18 측정: 손 라벨 67문장 **fabrication 0/3**, 탐지율 92.3%, 뜻 키워드 98.4%, 뜻 보존 93.4%, 평균 10.5초(번역+심판); 커뮤니티 150문장 뜻 보존 98.2% (`SUMMARY.md` §8).
**지식DB**(`llm_knowledge`, ADR-010 §5): 사전·말뭉치에도 없는 표현은 Claude가 **웹 검색으로 조사**(브리지 `sonnet-web`)해 뜻·유래·출처를 축적하고,
같은 말이 다시 오면 조사 없이 거기서 답한다("AI가 최신 정보로 조사한 뜻이에요(출처 N개)", 확신도 ≤ 0.6). 조사 확신 ≥ 0.7이면 사전에도 올라간다.
첫 조사는 12~25초, 이후 2~3초. 끄기: `RESEARCH_ENABLED=false`, 웹 없이 기억만: `RESEARCH_WEB=false`.

### 7.1 평가 v2 (`make eval2`, ADR-008 3.3)
문자열 일치 대신 "무엇을 찾았고, 뜻이 남았고, 상대 말투인가"를 잰다 — `data/eval/eval_set_v2.jsonl`(손으로 만든 60문장, gold 표현·뜻 키워드) +
`make_eval2_sample.py`(말뭉치에서 검증 표현이 든 실제 문장 표본). 지표: **coverage**(gold 표현 탐지율 = 렉시콘 커버리지) · gloss(뜻풀이) ·
leftover(출발 Slang 잔존) · meaning_cos(표준어 풀이문↔출력 임베딩 코사인) · keyword(뜻 키워드 일치) · style(`make train-style`로 만든 출처 기반
말투 분류기 확률, 근사치) · 지연. 리포트 `data/eval/reports/*-v2-*.md|json`. 수치는 `SUMMARY.md` §6.

## 7.5 렉시콘 채굴 (ADR-008 3.2 — 말뭉치에서 사전을 키운다)

수집기(`data/collect`)가 `corpus_sources/corpus_docs/corpus_sents`와 참고 사전 후보(`term_candidates`, 나무위키·위키낱말 gloss)를 채우면,
네 단계가 그 위에서 돈다. 로직은 `app/services/mining_service.py`(테스트 `tests/test_mining.py`), CLI는 `data/scripts/`.

| 단계 | 스크립트 | 하는 일 | 쓰는 것 → 만드는 것 |
| --- | --- | --- | --- |
| ① 태깅 | `tag_corpus.py [--source CODE] [--batch 2000] [--max N] [--loop]` | `tagged_at IS NULL` 문장을 id 순으로 Spot(kiwi+렉시콘 인덱스) → `term_ids`. 표현이 든 문장만 e5 임베딩(passage). 10배치마다 터치된 표현의 `term_stats`(출처별 문장·문서 수), `slang_terms.freq/usage`, `senses.usage`(자기 집단 하한 0.5), `sense_evidence`(sense당 quality 상위 50, weight=quality), `senses.centroid` 갱신. 렉시콘이 바뀌면 인덱스 재적재. `corpus_sents` 크기(인덱스 포함)가 `CORPUS_MAX_GB`×0.9를 넘으면 임베딩만 멈추고 태깅은 계속 | corpus_sents, slang_terms → term_ids·embedding·tagged_at, term_stats, usage, sense_evidence, centroid |
| ② 채굴 | `mine_terms.py [--source CODE] [--sample 300000]` | 출처별 표본에서 kiwi 미등록(OOV) 어간·사전에 없는 합성 줄임말('오운완'류)·`extract_words` 결과를 모아 빈도 ≥ `MINE_MIN_FREQ`이고 `slang_terms`에 없는 것만 `term_candidates`에 upsert(`freq_by_source`, 집단 `usage`, 증거 ≤5 — 이메일·전화번호 든 문장 제외, `score`). 이미 gloss만 있던 후보에는 말뭉치 빈도·증거를 병합 | corpus_sents → term_candidates(new) |
| ③ 초안 | `draft_senses.py [--limit 1500] [--min-score S]` | `new` 후보를 점수 순으로 LLM(`prompts/draft_sense.md`)에 묻는다: 뜻(≤40자)·어감·극성·변이형·lemma·pos·어감·유래·시기·집단 힌트·증거 색인·confidence. `is_slang=false`·멸칭(`BLOCKLIST`+`is_slur`)은 `rejected`. 후보마다 커밋 → 중단 후 재실행하면 이어서. Ollama 7.8B CPU ≈ 후보당 10~15초 | term_candidates(new) → drafted / rejected |
| ④ 승격 | `promote_terms.py [--limit 200] [--dry-run] [--undo-source namuwiki]` | `drafted` → `slang_terms`+`senses`(+`examples` source=corpus, `sense_evidence`). 참고 사전 gloss **and** confidence ≥ `MINE_AUTO_VERIFY_MIN_CONF`(0.6) → `status=verified, source=<namuwiki|wiktionary|urimalsaem>, senses.gloss_source=<사전>`; 아니면 `ai_candidate, source=corpus, gloss_source=llm`(사전 화면 비노출, `/admin/verify`). 집단 = `group_hint` → usage argmax(gen·org) → 언어 기본값. **시드·사람 검증 뜻은 덮어쓰지 않는다**: 같은 집단 sense가 있으면 증거·변이형만 붙이고(`attached`), 다른 집단이고 증거가 뒷받침하면 sense만 추가(`sense_added`). 끝에 기존 문장 재탐지(trgm ILIKE) → 통계·usage·centroid → `term_embeddings` → 인덱스 무효화 | term_candidates(drafted) → slang_terms/senses/examples/sense_evidence, promoted |

```bash
# 수집기와 같이 계속 돌리기 (재개 가능, 로그는 JSON 라인)
make tag-corpus ARGS="--loop"                     # 또는 컨테이너 안에서: nohup uv run python ../../data/scripts/tag_corpus.py --loop > ../../data/raw/logs/tag.log 2>&1 &
make tag-corpus ARGS="--loop --no-embed"          # CPU가 임베딩을 못 따라가면: 태깅만 빨리(≈1000문장/s) …
make tag-corpus ARGS="--loop --embed-only"        # … 임베딩은 별도 프로세스가 뒤에서 (배치는 FOR UPDATE SKIP LOCKED → 여러 개 띄워도 됨)
make mine-terms                                   # 문장 20만+ 모인 뒤 (출처별 표본 30만)
make draft-senses ARGS="--limit 1500"             # 백그라운드 권장 (4~5시간)
make promote-terms ARGS="--limit 200 --dry-run"   # 먼저 미리보기, 괜찮으면 --dry-run 떼고
make promote-terms ARGS="--loop --fast-gloss --every 200 --minutes 20"   # 초안 200건/20분마다 자동 승격 + gloss-only 빠른 경로
make promote-terms ARGS="--purge-standard"        # 잘못 올라간 표준어 표현·시드에 덧붙은 sense·임시 sense 중복 정리
make promote-terms ARGS="--purge-derogatory --dry-run"   # register '비하'+인물·진영·팬덤 단서 표현 목록 → --dry-run 떼면 삭제
make mine-terms ARGS="--count-glosses 4000 --min-chars 3"   # 참고 사전 후보의 말뭉치 빈도·증거를 trgm 으로 직접 세기
make tag-corpus ARGS="--retag-all --max 2000 --no-embed"    # 대량 승격 뒤 전체 재태깅 (tagged_at 리셋 → 루프가 이어서)
make lexicon N=200                                # 네 단계를 순서대로 한 번
```

**빠른 경로(--fast-gloss)**: 참고 사전 gloss 가 있고 말뭉치 빈도 ≥ `MINE_MIN_FREQ` 인 후보를 LLM 없이 gloss 첫 문장(≤60자, 위키 마크업·'…을 뜻하는 말이다' 꼬리 정리)으로
`ai_candidate / source=gloss / confidence 0.5` 로 즉시 올린다(sense 에 `relation_hint='gloss'` 표시). 뒤에 LLM 초안이 오면 그 sense 를 초안 집단으로 옮겨 덮어쓰고 규칙대로 verified 로 올린다(`upgraded`).
영어 wiktionary 후보(free·cat 같은 일반 단어 1.8만 개)는 `--fast-gloss-en` 을 켜야 들어간다.
**표준어 게이트**: kiwi 기본 사전 기준으로 접속·부사·용언 기본형·흔한 명사(합성)인 표면형(`하지만`·`그래도`·`가지다`·`공무원 시험`)은 후보·초안·승격 어디서든 `junk:standard:*` 로 거절한다 — 참고 사전 제목과 작은 LLM 의 `is_slang` 판정이 넓게 잡아 오기 때문.
초안 생성은 로컬 Ollama(`draft_senses.py`, 후보당 10~60초) 대신 **호스트 Claude CLI**로 한다: `make draft-claude` (= `data/scripts/draft_senses_claude.py`,
초안의 `equivalents {집단: [한 마디…]}` 는 승격 때 `equivalents(verified_level='auto', note='claude-cli')` 로 들어간다(뜻풀이 패턴·멸칭·중복 제외; 시드·사람 등가 표현은 건드리지 않음).
`senses.usage` 는 sense 마다 다르다: 자기 집단 max(term usage, 0.5) · 같은 표현의 다른 sense 주 집단 ×0.3 · 나머지 그대로, 증거 문장 ≥20 이면 증거 출처 분포로 따로 계산(다의어 '나중에' gen20 vs org_dev 가 갈린다).
Sonnet, 작업자 6 × 30건/호출 ≈ 130~200건/분, 호출당 약 $0.13, 로그 `data/raw/logs/draft_claude.log`). 같은 draft 규약(`mining_service.clean_draft`)에
`equivalents`(그 집단이 실제로 쓰는 한 마디 → `verified_level='auto'` 등가 표현)와 `is_derogatory`(인물·진영 비하 별명 → 거절)가 더해진다.
후보 상태 `drafting`은 이 스크립트가 집은 것(30분 지나면 `new`로 복귀, `--reset-drafting`으로 즉시).

점검 SQL: `select status, source, count(*) from slang_terms group by 1,2` (자동 검증 `verified/namuwiki` vs `ai_candidate/corpus`),
`select status, count(*) from term_candidates group by 1`, `select count(*) filter (where tagged_at is not null), count(embedding) from corpus_sents`,
`select count(*) from senses where centroid is not null`, `select pg_size_pretty(pg_total_relation_size('corpus_sents'))`.
되돌리기: `promote_terms.py --undo-source namuwiki`(그 source로 승격된 표현을 지우고 후보를 `drafted`로; 시드·사람 검증은 건드리지 않음).
설정: `MINE_MIN_FREQ`(5) · `MINE_DRAFT_BATCH`(20) · `MINE_AUTO_VERIFY_GLOSS`/`MINE_AUTO_VERIFY_MIN_CONF` · `MINE_TAG_BATCH` · `MINE_EMBED_BATCH`(256) ·
`MINE_EVIDENCE_PER_SENSE`(50) · `MINE_SENSE_USAGE_FLOOR`(0.5) · `MINE_SAMPLE` · `MINE_KIWI_WORKERS` · `CORPUS_MAX_GB`. 마이그레이션 `0004_mining`: `corpus_sents.tagged_at` + 부분 인덱스 2개.

## 7b. 말뭉치 수집 (`data/collect`, ADR-008 3장)

번역 v2의 렉시콘·말뭉치를 채우는 수집기. `corpus_sources / corpus_docs / corpus_sents`(말뭉치)와 `term_candidates`(사전 후보: 표면형 + 출처별 뜻)를 채운다.
채굴(후보 → senses)과 문장 임베딩·`term_ids` 태깅은 채굴 파이프라인 몫이라 여기서는 비워 둔다.

```bash
make collect-sources            # 출처 표 (enabled·문서·문장·후보 수·텍스트 바이트). 레지스트리를 DB에 동기화도 한다
make collect SRC=hf_dc_comments # 한 출처 (앞에서 멈춘 자리부터 이어서)
make collect-bg SRC=clien_park  # 백그라운드 (로그 data/raw/logs/<code>.log). 사이트마다 프로세스 하나씩만
make collect SRC=all            # DB에서 enabled 인 출처 전부 (COLLECT_ENABLED_SOURCES 가 있으면 그 교집합)
make collect SRC=namuwiki ARGS="--max-docs 5000 --max-minutes 10 --reset-cursor"
make collect-status             # 출처별 행 수·커서·시간당 처리량, 테이블 용량 vs 상한
make collect-stop SRC=clien_park
```

**출처와 라이선스** (`data/collect/registry.py`가 단일 기준, `group_priors`는 명시적 가정):

| 코드 | 무엇 | 라이선스 / 상태 |
| --- | --- | --- |
| `hf_dc_comments` | DC 댓글 11만 (HF Dasool) | Apache-2.0 |
| `hf_kcbert` | 네이버 뉴스 댓글 2019–20 (HF Bingsu), 26샤드 중 4개 | CC BY-SA 4.0 |
| `namuwiki` / `namuwiki_2021` | 나무위키 덤프에서 신조어·은어·유행어·줄임말·밈 문서 → 후보 | CC BY-NC-SA 2.0 KR — **상업 출시 전 검토** |
| `wiktionary_ko` / `wiktionary_en` | 위키낱말사전 덤프의 속어·은어 / slang·Internet slang 뜻 → 후보 | CC BY-SA |
| `clien_park`·`clien_kin`·`clien_cm_baby` | 클리앙 (글 id 순회, robots가 쿼리스트링 금지) | 사이트 약관, 본문만 |
| `82cook_free`, `ruliweb_humor`·`ruliweb_free` | 82cook 자유게시판, 루리웹 유머·자유 | 사이트 약관, 본문만 |
| `dcinside_*` | 디시 갤러리 5개 (dcbest·hit·programming·job·baseball) | **기본 꺼짐** — 아래 참고 |
| `ppomppu_freeboard` | 뽐뿌 자유게시판 | 기본 꺼짐 — 이 서버 IP에서 403이라 선택기 미검증 |
| `reddit_genz` | r/GenZ·teenagers·youngadults (OAuth) | 기본 꺼짐 — `REDDIT_CLIENT_ID/SECRET` 필요 |
| `urimalsaem` | 우리말샘 API로 후보 뜻 보강 | 기본 꺼짐 — `URIMALSAEM_KEY` 필요 |
| `urban_dictionary` | HF daspartho/urban_dictionary → 영어 후보 | 기본 꺼짐 — 라이선스 불명 |
| `local_files` | `data/raw/local_files/*.jsonl|*.txt` (AI Hub·모두의말뭉치 등 사람이 승인받아 둔 것) | 파일별 |

**켜고 끄기**: `collect.py enable <code>` / `disable <code>` 가 `corpus_sources.enabled` 를 바꾼다(레지스트리 동기화가 사람이 바꾼 값을 덮지 않는다).
Reddit·우리말샘은 `.env` 에 자격증명을 넣고 `enable`. 디시는 robots `*` 가 `Allow: /` 지만 GPTBot·ClaudeBot 등 **AI 학습 크롤러를 이름으로 차단**한다
— 사이트가 AI 용도 수집을 원치 않는다는 신호라 기본 꺼짐이고, 켜는 건 사람이 알고 결정한다. 켜도 요청 전 robots.txt를 다시 읽어 금지 갤러리(cat·dog·stock_new…)는 건너뛴다.
더쿠(`Content-Signal: ai-train=no`)·에펨코리아·인스티즈·엠엘비파크·네이트판·네이버카페는 정책상 구현하지 않았다(테스트가 확인).

**지키는 것**: robots.txt(와일드카드·가장 긴 일치, 우리 UA 기준) · 호스트당 요청 간격 `COLLECT_DELAY_S`(기본 2초)·동시 1 · 429/5xx 지수 백오프, 403 두 번이면 그 출처 중단
· 닉네임·사용자 id·IP·이미지·링크 URL은 저장하지 않음(본문·댓글 텍스트, 글 id, 게시판, 시각, 제목만) · 글 해시로 중복 제거 · `CORPUS_MAX_GB`(기본 10) 를 배치마다 확인하고 멈춤.

**지우기**: `collect.py purge <code> --yes` — 그 출처의 문서·문장, 그 출처 gloss(만 가진 새 후보)와 커서를 지운다. 수집 데이터는 출처 단위로 지울 수 있게 설계했다.

## 8. 테스트 배포 (`docker-compose.prod.yml`)

```bash
cp .env.prod.example .env.prod      # DOMAIN, POSTGRES_PASSWORD, JWT_SECRET, LLM/임베딩/Whisper 키, SMTP, OAuth
make prod-up && make prod-seed      # Caddy가 DOMAIN 인증서 자동 발급 (LOS-5 HTTPS), /api는 SSE 버퍼링 없이 프록시
```
API 이미지는 torch 없이(로컬 모델 그룹 제외) — API 임베딩·Whisper API 전제.

## 9. 자격증명·외부 환경이 없어 '설정하면 켜지는' 상태로 둔 것

| 항목 | 지금 | 켜는 법 |
| --- | --- | --- |
| 카카오·Google 로그인 | 501 `OAUTH_DISABLED`. 리디렉트→콜백(`/oauth/{provider}`)→서명 state 검증→코드 교환→사용자 연결까지 구현·테스트(공급사는 Mock) | 공급사 앱 등록(리디렉트 URI `{APP_BASE_URL}/oauth/{provider}`) → `OAUTH_*` |
| 인증·재설정 메일 | console (개발 모드에서 링크를 화면에 표시) | `MAIL_PROVIDER=smtp` + `SMTP_*` |
| Whisper API (TBD-2 1순위) | 로컬 faster-whisper | `STT_PROVIDER=openai` + 키 |
| API LLM·임베딩 | 로컬 Ollama·e5 | 키 + `EMBED_DIM=1536` 후 DB 재시드 |
| Web Push | 앱 내 알림(notifications)으로 대체 (IR-4 허용) | — |
| 실제 배포·HTTPS·CI 실행 | 설정 파일만 (로컬에서 이미지 빌드 확인) | 서버·도메인·GitHub |
| 구독 결제 | 설정 화면 표시만 (명세 범위 밖) | — |
| Reddit 말뭉치 (영어 Gen Z) | 어댑터만(`data/collect/adapters/reddit.py`). 비인증 접근은 Reddit이 차단 | Reddit 앱(script) 등록 → `REDDIT_CLIENT_ID/SECRET` → `make collect-bg SRC=reddit_genz` |
| 우리말샘 신어 뜻 | 어댑터만 | `URIMALSAEM_KEY`(opendict.korean.go.kr 무료 발급) → `collect.py run urimalsaem` |
| 뽐뿌 | 이 서버 IP에서 모든 UA 403 | 다른 네트워크에서 `collect.py enable ppomppu_freeboard` |

## 10. 명세와 다르게 한 것

`docs/개발명세서.md` 부록 v1.1과 `docs/adr/001~007`에 근거와 함께 정리했다 (006: 사전 오염·남용 방지 경계, 007: 데모 무대 대신 제품 레이아웃). 요약: 원문은 원문 저장을 켜도 카드에 복사하지 않음 ·
형태소 분석 대신 n-gram+어간 매칭 · Lv1은 인증 퀴즈 통과로(채택 순환 해소) · 질문에 `term` 컬럼 · 보조 테이블 2개(answer_reports, term_votes) ·
SSE `done`에 교체용 `phrase` · CPU 로컬 모델용 타임아웃·임계 보정값.
