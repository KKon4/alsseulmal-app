"""data/collect 수집기 테스트 — 네트워크 없음.

순수 함수(clean_text·split_sents·quality·hash·parse_dt), 레지스트리 정합성, robots/HTTP(모의 전송),
각 사이트·위키 파서(인라인 픽스처), 나무위키 판정, Sink 중복 제거·용량 상한(테스트 DB).
실제 네트워크가 필요한 검사는 COLLECT_LIVE=1 일 때만 돈다.
"""

import io
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "data"))

from collect import registry  # noqa: E402
from collect.adapters import boards, local_files, namuwiki, reddit, urban_dictionary, urimalsaem, wiktionary  # noqa: E402
from collect.base import (  # noqa: E402
    Candidate,
    Doc,
    Http,
    RateLimiter,
    RobotsCache,
    Sink,
    SizeCapReached,
    SourceBlocked,
    clean_text,
    corpus_bytes,
    get_sync_engine,
    load_state,
    parse_dt,
    quality,
    split_sents,
    text_hash,
    upsert_sources,
)

UA = "alsseulmal-collector/0.1 (+test)"


# ---------------------------------------------------------------- 텍스트
def test_clean_text_strips_html_urls_pii():
    s = "<p>안녕 <b>세상</b></p><br>보기 https://example.com/x?y=1 와 www.naver.com 메일 a.b@test.co.kr 전화 010-1234-5678 @닉네임님 ok​﻿"
    out = clean_text(s)
    assert "<" not in out and "http" not in out and "naver" not in out
    assert "@" not in out and "010" not in out and "​" not in out
    assert out.startswith("안녕 세상")
    assert "보기" in out and "ok" in out


def test_clean_text_whitespace_and_nfc():
    s = "가　나   다\n\n\n라  \n마"
    out = clean_text(s)
    assert out == "가 나 다\n라\n마"
    # NFD → NFC
    assert clean_text("한") == "한"


def test_text_hash_normalises():
    assert text_hash("폼  미쳤다 ") == text_hash("폼 미쳤다")
    assert text_hash("ABC") == text_hash("abc")
    assert text_hash("a") != text_hash("b")
    assert len(text_hash("x")) == 40


def test_split_sents():
    s = "오늘 밥 먹었다. 진짜 맛있었음! 근데 비쌈ㅋㅋㅋ 다음엔 안 갈 듯...\n둘째 줄은 따로."
    out = split_sents(s)
    assert out == ["오늘 밥 먹었다.", "진짜 맛있었음!", "근데 비쌈ㅋㅋㅋ", "다음엔 안 갈 듯...", "둘째 줄은 따로."]
    # 2글자 미만 조각은 앞 문장에 붙인다
    assert split_sents("좋다. ㅋ") == ["좋다. ㅋ"]
    assert split_sents("") == []


def test_quality():
    assert quality("오늘 점심은 뭐 먹을까 고민이네요") >= 0.9
    assert quality("ㅋㅋㅋㅋㅋㅋㅋㅋㅋ") == 0.0
    assert quality("짧다") == 0.0
    assert quality("자세한 건 http://x.co 참고") == 0.0
    assert quality("12345678 90 1234") < 0.5
    assert quality("아" * 500) == 0.0
    assert 0.0 < quality("가나다라마바사 " * 40) < 1.0  # 200~400자: 감쇠
    assert quality("the quick brown fox jumps over the lazy dog") >= 0.9


def test_parse_dt():
    assert parse_dt("2026-10-17T10:39:27+09:00") == datetime.fromisoformat("2026-10-17T10:39:27+09:00")
    d = parse_dt("2024.06.04 11:24:07")
    assert d is not None and d.year == 2024 and d.utcoffset().total_seconds() == 9 * 3600
    assert parse_dt("2026.10.17 (10:37:52)") is not None
    assert parse_dt("26/10/12") is not None
    assert parse_dt("not a date") is None and parse_dt(None) is None


