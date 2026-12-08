# 알쓸말

받은 서류를 넣으면 서명하거나 돈을 내기 전에 **한 번 더 확인할 곳**과 **놓치면 안 되는 기한**을 쉬운 말로 짚어 주는 웹 앱입니다.
임대차계약서, 세금 고지서, 근로계약서처럼 읽기 어려운 서류를 받은 세입자와 소규모 사업주를 위해 만들었습니다.

> 알쓸말은 서류를 쉽게 풀어 주는 정보 서비스입니다. 법률·세무·노무 자문이 아니며, 점검 규칙과 근거는 아직 전문가 검수 전입니다.

---

## 목차

1. [무엇을 하나요](#무엇을-하나요)
2. [만들 때 지킨 원칙](#만들-때-지킨-원칙)
3. [기술 스택](#기술-스택)
4. [폴더 구조](#폴더-구조)
5. [시작하기](#시작하기)
6. [자주 쓰는 명령](#자주-쓰는-명령)
7. [AI 설정](#ai-설정)
8. [그 밖의 설정](#그-밖의-설정)
9. [시험](#시험)
10. [배포](#배포)
11. [데이터 도구](#데이터-도구)
12. [숨겨 둔 기능](#숨겨-둔-기능)
13. [이 저장소에 없는 것](#이-저장소에-없는-것)

---

## 무엇을 하나요

서류 하나를 넣으면 세 단계로 보여 줍니다.

| 단계 | 하는 일 |
| --- | --- |
| **1. 서류 넣기** | 사진을 찍거나, PDF·워드(.docx)·한글(.hwpx)·글 파일을 고르거나, 내용을 붙여넣거나, 말로 입력합니다. 서류 종류는 자동으로 알아봅니다. |
| **2. 점검 결과** | 한 번 더 볼 곳을 중요한 순서로 보여 줍니다. 항목을 펼치면 쉬운 설명과 원문 문장, 근거, 확신도가 나옵니다. 날짜·금액·'이하/미만'·'및/또는'처럼 놓치기 쉬운 부분은 색으로 표시합니다. |
| **3. 기한 카드와 알림** | 서류에서 찾은 기한을 카드로 만들고 알림을 보냅니다. 날짜가 원문에 적힌 것인지, 계산한 것인지도 함께 보여 줍니다. |

그 밖에 이런 기능이 있습니다.

- **용어 풀이**: 서류에 나온 어려운 말을 사람이 직접 쓴 용어 사전(135개)으로 풀어 줍니다. 원문에서 밑줄 친 말을 누르면 그 자리에서 뜻이 나옵니다.
- **여러 언어**: 설명은 한국어, English, 中文, Tiếng Việt, 日本語로 볼 수 있습니다. 화면은 한국어와 영어를 지원합니다.
- **원문과 번역 함께 보기**: 설명 언어가 한국어가 아니면, 근거로 보여 주는 원문 문장 아래에 그 언어의 번역이 붙습니다.
- **서류에 대해 묻기**: 서류 내용을 근거로 답합니다. 근거 문장을 원문에서 찾은 답만 보여 줍니다.
- **서명 전 체크리스트**: 서류 종류마다 서명·납부 전에 확인할 것을 보여 줍니다. 서류를 넣기 전에도 볼 수 있습니다.
- **캘린더 내보내기**: 기한을 .ics 파일로 내보냅니다.
- **체험과 저장**: 로그인 없이 하루 3건까지 체험할 수 있습니다. 로그인하면 결과를 저장하고 기한 알림을 받습니다.

**지원하는 서류**

임대차계약서 · 등기부등본 · 세금 고지서·납부서 · 공문(소명·안내·통지) · 근로계약서 · 지원사업 공고 · 요금·과태료 고지서

각 종류의 가상 예시 서류가 들어 있어서 서류 없이도 바로 써 볼 수 있습니다.

---

## 만들 때 지킨 원칙

**규칙이 먼저, AI는 그다음**
사람이 쓴 점검 규칙(53개)이 먼저 결과를 냅니다. 여기까지는 AI를 부르지 않아서 바로 나옵니다.
AI는 쉬운 설명, 번역, 추가로 볼 곳 찾기, 질문 답변에만 씁니다.

**원문과 맞지 않는 AI 답은 버립니다**
AI가 인용한 문장이 원문에 없거나, 원문에 없는 숫자·날짜가 들어 있으면 보여 주지 않습니다.
번역도 숫자·날짜·'않는다' 같은 부정 표현이 원문과 같은지 확인한 것만 보여 줍니다.

**서류 원문은 서버에 남기지 않습니다**
서버에는 점검 결과만 저장합니다. 원문 문장과 번역은 서류를 넣은 기기에만 둡니다.
사용자가 설정에서 '원문 저장'을 켠 경우만 예외입니다.

**모르는 것은 지어내지 않습니다**
용어 뜻풀이는 사전에 있는 것만 보여 줍니다.

---

## 기술 스택

| 영역 | 사용한 것 |
| --- | --- |
| 서버 | Python 3.12, FastAPI, SQLAlchemy, Alembic, uv |
| DB | PostgreSQL 16 (pgvector, pg_trgm) |
| 웹 | React 18, TypeScript, Vite, Zustand, TanStack Query, PWA |
| 글자 인식 | Tesseract(한국어), Poppler |
| AI | OpenAI 호환 API 어댑터 (OpenAI, Ollama, Claude CLI 브리지 중 선택) |
| 시험 | pytest, Vitest, Testing Library, Playwright |
| 실행·배포 | Docker Compose, Caddy |

---

## 폴더 구조

```text
apps/
├── api/                  서버 (FastAPI)
│   ├── app/
│   │   ├── docs/         문서 점검 엔진: 규칙, 기한, 용어 사전, 원문 대조, 번역 검증
│   │   ├── ai/           AI 어댑터: LLM, 임베딩, 글자 인식, 프롬프트
│   │   ├── routers/      API 경로
│   │   └── services/     업무 로직
│   ├── alembic/          DB 마이그레이션
│   └── tests/            서버 시험 (pytest)
└── web/                  웹 앱 (React)
    ├── src/
    │   ├── screens/      화면: 시작, 문서, 점검 결과, 기한, 용어, 설정 등
    │   ├── components/   여러 화면에서 쓰는 조각
    │   ├── lib/          기기 보관, 화면 번역 사전, 파일 읽기 등
    │   └── api/          API 클라이언트 (타입은 서버의 OpenAPI에서 생성)
    ├── tests/            웹 시험 (Vitest)
    └── e2e/              브라우저 시험 (Playwright)
data/
├── seed/                 시드 데이터
├── scripts/              시드·평가·사전 만들기 스크립트
├── collect/              말뭉치 수집기
└── eval/                 평가 자료
docker/                   Dockerfile, Caddy 설정
```

---

## 시작하기

개발 환경은 Docker 컨테이너 안에서 돌아갑니다. Docker와 Docker Compose가 필요합니다. `make`가 있으면 명령이 짧아집니다.

**1. 내려받고 설정 파일 만들기**

```bash
git clone git@github.com:KKon4/alsseulmal-app.git
cd alsseulmal-app
cp .env.example .env
```

**2. `.env` 채우기**

- `POSTGRES_PASSWORD`: 개발용 DB 비밀번호입니다. 아무 값이나 정하면 됩니다. (필수)
- AI를 쓰려면 `LLM_PROVIDER`, `LLM_API_KEY` 등을 채웁니다. [AI 설정](#ai-설정)을 보세요.
- AI 설정을 비워 두면 규칙과 사전만으로 동작합니다.

**3. 실행하기**

```bash
docker compose up -d          # 처음에는 의존성 설치 → DB 마이그레이션 → 시드 → 서버·웹 실행까지 자동으로 합니다
docker compose logs -f dev    # 진행 상황 보기
```

**4. 열어 보기**

| 주소 | 내용 |
| --- | --- |
| http://localhost:5173 | 웹 앱 |
| http://localhost:8000/docs | API 문서 |
| http://localhost:8000/health | 상태 확인 (`{"ok":true,"db":true,"llm":true}`) |

**참고**

- 개발 모드에서는 인증 메일을 보내지 않고 링크를 화면에 보여 줍니다.
- 원격 서버에서 띄웠다면 SSH 터널로 엽니다: `ssh -L 5173:localhost:5173 -L 8000:localhost:8000 사용자@서버`
- 음성 입력(마이크)은 HTTPS나 localhost에서만 동작합니다. 휴대폰으로 시험하려면 `.env`에 `VITE_HTTPS=1`을 넣으세요. (자체 서명 인증서)
- 주소 끝에 `?demo=1`을 붙이면 발표용 자동 재생 데모가 열립니다. 운영 빌드에서는 꺼집니다.

---

## 자주 쓰는 명령

| 명령 | 하는 일 |
| --- | --- |
| `make up` / `make down` | 컨테이너 켜기 / 끄기 |
| `make logs` / `make sh` | 로그 보기 / 개발 컨테이너 셸 열기 |
| `make seed` | DB 마이그레이션과 시드 |
| `make test` | 서버·웹 시험 (pytest, Vitest) |
| `make lint` | 코드 검사 (ruff, mypy, tsc, ESLint) |
| `make cov` | 서버 시험 커버리지 (60% 미만이면 실패) |
| `make gen-api` | 서버 OpenAPI로 웹의 API 타입 다시 만들기 |
| `make reset-db && make seed` | DB만 초기화 |
| `make eval-docs` | 문서 점검 평가 (`ARGS="--no-llm"`이면 규칙만) |

`.env`에서 `AUTOSTART=0`으로 두었다면 `make api`, `make web`으로 서버와 웹을 직접 띄웁니다.

---

## AI 설정

AI 연결은 `apps/api/app/ai/llm.py` 한 곳에서 처리합니다. `.env`의 `LLM_PROVIDER`로 방식을 고릅니다.

| 방식 | `.env` 설정 | 참고 |
| --- | --- | --- |
| OpenAI 호환 API (권장) | `LLM_PROVIDER=openai_compatible`, `LLM_API_KEY`, `LLM_MODEL` | 임베딩도 API로 쓰려면 `EMBED_PROVIDER=openai_compatible`, `EMBED_DIM=1536` |
| 로컬 Ollama (키 없이) | `LLM_PROVIDER=ollama`, `LLM_BASE_URL=http://ollama:11434/v1` | `make llm`으로 모델을 받습니다. CPU에서는 한 번에 10~25초 걸립니다. |
| Claude CLI 브리지 (개발용) | `LLM_PROVIDER=claude_cli`, `LLM_BASE_URL=http://172.17.0.1:8765/v1`, `LLM_API_KEY=<브리지 토큰>` | 호스트에 Claude CLI 로그인이 필요합니다. 호스트에서 `make llm-bridge`를 먼저 실행합니다. |
| 쓰지 않음 | `LLM_API_KEY`를 비워 둠 | 규칙과 사전 결과만으로 동작합니다. |

- `EMBED_DIM`은 첫 마이그레이션 때 DB에 고정됩니다. 바꾸려면 `make reset-db && make seed`를 실행하세요.
- 시간 제한 같은 세부 설정은 `.env.example`의 주석에 있습니다.

---

## 그 밖의 설정

처음에는 꺼져 있고, 값을 넣으면 켜지는 기능입니다.

| 기능 | 기본 상태 | 켜는 방법 |
| --- | --- | --- |
| 인증·비밀번호 재설정 메일 | 화면에 링크 표시 (개발용) | `MAIL_PROVIDER=smtp`, `SMTP_*` |
| 카카오·Google 로그인 | 꺼짐 | `OAUTH_*` 값 입력. 리디렉트 주소는 `{APP_BASE_URL}/oauth/kakao`, `{APP_BASE_URL}/oauth/google` |
| 음성 파일 받아쓰기 | 꺼짐 | `STT_PROVIDER=openai`(API 키) 또는 `local` |
| 월 AI 비용 상한 | 30,000원 | `MONTHLY_API_BUDGET_KRW` (넘으면 AI 없이 동작) |

---

## 시험

```bash
make test     # 서버 시험(pytest) + 웹 시험(Vitest)
make lint     # ruff, mypy, tsc, ESLint
```

- 서버 시험은 실제 AI를 부르지 않습니다. 가짜 LLM으로 바꿔 끼워 시험합니다.
- 브라우저 시험은 실행 중인 개발 서버에 대고 돌립니다. Playwright가 필요합니다.

  ```bash
  BASE=http://localhost:5173 node apps/web/e2e/smoke.mjs
  ```

  파일 넣기 시험은 시험용 파일 경로를 환경 변수 `FIX`, `PDF2`, `DOCX`, `CP949`로 알려 줘야 합니다.
- GitHub Actions(`.github/workflows/ci.yml`)가 push와 PR마다 코드 검사, 서버·웹 시험, 빌드를 돌립니다.

---

## 배포

서버 한 대에 Docker Compose로 올리는 구성입니다.

```bash
cp .env.prod.example .env.prod    # DOMAIN, POSTGRES_PASSWORD, JWT_SECRET, API 키 등을 채웁니다
make prod-up                      # 이미지를 만들고 실행합니다
make prod-seed                    # 처음 한 번 시드를 넣습니다
```

Caddy가 `DOMAIN`의 HTTPS 인증서를 자동으로 받습니다.

---

## 데이터 도구

사전을 키울 때 쓰는 도구입니다. 앱을 실행하는 데는 필요하지 않습니다.

**말뭉치 수집기** (`data/collect`)

- 공개 데이터셋과 일부 게시판에서 문장을 모읍니다.
- robots.txt와 요청 간격을 지킵니다. 닉네임, 사용자 ID, IP, 이미지는 저장하지 않습니다.
- 약관이나 라이선스가 분명하지 않은 출처는 기본으로 꺼져 있습니다.
- 출처마다 라이선스가 다릅니다(예: 나무위키는 CC BY-NC-SA). 상업적으로 쓰기 전에 `data/collect/registry.py`에서 확인하세요.

**사전 만들기** (`data/scripts`)

모은 문장으로 네 단계를 거쳐 사전을 키웁니다.

1. 표시: 문장 속 표현에 표시를 붙입니다.
2. 후보 찾기: 사전에 없는 새 표현을 찾습니다.
3. 초안: AI로 뜻 초안을 만듭니다.
4. 올리기: 검증 규칙을 통과한 것만 사전에 올립니다.

```bash
make collect-sources        # 출처 목록과 상태 보기
make collect SRC=<출처코드>  # 한 출처에서 모으기
make lexicon N=200          # 사전 만들기 네 단계를 차례로
```

---

## 숨겨 둔 기능

이전 버전의 '조직 말 학습' 기능(신조어·조직 용어 찾기, 학습 카드, 퀴즈, 커뮤니티 질문 등)은 코드를 그대로 두고 기본으로 숨겨 두었습니다.
웹을 빌드할 때 `VITE_FEATURES=o1`(조직 말 학습만) 또는 `VITE_FEATURES=all`(전부)로 켤 수 있습니다.

---

## 이 저장소에 없는 것

- **비밀 값**: `.env`, `.env.prod`는 올리지 않습니다. `.env.example`, `.env.prod.example`을 복사해 직접 채우세요.
- **문서와 데이터**: 설계·회의·사용자 조사 문서, HTML 프로토타입, 수집한 말뭉치, 모델 파일은 이 저장소에 없습니다.
