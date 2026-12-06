"""출처 레지스트리 — 어디서(url) 무엇을(kind) 어떤 라이선스로, 어떤 집단 사전확률(가정)로 모으는지 한 곳에 적는다.

group_priors는 명시적 '가정'이다(ADR-008 5장). 축(gen/org/lang)마다 정규화해 DB에 넣는다.
정책상 제외(theqoo·fmkorea·instiz·mlbpark·pann.nate·cafe.naver)는 여기 없다 — 테스트가 그걸 확인한다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

GROUP_CODES: dict[str, str] = {  # code → axis (data/seed/groups.csv와 같아야 한다)
    "gen10": "gen",
    "gen20": "gen",
    "gen30": "gen",
    "gen40": "gen",
    "gen50": "gen",
    "org_dev": "org",
    "org_sales": "org",
    "org_plan": "org",
    "org_new": "org",
    "lang_ko": "lang",
    "lang_en_genz": "lang",
    "lang_ja": "lang",
}

# AI 용도 수집 거부 신호(Content-Signal ai-train=no) 또는 robots `*` Disallow 로 정책상 제외한 사이트
EXCLUDED_HOSTS = ("theqoo.net", "fmkorea.com", "instiz.net", "mlbpark.donga.com", "pann.nate.com", "cafe.naver.com")


@dataclass
class Source:
    code: str
    name: str
    kind: str  # dataset | crawl | dump | api | file
    adapter: str  # adapters/<module>.py 의 모듈 이름
    license: str = ""
    url: str = ""
    lang: str = "ko"
    group_priors: dict[str, float] = field(default_factory=dict)
    enabled: bool = True
    notes: str = ""
    config: dict[str, Any] = field(default_factory=dict)  # 어댑터별 설정(게시판·샤드 수 등). DB에는 안 들어간다
    requires: tuple[str, ...] = ()  # 비어 있으면 못 켜는 설정 키 (REDDIT_CLIENT_ID 등)


def normalise_priors(priors: dict[str, float]) -> dict[str, float]:
    """축(gen/org/lang)별로 합이 1이 되게 정규화. 모르는 집단 코드는 ValueError."""
    sums: dict[str, float] = {}
    for code, w in priors.items():
        if code not in GROUP_CODES:
            raise ValueError(f"unknown group code: {code}")
        if w < 0:
            raise ValueError(f"negative prior: {code}={w}")
        sums[GROUP_CODES[code]] = sums.get(GROUP_CODES[code], 0.0) + w
    return {c: round(w / sums[GROUP_CODES[c]], 4) for c, w in priors.items() if sums[GROUP_CODES[c]] > 0}


_DC_NOTE = (
    "robots `*`는 Allow:/ 이지만 GPTBot·ClaudeBot 등 AI 학습 크롤러를 이름으로 차단한다 — "
    "사이트가 AI 용도 수집을 원치 않는다는 신호. 그래서 기본 꺼짐: 사람이 알고 켠다(collect.py enable <code>). "
    "요청 전 robots.txt를 다시 읽어 금지 갤러리는 건너뛴다. 닉네임·IP는 저장하지 않는다."
)

SOURCES: list[Source] = [
    # ---------------- 데이터셋 (Hugging Face) ----------------
    Source(
        code="hf_dc_comments",
        name="DC인사이드 댓글 11만 (HF Dasool/DC_inside_comments)",
        kind="dataset",
        adapter="hf_datasets",
        license="Apache-2.0",
        url="https://huggingface.co/datasets/Dasool/DC_inside_comments",
        group_priors={"gen10": 0.3, "gen20": 0.45, "gen30": 0.25},
        notes="갤러리 정보 없는 댓글 모음. 집단 사전확률은 DC 전체 이용자층 가정.",
        config={
            "repo": "Dasool/DC_inside_comments",
            "files": ["data/train-00000-of-00001.parquet"],
            "text_column": "comments",
            "kind": "comment",
        },
    ),
    Source(
        code="hf_kcbert",
        name="네이버 뉴스 댓글 2019–20 (HF Bingsu/KcBERT_Pre-Training_Corpus)",
        kind="dataset",
        adapter="hf_datasets",
        license="CC BY-SA 4.0",
        url="https://huggingface.co/datasets/Bingsu/KcBERT_Pre-Training_Corpus",
        group_priors={"gen20": 0.15, "gen30": 0.3, "gen40": 0.3, "gen50": 0.25, "lang_ko": 1.0},
        notes="일반 대중 댓글. 26샤드 중 기본 4개(config.max_shards)만. 샤드당 ≈330MB parquet.",
        config={
            "repo": "Bingsu/KcBERT_Pre-Training_Corpus",
            "file_glob": "data/train-*.parquet",
            "max_shards": 4,
            "text_column": "text",
            "kind": "comment",
            "board": "news",
        },
    ),
    Source(
        code="namuwiki",
        name="나무위키 2024-06 덤프 (HF wseo/namuwiki) — 신조어·은어 문서 → 후보",
        kind="dataset",
        adapter="namuwiki",
        license="CC BY-NC-SA 2.0 KR",
        url="https://huggingface.co/datasets/wseo/namuwiki",
        group_priors={},
        notes="렉시콘 출처(term_candidates). NC 라이선스 — 상업 출시 전 검토(ADR-008 5장). "
        "문서 본문은 말뭉치에 넣지 않는다.",
        config={
            "repo": "wseo/namuwiki",
            "file_glob": "data/train-*.parquet",
            "title_column": "title",
            "text_column": "text",
        },
    ),
    Source(
        code="namuwiki_2021",
        name="나무위키 2021-03 덤프 (HF heegyu/namuwiki-extracted) — 신조어·은어 문서 → 후보",
        kind="dataset",
        adapter="namuwiki",
        license="CC BY-NC-SA 2.0 KR",
        url="https://huggingface.co/datasets/heegyu/namuwiki-extracted",
        group_priors={},
        enabled=False,
        notes="wseo/namuwiki보다 오래된 덤프. 2024 덤프에서 사라진 표현을 보강할 때만 켠다. 단일 parquet 2.3GB.",
        config={
            "repo": "heegyu/namuwiki-extracted",
            "files": ["namuwiki_20210301_v3.parquet"],
            "title_column": "title",
            "text_column": "text",
            "namespace_column": "namespace",
        },
    ),
    # ---------------- 위키 덤프 ----------------
    Source(
        code="wiktionary_ko",
        name="한국어 위키낱말사전 덤프 — 속어·은어·신조어 라벨 → 후보",
        kind="dump",
        adapter="wiktionary",
        license="CC BY-SA 4.0",
        url="https://dumps.wikimedia.org/kowiktionary/latest/kowiktionary-latest-pages-articles.xml.bz2",
        group_priors={},
        notes="data/raw/dumps/ 에 내려받아 스트리밍 파싱(47MB).",
        config={"edition": "ko", "lang": "ko"},
    ),
    Source(
        code="wiktionary_en",
        name="English Wiktionary dump — senses labelled slang / Internet slang → 후보",
        kind="dump",
        adapter="wiktionary",
        license="CC BY-SA 4.0",
        url="https://dumps.wikimedia.org/enwiktionary/latest/enwiktionary-latest-pages-articles.xml.bz2",
        lang="en",
        group_priors={"lang_en_genz": 1.0},
        notes="1.6GB bz2. 'informal'만으로는 안 뽑고 slang 라벨이 있어야 한다.",
        config={"edition": "en", "lang": "en"},
    ),
    # ---------------- 커뮤니티 크롤 ----------------
    Source(
        code="clien_park",
        name="클리앙 모두의공원",
        kind="crawl",
        adapter="boards",
        license="사이트 약관 (연구용 수집, 본문만)",
        url="https://www.clien.net/service/board/park",
        group_priors={
            "gen30": 0.4,
            "gen40": 0.35,
            "gen20": 0.15,
            "gen50": 0.1,
            "org_dev": 0.3,
            "org_plan": 0.2,
            "org_sales": 0.1,
        },
        notes="robots: /service/board/ 허용, 쿼리스트링 금지 → 글 id를 내려가며 순회. 글·댓글 분리 저장.",
        config={"site": "clien", "board": "park"},
    ),
    Source(
        code="clien_kin",
        name="클리앙 모두의질문",
        kind="crawl",
        adapter="boards",
        license="사이트 약관 (연구용 수집, 본문만)",
        url="https://www.clien.net/service/board/kin",
        group_priors={"gen30": 0.4, "gen40": 0.35, "gen20": 0.15, "gen50": 0.1, "org_dev": 0.3, "org_plan": 0.2},
        notes="질문·답변 형식의 대화체.",
        config={"site": "clien", "board": "kin"},
    ),
    Source(
        code="clien_cm_baby",
        name="클리앙 육아 소모임",
        kind="crawl",
        adapter="boards",
        license="사이트 약관 (연구용 수집, 본문만)",
        url="https://www.clien.net/service/board/cm_baby",
        group_priors={"gen30": 0.5, "gen40": 0.4, "gen20": 0.1},
        notes="30·40대 부모 말투.",
        config={"site": "clien", "board": "cm_baby"},
    ),
    Source(
        code="dcinside_dcbest",
        name="디시인사이드 실시간 베스트",
        kind="crawl",
        adapter="boards",
        license="사이트 약관 (연구용 수집, 본문만)",
        url="https://gall.dcinside.com/board/lists/?id=dcbest",
        group_priors={"gen10": 0.3, "gen20": 0.45, "gen30": 0.25},
        enabled=False,
        notes=_DC_NOTE,
        config={"site": "dcinside", "board": "dcbest", "comment_pages": 3},
    ),
    Source(
        code="dcinside_hit",
        name="디시인사이드 힛갤러리 (2023-10 갱신 중단, 아카이브)",
        kind="crawl",
        adapter="boards",
        license="사이트 약관 (연구용 수집, 본문만)",
        url="https://gall.dcinside.com/board/lists/?id=hit",
        group_priors={"gen10": 0.2, "gen20": 0.45, "gen30": 0.35},
        enabled=False,
        notes=_DC_NOTE,
        config={"site": "dcinside", "board": "hit", "comment_pages": 3},
    ),
    Source(
        code="dcinside_programming",
        name="디시인사이드 프로그래밍 갤러리",
        kind="crawl",
        adapter="boards",
        license="사이트 약관 (연구용 수집, 본문만)",
        url="https://gall.dcinside.com/board/lists/?id=programming",
        group_priors={"gen20": 0.55, "gen30": 0.35, "gen10": 0.1, "org_dev": 0.8, "org_new": 0.2},
        enabled=False,
        notes=_DC_NOTE,
        config={"site": "dcinside", "board": "programming", "comment_pages": 2},
    ),
    Source(
        code="dcinside_job",
        name="디시인사이드 취업 갤러리",
        kind="crawl",
        adapter="boards",
        license="사이트 약관 (연구용 수집, 본문만)",
        url="https://gall.dcinside.com/board/lists/?id=job",
        group_priors={"gen20": 0.7, "gen30": 0.3, "org_new": 0.8, "org_sales": 0.1, "org_plan": 0.1},
        enabled=False,
        notes=_DC_NOTE,
        config={"site": "dcinside", "board": "job", "comment_pages": 2},
    ),
    Source(
        code="dcinside_baseball",
        name="디시인사이드 국내야구 갤러리",
        kind="crawl",
        adapter="boards",
        license="사이트 약관 (연구용 수집, 본문만)",
        url="https://gall.dcinside.com/board/lists/?id=baseball_new11",
        group_priors={"gen10": 0.15, "gen20": 0.5, "gen30": 0.35},
        enabled=False,
        notes=_DC_NOTE,
        config={"site": "dcinside", "board": "baseball_new11", "comment_pages": 2},
    ),
    Source(
        code="ppomppu_freeboard",
        name="뽐뿌 자유게시판",
        kind="crawl",
        adapter="boards",
        license="사이트 약관 (연구용 수집, 본문만)",
        url="https://www.ppomppu.co.kr/zboard/zboard.php?id=freeboard",
        group_priors={"gen30": 0.4, "gen40": 0.4, "gen50": 0.2},
        enabled=False,
        notes="robots /zboard/ 허용이지만 2026-10-17 이 서버 IP에서 모든 UA에 403 → 선택기 미검증, 기본 꺼짐. "
        "다른 망에서 켜서 확인.",
        config={"site": "ppomppu", "board": "freeboard"},
    ),
    Source(
        code="82cook_free",
        name="82cook 자유게시판",
        kind="crawl",
        adapter="boards",
        license="사이트 약관 (연구용 수집, 본문만)",
        url="https://www.82cook.com/entiz/enti.php?bn=15",
        group_priors={"gen40": 0.45, "gen50": 0.4, "gen30": 0.15},
        notes="40·50대 여성 비중이 높은 커뮤니티(가정). 목록 → read.php?num= 순회.",
        config={"site": "82cook", "board": "15"},
    ),
    Source(
        code="ruliweb_humor",
        name="루리웹 유머 게시판",
        kind="crawl",
        adapter="boards",
        license="사이트 약관 (연구용 수집, 본문만)",
        url="https://bbs.ruliweb.com/community/board/300143",
        group_priors={"gen20": 0.45, "gen30": 0.4, "gen10": 0.15},
        notes="robots: view=·cate= 등 쿼리 금지, page=는 허용.",
        config={"site": "ruliweb", "board": "300143"},
    ),
    Source(
        code="ruliweb_free",
        name="루리웹 자유 게시판",
        kind="crawl",
        adapter="boards",
        license="사이트 약관 (연구용 수집, 본문만)",
        url="https://bbs.ruliweb.com/community/board/300148",
        group_priors={"gen20": 0.45, "gen30": 0.4, "gen10": 0.15},
        notes="",
        config={"site": "ruliweb", "board": "300148"},
    ),
    # ---------------- API ----------------
    Source(
        code="reddit_genz",
        name="Reddit r/GenZ · r/teenagers · r/youngadults",
        kind="api",
        adapter="reddit",
        license="Reddit Data API Terms (비상업 연구)",
        url="https://oauth.reddit.com",
        lang="en",
        group_priors={"gen10": 0.4, "gen20": 0.6, "lang_en_genz": 1.0},
        enabled=False,
        requires=("REDDIT_CLIENT_ID", "REDDIT_CLIENT_SECRET"),
        notes="비인증 접근은 차단됨 → OAuth client_credentials. REDDIT_CLIENT_ID/SECRET 없으면 꺼짐.",
        config={"subreddits": ["GenZ", "teenagers", "youngadults"], "listing": "new", "comments_per_post": 60},
    ),
    Source(
        code="urimalsaem",
        name="우리말샘 Open API — 후보 뜻 보강",
        kind="api",
        adapter="urimalsaem",
        license="CC BY-SA 2.0 KR (국립국어원)",
        url="https://opendict.korean.go.kr/api/search",
        group_priors={},
        enabled=False,
        requires=("URIMALSAEM_KEY",),
        notes="term_candidates 중 우리말샘 뜻이 없는 후보를 조회해 glosses에 보강한다. 키 없으면 꺼짐.",
        config={"batch": 200},
    ),
    Source(
        code="urban_dictionary",
        name="Urban Dictionary (HF daspartho/urban_dictionary)",
        kind="dataset",
        adapter="urban_dictionary",
        license="불명 (데이터셋에 라이선스 표기 없음)",
        url="https://huggingface.co/datasets/daspartho/urban_dictionary",
        lang="en",
        group_priors={"lang_en_genz": 1.0},
        enabled=False,
        notes="라이선스 불명 → 기본 꺼짐. 켜면 word/definition/example → 영어 후보.",
        config={"repo": "daspartho/urban_dictionary", "file_glob": "data/*.parquet"},
    ),
    # ---------------- 사람이 내려받아 두는 파일 ----------------
    Source(
        code="local_files",
        name="로컬 파일 (data/raw/local_files/*.jsonl|*.txt — AI Hub·모두의말뭉치 등 사람이 승인받아 둔 것)",
        kind="file",
        adapter="local_files",
        license="파일별 (사람이 확인)",
        url="",
        group_priors={"lang_ko": 1.0},
        notes="jsonl 한 줄 = {text, external_id?, board?, kind?, posted_at?, title?}. txt 한 줄 = 글 하나.",
        config={"dir": "local_files"},
    ),
]

BY_CODE: dict[str, Source] = {s.code: s for s in SOURCES}


def get(code: str) -> Source:
    if code not in BY_CODE:
        raise KeyError(f"unknown source: {code} (known: {', '.join(BY_CODE)})")
    return BY_CODE[code]