# ---------------------------------------------------------------- 레지스트리
def test_registry_sanity():
    codes = [s.code for s in registry.SOURCES]
    assert len(codes) == len(set(codes))
    for s in registry.SOURCES:
        for g in s.group_priors:
            assert g in registry.GROUP_CODES, (s.code, g)
        norm = registry.normalise_priors(s.group_priors)
        by_axis: dict[str, float] = {}
        for g, w in norm.items():
            by_axis[registry.GROUP_CODES[g]] = by_axis.get(registry.GROUP_CODES[g], 0) + w
        for axis, total in by_axis.items():
            assert abs(total - 1.0) < 0.01, (s.code, axis, total)
        assert s.kind in ("dataset", "crawl", "dump", "api", "file")
        for host in registry.EXCLUDED_HOSTS:
            assert host not in s.url, (s.code, host)
        assert (ROOT / "data" / "collect" / "adapters" / f"{s.adapter}.py").exists(), s.adapter
        assert len(s.code) <= 40 and len(s.name) <= 120
    # 집단 코드는 시드 CSV와 같아야 한다
    import csv

    with open(ROOT / "data" / "seed" / "groups.csv", encoding="utf-8") as f:
        seed_codes = {r["code"]: r["axis"] for r in csv.DictReader(f)}
    assert seed_codes == registry.GROUP_CODES
    # DC·레딧·우리말샘·어반은 기본 꺼짐
    for code in ("dcinside_dcbest", "reddit_genz", "urimalsaem", "urban_dictionary", "ppomppu_freeboard"):
        assert registry.get(code).enabled is False


def test_normalise_priors_rejects_unknown():
    with pytest.raises(ValueError):
        registry.normalise_priors({"gen99": 1.0})


# ---------------------------------------------------------------- robots · HTTP
CLIEN_ROBOTS = """User-agent: *
Allow:/service/board/
Disallow:/service/group/
Disallow: /*?*

User-agent: GPTBot
Disallow: /
"""
DC_ROBOTS = """User-agent: GPTBot
Disallow: /
User-agent: *
Allow: /
Disallow: /board/lists/?id=cat
Disallow: /board/view/?id=cat
"""


def test_robots_cache_uses_our_ua():
    rc = RobotsCache(UA)
    rc.parse_text("www.clien.net", CLIEN_ROBOTS)
    assert rc.allowed("https://www.clien.net/service/board/park/10000002")
    assert not rc.allowed("https://www.clien.net/service/board/park?od=T31")
    assert not rc.allowed("https://www.clien.net/service/group/x")
    rc.parse_text("gall.dcinside.com", DC_ROBOTS)
    assert rc.allowed("https://gall.dcinside.com/board/lists/?id=programming&page=1")
    assert not rc.allowed("https://gall.dcinside.com/board/view/?id=cat&no=1")
    # GPTBot이면 전부 금지지만 우리는 아니다
    gpt = RobotsCache("GPTBot")
    gpt.parse_text("gall.dcinside.com", DC_ROBOTS)
    assert not gpt.allowed("https://gall.dcinside.com/board/lists/?id=programming")


def _mock_http(handler) -> Http:
    rc = RobotsCache(UA)
    rc.parse_text("t.local", "User-agent: *\nAllow: /\nDisallow: /secret\n")
    h = Http(UA, delay_s=0.0, robots=rc)
    h.client = httpx.Client(transport=httpx.MockTransport(handler), headers={"User-Agent": UA})
    return h


def test_http_robots_skip_and_forbidden_twice():
    calls = {"n": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        assert req.headers["User-Agent"] == UA
        return httpx.Response(403)

    h = _mock_http(handler)
    assert h.get("https://t.local/secret") is None and calls["n"] == 0  # robots
    assert h.get("https://t.local/a") is None
    with pytest.raises(SourceBlocked):
        h.get("https://t.local/b")


def test_http_retries_on_429_then_ok():
    seq = iter([429, 500, 200])

    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(next(seq), text="ok")

    h = _mock_http(handler)
    h.limiter = RateLimiter(0.0)
    import time

    t0 = time.monotonic()
    r = h.get("https://t.local/x")
    assert r is not None and r.status_code == 200 and r.text == "ok"
    assert time.monotonic() - t0 >= 1.0  # 백오프가 있었다 (1s + 2s 중 적어도 첫 번째)


def test_rate_limiter_spacing():
    import time

    rl = RateLimiter(0.2)
    rl.wait("h")
    t0 = time.monotonic()
    rl.wait("h")
    assert time.monotonic() - t0 >= 0.15
    t1 = time.monotonic()
    rl.wait("other-host")
    assert time.monotonic() - t1 < 0.1


# ---------------------------------------------------------------- 나무위키
def test_namuwiki_filter_and_gloss():
    yes = {
        "국뽕": "[include(틀:속어 유행어 관련 정보)]\n국뽕이란, 자국을 맹목적으로 찬양하는 행태를 비꼬는 [[인터넷]] 신조어로, 국가와 히로뽕의 합성어이다.",
        "썩소": "썩은 미소의 줄임말. 말 그대로 사악함이 물씬 풍겨나는 썩은 미소다.[* 각주]",
        "폼 미쳤다": "[[실력]]이나 [[상태]]가 최고조라는 뜻의 [[신조어]]. 2022년부터 유행했다.",
        "세체": "국내 리그 오브 레전드 계에서 널리 퍼져있는 속어. '세계 체고의 OO'를 줄인 말이다.",
    }
    no = {
        "SMTP": "간이 우편 전송 프로토콜(Simple Mail Transfer Protocol)의 약자. 이메일 전송에 사용되는 네트워크 프로토콜이다.",
        "공리": "주어진 이론 체계 안에서는 증명없이 참인 것으로 받아들이는 명제를 일컫는 말. 주로 수학이나 철학에서 자주 쓰인다.",
        "meme": "BEMANI 시리즈의 수록곡. 작곡가는 Zektbach. 곡 코멘트에 밈이라는 단어가 언급되어 있다.",
        "Void": "다른 뜻의 보이드를 찾으신다면 보이드 항목으로.",
        "리얼리T": "2011년 11월 27일 ~ 2012년 2월 5일. 개그콘서트의 전 코너로 출연했다.",
        "홍길동": "|| 출생 || 1990년 ||\n|| 직업 || 배우 ||\n조선의 인물. 신조어다.",
        "매우 긴 제목이라서 열다섯 자를 넘기는 문서": "신조어이다.",
        "틀:신조어": "신조어이다.",
        "5ch/용어": "5ch에서 사용되는 은어 모음.",
        "리다": "#redirect 다른문서",
    }
    for t, b in yes.items():
        assert namuwiki.classify_article(t, b) == "strong", t
    for t, b in no.items():
        assert not namuwiki.is_slang_article(t, b), t
    # 정의문은 아니지만 첫 두 문장에 신조어 계열 낱말이 언급되면 weak
    assert (
        namuwiki.classify_article("낄끼빠빠", "낄 때 끼고 빠질 때 빠지라는 말. 2010년대 유행어 중 하나로 꼽힌다.")
        == "weak"
    )
    assert namuwiki.classify_article("김철수", "김철수는 한국의 배우이다. 유행어를 많이 만들었다.") == ""
    # 로마자 약어는 '줄임말·축약어'만으로는 뽑지 않는다; 한글 준말은 뽑는다
    assert namuwiki.classify_article("UDP", "User Datagram Protocol의 축약어로 데이터 통신 규약의 일종이다.") == ""
    assert (
        namuwiki.classify_article("제곧내", "'제목이 곧 내용'의 준말. 영미권에서 같은 의미로 쓰이는 어구가 있다.")
        == "strong"
    )
    g = namuwiki.make_gloss(yes["썩소"])
    assert g.startswith("썩은 미소의 줄임말.") and "[*" not in g and len(g) <= 600
    assert namuwiki.surface_from_title("나중에(은어)") == "나중에"
    assert (
        namuwiki.strip_namumark(
            "[[파일:x.png]] '''굵게''' [[링크|표시]] [[그냥링크]] {{{#!wiki style\n내용}}} [* 각주]"
        )
        == "굵게 표시 그냥링크 내용"
    )


def test_namuwiki_fill_glosses_by_title():
    docs = [
        ("중꺾마", "#redirect 중요한 것은 꺾이지 않는 마음"),
        ("중요한 것은 꺾이지 않는 마음", "2022년 롤드컵에서 유행한 문구. 패배해도 포기하지 않는다는 뜻으로 쓰인다."),
        ("TMI", "Too Much Information의 약자. 굳이 알고 싶지 않은 정보를 말할 때 쓴다."),
        ("백로그(소프트웨어)", "제품 백로그는 할 일 목록이다. 스크럼에서 쓴다."),
        ("무관한 문서", "신조어이다. 하지만 대상이 아니다."),
        ("얼죽아", ""),
    ]
    targets = {namuwiki.norm_key(x): {x} for x in ["중꺾마", "tmi", "백로그", "얼죽아", "없는표현"]}
    out = list(namuwiki.iter_fill_glosses(lambda: iter(docs), targets))
    got = {c.surface: c for c in out}
    assert set(got) == {"중꺾마", "tmi", "백로그"}
    assert got["중꺾마"].title == "중요한 것은 꺾이지 않는 마음" and got["중꺾마"].gloss.startswith("2022년 롤드컵")
    assert got["tmi"].note == "title" and got["tmi"].source == "namuwiki"
    assert got["백로그"].title == "백로그(소프트웨어)"
    assert namuwiki.parse_redirect("#넘겨주기 대상 문서#앵커") == "대상 문서"
    assert namuwiki.norm_key(" 폼 미쳤다 ") == namuwiki.norm_key("폼미쳤다") and namuwiki.norm_key("ASAP") == "asap"


# ---------------------------------------------------------------- 위키낱말사전
KO_WIKI = """== 한국어 ==
{{ko-IPA}}
=== 명사 ===
# (속어, 경멸적인 의미) 속기 쉬운 [[사람]].
# {{라벨|ko|비속어}} [[엄마]]의 비하적 표현
# 일반적인 뜻.
#: 예문은 뺀다 (속어)
# {{lb|ko|비유}} 비유적인 뜻.
== 영어 ==
# (속어) 영어 절은 안 본다.
"""
EN_WIKI = """==English==
===Noun===
# {{lb|en|Internet slang}} A [[person]] who is {{l|en|extremely}} online.
# {{lb|en|informal}} An informal-only sense is not enough.
# {{lb|en|US|slang|derogatory}} Someone {{gloss|a fool}}.
# A plain sense.
==Finnish==
# {{lb|fi|slang}} not english
"""


def test_wiktionary_ko_defs():
    out = wiktionary.ko_slang_defs(KO_WIKI)
    assert out == ["속기 쉬운 사람.", "엄마의 비하적 표현"]
    assert wiktionary.ko_slang_defs("== 영어 ==\n# (속어) x") == []


def test_wiktionary_en_defs():
    out = wiktionary.en_slang_defs(EN_WIKI)
    assert out == ["A person who is extremely online.", "Someone (a fool)."]


def test_wiktionary_iter_pages_streaming():
    xml = (
        '<mediawiki xmlns="http://www.mediawiki.org/xml/export-0.11/"><page><title>a</title><ns>0</ns>'
        "<revision><text>== 한국어 ==\n# (속어) 뜻풀이</text></revision></page>"
        "<page><title>틀:x</title><ns>10</ns><revision><text>t</text></revision></page></mediawiki>"
    )
    pages = list(wiktionary.iter_pages(io.BytesIO(xml.encode())))
    assert [(t, ns) for t, ns, _ in pages] == [("a", "0"), ("틀:x", "10")]
    assert wiktionary.extract("ko", "a", pages[0][2]) == ["뜻풀이"]


# ---------------------------------------------------------------- 게시판 파서
CLIEN_POST = """<html><head><script type="application/ld+json">{"@context":"https://schema.org","@graph":[{"@type":"DiscussionForumPosting",
"headline":"가상 게시글 제목","text":"요약 텍스트","datePublished":"2026-10-17T10:39:27+09:00","author":{"@type":"Person","name":"가명가"},
"articleSection":"가상게시판"}]}</script></head><body>
<article class="post"><h1>가상 게시글 제목</h1><p class="meta"><span class="author">가명가</span> · <time datetime="2026-10-17T10:39:27+09:00">x</time></p>
<div class="content"><p><img src="https://img.example/a.jpg"></p><p>지어낸 본문 문장이에요 ㄹㅇ....</p></div></article>
<section class="comments"><ol>
<li id="comment_900001"><article><header><span class="author">nickB</span> · <time datetime="2026-10-17T10:40:45+09:00">x</time></header>
<div class="comment">지어낸 댓글 하나예요</div></article></li>
<li id="comment_900002" class="reply"><article><header><span class="author">가명가</span></header>
<div class="comment"><strong data-nick-id='nickc' data-role='highlite'>@nickB</strong>님 지어낸 답글이에요...</div></article></li>
</ol></section></body></html>"""


def test_clien_parse_post_no_nicknames():
    site = boards.ClienSite("park", {})
    p = site.parse_post(CLIEN_POST, 10000001)
    assert p is not None
    assert p.external_id == "park/10000001" and p.title == "가상 게시글 제목"
    assert p.text == "지어낸 본문 문장이에요 ㄹㅇ...."
    assert p.posted_at == datetime.fromisoformat("2026-10-17T10:39:27+09:00")
    assert [c[0] for c in p.comments] == ["900001", "900002"]
    assert p.comments[1][1] == "지어낸 답글이에요..."
    blob = p.text + " ".join(c[1] for c in p.comments) + p.title
    for nick in ("가명가", "nickB", "nickc"):
        assert nick not in blob
    docs = list(boards._post_docs(p, "park"))
    assert [d.kind for d in docs] == ["post", "comment", "comment"]
    assert docs[1].external_id == "park/10000001#900001" and docs[0].title == "가상 게시글 제목"
    assert site.parse_post("<html><body><p>deleted</p></body></html>", 1) is None
    assert site.list_ids('<a href="/service/board/park/100?x=1">a</a><a href="/service/board/park/99">b</a>') == [
        100,
        99,
    ]


DC_LIST = """<table><tbody>
<tr class="ub-content" data-no="1"><td class="gall_num">공지</td><td class="gall_tit"><a href="/board/view/?id=hit&no=1&page=1">공지</a></td></tr>
<tr class="ub-content" data-no="12345"><td class="gall_num">12345</td><td class="gall_tit"><a href="/board/view/?id=hit&no=12345&page=1">제목</a>
<a href="https://gall.dcinside.com/board/view/?id=hit&no=12345&t=cv&page=1">[3]</a></td><td class="gall_date" title="2023-09-18 11:40:52">23.09.18</td></tr>
</tbody></table>"""
DC_VIEW = """<html><body><div class="gallview_head"><h3><span class="title_subject">가상 갤러리 안내</span></h3>
<div class="gall_writer ub-writer" data-nick="운영자" data-ip="1.2"><span class="nickname">운영자</span>
<span class="gall_date" title="2023-09-18 11:40:52">2023.09.18 11:40:52</span></div></div>
<input type="hidden" id="e_s_n_o" name="e_s_n_o" value="0123456789abcdef00">
<div class="write_div"><p>안녕하세요? 가상 공지입니다.</p><p>가상 공지의 본문 문장입니다.</p></div></body></html>"""
DC_COMMENTS = {
    "total_cnt": 3,
    "comments": [
        {
            "no": "1",
            "name": "가명다",
            "ip": "192.0",
            "reg_date": "2024.06.04 11:24:07",
            "memo": "2024년 지어낸 댓글이에요 ㅠㅠ",
            "del_yn": "N",
            "is_delete": "0",
            "depth": 1,
        },
        {"no": "2", "name": "x", "memo": "<img src='dccon.png'>", "del_yn": "N", "is_delete": "0"},
        {"no": "3", "name": "y", "memo": "삭제됨", "del_yn": "Y", "is_delete": "0"},
    ],
}


def test_dc_parsers():
    site = boards.DcSite("hit", {})
    refs = site.parse_list(DC_LIST)
    assert [r.external_id for r in refs] == ["hit/12345"]
    assert refs[0].url == "https://gall.dcinside.com/board/view/?id=hit&no=12345"
    p = site.parse_post(DC_VIEW, "12345")
    assert p is not None and p.title == "가상 갤러리 안내" and "가상 공지의 본문 문장입니다." in p.text
    assert p.posted_at is not None and p.posted_at.year == 2023
    assert "운영자" not in p.text
    assert site.esno(DC_VIEW) == "0123456789abcdef00"
    form = site.comment_form("12345", "abc", 2)
    assert (
        form["id"] == "hit" and form["e_s_n_o"] == "abc" and form["comment_page"] == "2" and form["_GALLTYPE_"] == "G"
    )
    comments, total = site.parse_comments(DC_COMMENTS)
    assert total == 3 and len(comments) == 1
    assert comments[0][0] == "1" and comments[0][1].startswith("2024년 지어낸") and comments[0][2].year == 2024
    assert "가명다" not in comments[0][1] and "192.0" not in comments[0][1]


COOK_LIST = """<ul class="most"><li><a href="/entiz/read.php?num=1">인기글</a></li></ul>
<div id="list_table"><table><tr><td><a href="read.php?bn=15&amp;num=1000001">제목</a></td></tr>
<tr><td><a href="read.php?bn=15&amp;num=1000002">제목2</a></td></tr></table></div>"""
COOK_READ = """<html><body><h4 class="title bbstitle"><i></i><span>가상 제목.. 시험용이에요</span></h4>
<div id="readHead"><div class="readLeft"><strong><a>닉네임</a></strong> 조회수 : 1,000</div><div class="readRight">작성일 : 2026-10-16 14:25:08</div></div>
<div id="writerIP">IP : 203.0.xxx.113</div>
<div id="articleBody"><p>지어낸 첫 문장이에요...</p><p>지어낸 둘째 문장이에요 ㅎㅎ</p></div>
<ul class="reples"><li data-rn="2000001" class="rp"><h5><span>1.</span> <strong>ㅇㅇ</strong></h5><p>지어낸 댓글이에요</p></li>
<li data-rn="2000002" class="rp delReple"><h5><strong>저도</strong></h5><p>삭제된 댓글입니다</p></li></ul></body></html>"""


def test_82cook_parsers():
    site = boards.Cook82Site("15", {})
    refs = site.parse_list(COOK_LIST)
    assert [r.external_id for r in refs] == ["15/1000001", "15/1000002"]  # 옆 '인기글' 목록은 제외
    p = site.parse_post(COOK_READ, "1000001")
    assert p is not None and p.title == "가상 제목.. 시험용이에요"
    assert p.text == "지어낸 첫 문장이에요...\n지어낸 둘째 문장이에요 ㅎㅎ"
    assert p.posted_at is not None and p.posted_at.day == 16
    assert p.comments == [("2000001", "지어낸 댓글이에요", None)]
    assert "203.0" not in p.text and "ㅇㅇ" not in p.comments[0][1]


RULI_LIST = """<div class="list best_date active"><a href="https://bbs.ruliweb.com/community/board/300143/read/1">베스트</a></div>
<table class="board_list_table"><tr class="table_body"><td><a class="subject_link deco" href="https://bbs.ruliweb.com/community/board/300143/read/3000001">A</a></td></tr>
<tr class="table_body"><td><a class="subject_link deco" href="https://bbs.ruliweb.com/community/board/300143/read/3000001">A(중복)</a></td></tr>
<tr class="table_body"><td><a class="subject_link" href="https://bbs.ruliweb.com/community/board/300143/read/3000002?page=2">B</a></td></tr></table>"""
RULI_READ = """<html><body><div class="subject_text"><span class="subject_inner_text">지어낸 게시글 제목</span></div>
<div class="user_info"><a class="nick">가명라</a><span class="regdate">2026.10.17 (10:37:52)</span></div>
<div class="view_content autolink" itemprop="articleBody"><article><div><p>본문입니다 ㅋㅋ</p></div></article></div>
<div class="comment_view best"><div class="comment_element parent best" id="ct_1"><span class="nick">가명라</span><span class="text">지어낸 댓글 ㅋㅋㅋㅋ</span></div></div>
<div class="comment_view normal"><div class="comment_element normal parent" id="ct_1"><span class="nick">가명라</span><span class="ip">198.51.***.***</span><span class="text">지어낸 댓글 ㅋㅋㅋㅋ</span></div>
<div class="comment_element normal child" id="ct_2"><span class="text">지어낸 답글</span></div></div></body></html>"""


def test_ruliweb_parsers():
    site = boards.RuliwebSite("300143", {})
    refs = site.parse_list(RULI_LIST)
    assert [r.external_id for r in refs] == ["300143/3000001", "300143/3000002"]  # 베스트 블록 제외, 중복 제거
    assert refs[1].url == "https://bbs.ruliweb.com/community/board/300143/read/3000002"  # 쿼리 제거
    p = site.parse_post(RULI_READ, "3000001")
    assert p is not None and p.title == "지어낸 게시글 제목" and p.text == "본문입니다 ㅋㅋ"
    assert p.posted_at is not None and p.posted_at.hour == 10
    assert [(c[0], c[1]) for c in p.comments] == [
        ("1", "지어낸 댓글 ㅋㅋㅋㅋ"),
        ("2", "지어낸 답글"),
    ]  # best 중복 아님
    for c in p.comments:
        assert "가명라" not in c[1] and "198.51" not in c[1]


def test_ppomppu_parser_fallbacks():
    site = boards.PpomppuSite("freeboard", {})
    html = '<a href="view.php?id=freeboard&no=5">x</a><a href="view.php?id=freeboard&no=5">x</a>'
    assert [r.external_id for r in site.parse_list(html)] == ["freeboard/5"]
    assert site.parse_post("<html><body><p>no body</p></body></html>", "5") is None
    p = site.parse_post(
        '<html><body><div class="board-contents">본문</div><div class="comment-content">댓글</div></body></html>', "5"
    )
    assert p is not None and p.text == "본문" and p.comments[0][1] == "댓글"


# ---------------------------------------------------------------- reddit · 우리말샘 · urban · 로컬 파일
def test_reddit_parsers():
    listing = {
        "data": {
            "after": "t3_next",
            "children": [
                {
                    "data": {
                        "id": "a1",
                        "title": "rizz check",
                        "selftext": "no cap",
                        "created_utc": 1700000000,
                        "author": "someone",
                    }
                },
                {"data": {"id": "a2", "title": "sticky", "stickied": True}},
                {"data": {"id": "a3", "title": "removed", "selftext": "[removed]", "created_utc": 1700000001}},
            ],
        }
    }
    docs, ids, after = reddit.parse_listing(listing, "GenZ")
    assert after == "t3_next" and ids == ["a1", "a3"]
    assert docs[0].text == "rizz check\nno cap" and docs[0].external_id == "GenZ/a1" and docs[0].posted_at.tzinfo is UTC
    assert docs[1].text == "removed"
    assert "someone" not in json.dumps([d.__dict__ for d in docs], default=str)
    thread = [
        {"kind": "Listing", "data": {"children": []}},
        {
            "kind": "Listing",
            "data": {
                "children": [
                    {
                        "kind": "t1",
                        "data": {
                            "id": "c1",
                            "body": "fr fr",
                            "author": "u1",
                            "created_utc": 1700000002,
                            "replies": {
                                "data": {
                                    "children": [
                                        {"kind": "t1", "data": {"id": "c2", "body": "[deleted]"}},
                                        {"kind": "t1", "data": {"id": "c3", "body": "bet"}},
                                    ]
                                }
                            },
                        },
                    },
                    {"kind": "more", "data": {}},
                ]
            },
        },
    ]
    cs = reddit.parse_comments(thread, "GenZ", "a1")
    assert [(c.external_id, c.text) for c in cs] == [("GenZ/a1#c1", "fr fr"), ("GenZ/a1#c3", "bet")]


def test_urimalsaem_parse_search():
    data = {
        "channel": {
            "total": 2,
            "item": [
                {
                    "word": "먹방^01",
                    "sense": [{"definition": "먹는 방송.", "link": "https://opendict.korean.go.kr/x", "type": "신어"}],
                },
                {"word": "먹방이", "sense": {"definition": "다른 말."}},
            ],
        }
    }
    hits = urimalsaem.parse_search(data, "먹방")
    assert hits == [("먹방^01", "먹는 방송.", "https://opendict.korean.go.kr/x")]
    assert urimalsaem.parse_search({"channel": {}}, "x") == []
    assert urimalsaem.norm_word("나중-에") == "나중에"


def test_urban_to_candidate():
    c = urban_dictionary.to_candidate("rizz", "charisma; the ability to attract", "he has rizz")
    assert c is not None and c.lang == "en" and c.source == "urban_dictionary" and "e.g. he has rizz" in c.gloss
    assert urban_dictionary.to_candidate("x", "short", None) is None
    assert urban_dictionary.to_candidate("a" * 41, "long enough definition", None) is None


def test_local_files_collector(tmp_path: Path):
    d = tmp_path / "local_files"
    d.mkdir()
    (d / "aihub.jsonl").write_text(
        '{"text": "첫 글이에요", "external_id": "x1", "posted_at": "2024-01-02T03:04:05+09:00", "title": "제목"}\n'
        "not json\n"
        '{"text": "  "}\n'
        '{"text": "둘째 글", "kind": "comment"}\n',
        encoding="utf-8",
    )
    (d / "plain.txt").write_text("한 줄 한 글\n\n또 한 글\n", encoding="utf-8")
    src = registry.Source(
        code="local_files",
        name="t",
        kind="file",
        adapter="local_files",
        config={"root": str(tmp_path), "dir": "local_files"},
    )
    cursor: dict = {}
    docs = list(local_files.LocalFilesCollector(src, cursor).iterate())
    assert [(x.text, x.kind, x.board) for x in docs] == [
        ("첫 글이에요", "row", "aihub"),
        ("둘째 글", "comment", "aihub"),
        ("한 줄 한 글", "row", "plain"),
        ("또 한 글", "row", "plain"),
    ]
    assert docs[0].posted_at is not None and docs[0].title == "제목"
    assert cursor["files"] == {"aihub.jsonl": 4, "plain.txt": 3} and cursor["done"] is True
    # 이어받기: 커서 그대로 다시 돌리면 아무것도 안 나온다
    assert list(local_files.LocalFilesCollector(src, cursor).iterate()) == []
    assert local_files.parse_jsonl_line("{bad", "b") is None


# ---------------------------------------------------------------- Sink (테스트 DB)
@pytest.fixture
def engine():
    eng = get_sync_engine()
    upsert_sources(eng)
    yield eng
    eng.dispose()


def _source_id(engine, code: str) -> int:
    from sqlalchemy import select

    from app.models import CorpusSource

    with engine.connect() as c:
        return int(c.execute(select(CorpusSource.id).where(CorpusSource.code == code)).scalar())


def test_upsert_sources_keeps_human_enabled(engine):
    from sqlalchemy import select, update

    from app.models import CorpusSource

    with engine.begin() as c:
        c.execute(update(CorpusSource).where(CorpusSource.code == "dcinside_hit").values(enabled=True))
    upsert_sources(engine)
    with engine.connect() as c:
        row = c.execute(select(CorpusSource).where(CorpusSource.code == "dcinside_hit")).first()
    assert row.enabled is True  # 사람이 켠 것을 레지스트리 기본값(False)이 덮지 않는다
    assert abs(sum(v for k, v in row.group_priors.items() if k.startswith("gen")) - 1.0) < 0.01
    with engine.begin() as c:
        c.execute(update(CorpusSource).where(CorpusSource.code == "dcinside_hit").values(enabled=False))


def test_sink_dedupe_sentences_candidates_state(engine):
    from sqlalchemy import select

    from app.models import CorpusDoc, CorpusSent, TermCandidate

    sid = _source_id(engine, "local_files")
    sink = Sink(engine, sid, "local_files", cursor={"k": 1}, batch_size=100)
    sink.add(
        Doc(
            text="<p>폼 미쳤다 진짜. 오늘 경기 보셨나요?</p> ㅋㅋㅋㅋㅋㅋ http://x.com",
            kind="post",
            external_id="t/1",
            title="제목",
        )
    )
    sink.add(
        Doc(text="폼  미쳤다 진짜. 오늘 경기 보셨나요?  ㅋㅋㅋㅋㅋㅋ", kind="post", external_id="t/2")
    )  # 같은 글(공백만 다름)
    sink.add(Doc(text="x", kind="comment"))  # 너무 짧아 건너뜀
    sink.add(Candidate(surface="폼 미쳤다", gloss="실력이 최고조", source="namuwiki", title="폼 미쳤다", url="u1"))
    sink.add(Candidate(surface="폼 미쳤다", gloss="다시 넣어도 하나", source="namuwiki", title="폼 미쳤다", url="u1"))
    sink.add(Candidate(surface="폼 미쳤다", gloss="다른 사전 뜻", source="wiktionary_ko", title="폼 미쳤다", url="u2"))
    sink.flush()
    assert sink.stats["docs_seen"] == 3 and sink.stats["docs_inserted"] == 1 and sink.stats["docs_dup"] == 1
    assert sink.stats["docs_skipped"] == 1
    with engine.connect() as c:
        docs = c.execute(select(CorpusDoc).where(CorpusDoc.source_id == sid)).all()
        assert len(docs) == 1 and docs[0].meta == {"title": "제목"} and "http" not in docs[0].text
        sents = c.execute(select(CorpusSent).where(CorpusSent.doc_id == docs[0].id).order_by(CorpusSent.idx)).all()
        assert [s.text for s in sents] == ["폼 미쳤다 진짜.", "오늘 경기 보셨나요?"]  # ㅋㅋㅋㅋㅋㅋ(품질 0)·URL 제거
        assert all(s.term_ids == [] and s.embedding is None and s.quality >= 0.3 for s in sents)
        cand = c.execute(select(TermCandidate).where(TermCandidate.surface == "폼 미쳤다")).one()
        assert cand.status == "new" and [g["source"] for g in cand.glosses] == ["namuwiki", "wiktionary_ko"]
    # 두 번째 실행에서도 같은 출처 gloss는 또 붙지 않는다
    sink2 = Sink(engine, sid, "local_files", cursor={}, batch_size=100)
    sink2.add(Candidate(surface="폼 미쳤다", gloss="세 번째", source="namuwiki", title="폼 미쳤다", url="u1"))
    sink2.add(Doc(text="폼 미쳤다 진짜. 오늘 경기 보셨나요?\nㅋㅋㅋㅋㅋㅋ", kind="post"))  # 정리 뒤 같은 글
    sink2.flush()
    assert sink2.stats["docs_dup"] == 1 and sink2.stats["cands_upserted"] == 0
    with engine.connect() as c:
        cand = c.execute(select(TermCandidate).where(TermCandidate.surface == "폼 미쳤다")).one()
        assert len(cand.glosses) == 2
    cursor, stats = load_state(engine, "local_files")
    assert stats["docs_inserted"] == 0 and "updated_at" in stats
    # 정리
    from sqlalchemy import delete

    from app.models import CollectState

    with engine.begin() as c:
        c.execute(delete(CorpusDoc).where(CorpusDoc.source_id == sid))
        c.execute(delete(TermCandidate).where(TermCandidate.surface == "폼 미쳤다"))
        c.execute(delete(CollectState).where(CollectState.source_code == "local_files"))


def test_sink_size_cap(engine):
    sid = _source_id(engine, "local_files")
    assert corpus_bytes(engine) > 0
    sink = Sink(engine, sid, "local_files", max_bytes=1, batch_size=10)
    sink.add(Doc(text="상한을 넘기면 적재하지 않고 멈춘다", kind="post"))
    with pytest.raises(SizeCapReached):
        sink.flush()
    assert sink.stats["docs_inserted"] == 0


@pytest.mark.skipif(not os.environ.get("COLLECT_LIVE"), reason="네트워크 필요 (COLLECT_LIVE=1)")
def test_live_clien_post_fetch():
    from app.settings import get_settings

    http = Http(get_settings().COLLECT_USER_AGENT, delay_s=2.0)
    r = http.get("https://www.clien.net/service/board/park")
    assert r is not None and r.status_code == 200
    ids = boards.ClienSite("park", {}).list_ids(r.text)
    assert ids
