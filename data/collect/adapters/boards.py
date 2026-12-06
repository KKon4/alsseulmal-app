"""커뮤니티 게시판 크롤러 — 사이트별 모듈(clien·dcinside·82cook·ruliweb·ppomppu)이 '글 참조 나열'과 '글 파싱'을 맡고,
BoardCollector가 robots·속도 제한·커서·Doc 변환을 공통으로 한다.

저장하는 것: 본문·댓글 텍스트, 글 id(external_id = board/글id, 댓글은 board/글id#댓글id), 게시판, 시각, 제목(meta).
저장하지 않는 것: 닉네임·사용자 id·IP·이미지·링크 URL
(clean_text가 URL·@멘션을 지우고, 파서는 작성자 노드를 읽지 않는다).
선택기는 2026-10-17 실제 페이지로 검증(뽐뿌 제외 — 이 서버에서 403).
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from urllib.parse import parse_qs, urlsplit

from selectolax.lexbor import LexborHTMLParser

from app.settings import get_settings
from collect.base import Candidate, Collector, Doc, Http, parse_dt
from collect.registry import Source


@dataclass
class Post:
    external_id: str
    title: str
    text: str
    posted_at: datetime | None
    comments: list[tuple[str, str, datetime | None]] = field(default_factory=list)  # (comment_id, text, posted_at)


@dataclass
class PostRef:
    url: str
    external_id: str
    referer: str | None = None


_MENTION_HTML = re.compile(r"<strong[^>]*data-role=.highlite.[^>]*>.*?</strong>\s*(?:님)?", re.S)


def _text(node) -> str:
    return node.text(separator="\n", strip=True) if node is not None else ""


# ---------------------------------------------------------------- clien
class ClienSite:
    """글 id가 전역 순번. robots가 쿼리스트링을 금지하므로 목록은 /service/board/<board> 첫 페이지만 보고 id를 내려간다.
    비브라우저 UA에는 JSON-LD + 단순 HTML(article.post .content, section.comments li .comment)을 준다."""

    host = "https://www.clien.net"

    def __init__(self, board: str, cfg: dict[str, Any]):
        self.board = board
        self.cfg = cfg

    def list_url(self) -> str:
        return f"{self.host}/service/board/{self.board}"

    def post_url(self, pid: int) -> str:
        return f"{self.host}/service/board/{self.board}/{pid}"

    def list_ids(self, html: str) -> list[int]:
        h = LexborHTMLParser(html)
        ids = set()
        for a in h.css(f'a[href*="/service/board/{self.board}/"]'):
            m = re.search(rf"/service/board/{re.escape(self.board)}/(\d+)", a.attributes.get("href") or "")
            if m:
                ids.add(int(m.group(1)))
        return sorted(ids, reverse=True)

    def parse_post(self, html: str, pid: int) -> Post | None:
        h = LexborHTMLParser(html)
        ld: dict[str, Any] = {}
        for s in h.css('script[type="application/ld+json"]'):
            try:
                data = json.loads(s.text())
            except ValueError:
                continue
            graph = data.get("@graph", [data]) if isinstance(data, dict) else data
            for g in graph:
                if isinstance(g, dict) and g.get("@type") == "DiscussionForumPosting":
                    ld = g
        art = h.css_first("article.post")
        if art is None and not ld:
            return None
        if ld.get("articleSection") and self.cfg.get("board_name") and ld["articleSection"] != self.cfg["board_name"]:
            return None
        body = _text(art.css_first(".content")) if art is not None else ""
        if not body:
            body = ld.get("text") or ""
        title = ld.get("headline") or _text(h.css_first("article.post h1")) or ""
        posted = None
        if art is not None:
            t = art.css_first("time[datetime]")
            if t is not None:
                posted = parse_dt(t.attributes.get("datetime"))
        if posted is None:
            posted = parse_dt(ld.get("datePublished"))
        post = Post(external_id=f"{self.board}/{pid}", title=title, text=body, posted_at=posted)
        for li in h.css("section.comments li"):
            c = li.css_first(".comment")
            if c is None:
                continue
            cid = (li.attributes.get("id") or "").replace("comment_", "") or str(len(post.comments) + 1)
            t = li.css_first("time[datetime]")
            # 답글의 '@닉네임님' 호출부(강조 노드 + 뒤따르는 '님')는 닉네임이라 통째로 뗀다
            ctext = _MENTION_HTML.sub(" ", c.html or "")
            at = parse_dt(t.attributes.get("datetime")) if t is not None else None
            post.comments.append((cid, _text(LexborHTMLParser(ctext).body), at))
        return post


# ---------------------------------------------------------------- dcinside
class DcSite:
    """목록 ?id=<gall>&page=N → view → 댓글 POST /board/comment/ (세션 쿠키 + e_s_n_o 필요)."""

    host = "https://gall.dcinside.com"

    def __init__(self, board: str, cfg: dict[str, Any]):
        self.board = board
        self.cfg = cfg

    def list_url(self, page: int) -> str:
        return f"{self.host}/board/lists/?id={self.board}&page={page}"

    def parse_list(self, html: str) -> list[PostRef]:
        h = LexborHTMLParser(html)
        refs = []
        for tr in h.css("tr.ub-content"):
            num = _text(tr.css_first(".gall_num"))
            if not num.isdigit():
                continue  # 공지·설문·AD
            a = tr.css_first('.gall_tit a[href*="/board/view/"]')
            if a is None:
                continue
            href = a.attributes.get("href") or ""
            q = parse_qs(urlsplit(href).query)
            no = (q.get("no") or [num])[0]
            refs.append(
                PostRef(url=f"{self.host}/board/view/?id={self.board}&no={no}", external_id=f"{self.board}/{no}")
            )
        return refs

    def parse_post(self, html: str, no: str) -> Post | None:
        h = LexborHTMLParser(html)
        body = h.css_first(".write_div")
        if body is None:
            return None
        title = _text(h.css_first(".title_subject"))
        d = h.css_first(".gallview_head .gall_date") or h.css_first(".gall_date")
        posted = parse_dt((d.attributes.get("title") if d is not None else None) or _text(d))
        return Post(external_id=f"{self.board}/{no}", title=title, text=_text(body), posted_at=posted)

    def esno(self, html: str) -> str:
        m = re.search(r'id="e_s_n_o"[^>]*value="([^"]*)"', html)
        return m.group(1) if m else ""

    def comment_form(self, no: str, esno: str, page: int) -> dict[str, str]:
        return {
            "id": self.board,
            "no": no,
            "cmt_id": self.board,
            "cmt_no": no,
            "focus_cno": "",
            "focus_pno": "",
            "e_s_n_o": esno,
            "comment_page": str(page),
            "sort": "D",
            "prevCnt": "",
            "board_type": "",
            "_GALLTYPE_": "G",
            "secret_article_key": "",
            "clean": "",
            "nptest": "",
        }

    @staticmethod
    def parse_comments(data: dict[str, Any]) -> tuple[list[tuple[str, str, datetime | None]], int]:
        """JSON → (댓글, 전체 수). 이름·IP 필드는 읽지 않는다. 삭제·디시콘(이미지)만인 댓글은 뺀다."""
        out = []
        for c in data.get("comments") or []:
            if not isinstance(c, dict) or c.get("del_yn") == "Y" or str(c.get("is_delete", "0")) != "0":
                continue
            memo = c.get("memo") or ""
            if not memo or re.fullmatch(r"\s*(<img[^>]*>|<[^>]+>|\s)*\s*", memo):
                continue
            out.append((str(c.get("no") or len(out) + 1), memo, parse_dt(c.get("reg_date"))))
        return out, int(data.get("total_cnt") or 0)


# ---------------------------------------------------------------- 82cook
class Cook82Site:
    host = "https://www.82cook.com"

    def __init__(self, board: str, cfg: dict[str, Any]):
        self.board = board
        self.cfg = cfg

    def list_url(self, page: int) -> str:
        return f"{self.host}/entiz/enti.php?bn={self.board}&page={page}"

    def parse_list(self, html: str) -> list[PostRef]:
        h = LexborHTMLParser(html)
        seen: set[str] = set()
        refs = []
        # 본 목록(#list_table)만 — 옆의 '많이 본 글'(ul.most)은 매 페이지 같은 글이라 뺀다
        root = h.css_first("#list_table") or h.css_first("#bbs") or h.body
        for a in root.css('a[href*="read.php?"]'):  # 본 목록은 read.php?bn=15&num=…, 옆 목록은 read.php?num=…
            m = re.search(r"num=(\d+)", a.attributes.get("href") or "")
            if not m or m.group(1) in seen:
                continue
            seen.add(m.group(1))
            refs.append(
                PostRef(url=f"{self.host}/entiz/read.php?num={m.group(1)}", external_id=f"{self.board}/{m.group(1)}")
            )
        return refs

    def parse_post(self, html: str, num: str) -> Post | None:
        h = LexborHTMLParser(html)
        body = h.css_first("#articleBody")
        if body is None:
            return None
        title = _text(h.css_first("h4.title span")) or _text(h.css_first("h4.title"))
        m = re.search(r"작성일\s*:\s*([\d\-]+\s+[\d:]+)", _text(h.css_first(".readRight")))
        post = Post(
            external_id=f"{self.board}/{num}",
            title=title,
            text=_text(body),
            posted_at=parse_dt(m.group(1) if m else None),
        )
        for li in h.css("ul.reples li.rp"):
            cls = li.attributes.get("class") or ""
            if "delReple" in cls:
                continue
            ps = li.css("p")
            txt = "\n".join(_text(p) for p in ps) if ps else ""
            if txt:
                post.comments.append((li.attributes.get("data-rn") or str(len(post.comments) + 1), txt, None))
        return post


# ---------------------------------------------------------------- ruliweb
class RuliwebSite:
    host = "https://bbs.ruliweb.com"

    def __init__(self, board: str, cfg: dict[str, Any]):
        self.board = board
        self.cfg = cfg

    def list_url(self, page: int) -> str:
        return f"{self.host}/community/board/{self.board}?page={page}"

    def parse_list(self, html: str) -> list[PostRef]:
        h = LexborHTMLParser(html)
        seen: set[str] = set()
        refs = []
        # 본 목록 표만 — 상단 '베스트' 블록은 매 페이지 같은 글(댓글 수십 개)이라 중복만 늘린다
        root = h.css_first("table.board_list_table") or h.body
        for a in root.css(f'a[href*="/board/{self.board}/read/"]'):
            m = re.search(rf"/board/{self.board}/read/(\d+)", a.attributes.get("href") or "")
            if not m or m.group(1) in seen:
                continue
            seen.add(m.group(1))
            refs.append(
                PostRef(
                    url=f"{self.host}/community/board/{self.board}/read/{m.group(1)}",
                    external_id=f"{self.board}/{m.group(1)}",
                )
            )
        return refs

    def parse_post(self, html: str, rid: str) -> Post | None:
        h = LexborHTMLParser(html)
        body = h.css_first(".view_content")
        if body is None:
            return None
        title = _text(h.css_first(".subject_inner_text")) or _text(h.css_first(".subject_text"))
        posted = parse_dt(_text(h.css_first(".regdate")))
        post = Post(external_id=f"{self.board}/{rid}", title=title, text=_text(body), posted_at=posted)
        for i, el in enumerate(h.css(".comment_view.normal .comment_element"), 1):
            t = el.css_first(".text")
            txt = _text(t)
            if txt:
                post.comments.append(((el.attributes.get("id") or f"c{i}").replace("ct_", ""), txt, None))
        return post


# ---------------------------------------------------------------- ppomppu (미검증)
class PpomppuSite:
    """2026-10-17 이 서버에서 403이라 선택기를 실제 페이지로 검증하지 못했다. 알려진 zboard 구조 기준의 최선."""

    host = "https://www.ppomppu.co.kr"

    def __init__(self, board: str, cfg: dict[str, Any]):
        self.board = board
        self.cfg = cfg

    def list_url(self, page: int) -> str:
        return f"{self.host}/zboard/zboard.php?id={self.board}&page={page}"

    def parse_list(self, html: str) -> list[PostRef]:
        h = LexborHTMLParser(html)
        seen: set[str] = set()
        refs = []
        for a in h.css(f'a[href*="view.php?id={self.board}&no="]'):
            m = re.search(r"no=(\d+)", a.attributes.get("href") or "")
            if not m or m.group(1) in seen:
                continue
            seen.add(m.group(1))
            refs.append(
                PostRef(
                    url=f"{self.host}/zboard/view.php?id={self.board}&no={m.group(1)}",
                    external_id=f"{self.board}/{m.group(1)}",
                )
            )
        return refs

    def parse_post(self, html: str, no: str) -> Post | None:
        h = LexborHTMLParser(html)
        body = None
        for sel in ("td.board-contents", ".board-contents", "#KH_Content", ".view_content"):
            body = h.css_first(sel)
            if body is not None:
                break
        if body is None:
            return None
        title = _text(h.css_first(".view_title2")) or _text(h.css_first("h1")) or _text(h.css_first("title"))
        post = Post(external_id=f"{self.board}/{no}", title=title, text=_text(body), posted_at=None)
        for i, c in enumerate(h.css(".comment_line .comment-content, .comment_wrapper .han, .comment-content"), 1):
            txt = _text(c)
            if txt:
                post.comments.append((str(i), txt, None))
        return post


SITES = {"clien": ClienSite, "dcinside": DcSite, "82cook": Cook82Site, "ruliweb": RuliwebSite, "ppomppu": PpomppuSite}


# ---------------------------------------------------------------- collector
def _post_docs(post: Post, board: str) -> Iterator[Doc]:
    if post.text.strip():
        yield Doc(
            text=post.text,
            kind="post",
            external_id=post.external_id,
            board=board,
            posted_at=post.posted_at,
            title=post.title[:200],
        )
    for cid, txt, at in post.comments:
        yield Doc(
            text=txt,
            kind="comment",
            external_id=f"{post.external_id}#{cid}"[:80],
            board=board,
            posted_at=at or post.posted_at,
        )


class BoardCollector(Collector):
    def __init__(self, source: Source, cursor: dict[str, Any], http: Http | None = None):
        super().__init__(source, cursor, http)
        st = get_settings()
        self.http = http or Http(ua=st.COLLECT_USER_AGENT, delay_s=st.COLLECT_DELAY_S)
        self.board = self.cfg["board"]
        self.site = SITES[self.cfg["site"]](self.board, self.cfg)
        self.max_pages = int(self.cfg.get("max_pages", 5000))

    def iterate(self) -> Iterator[Doc | Candidate]:
        if isinstance(self.site, ClienSite):
            yield from self._iterate_clien(self.site)
        elif isinstance(self.site, DcSite):
            yield from self._iterate_dc(self.site)
        else:
            yield from self._iterate_listed(self.site)

    def _get_html(self, url: str, referer: str | None = None) -> str | None:
        r = self.http.get(url, referer=referer)
        if r is None or r.status_code != 200:
            self.cursor["misses"] = int(self.cursor.get("misses", 0)) + 1
            return None
        return r.text

    # clien: id 내려가기
    def _iterate_clien(self, site: ClienSite) -> Iterator[Doc]:
        html = self._get_html(site.list_url())
        ids = site.list_ids(html) if html else []
        top = ids[0] if ids else None
        seen_top = int(self.cursor.get("max_id", 0))
        # 지난 실행 이후 올라온 새 글 먼저
        new_ids = [i for i in ids if i > seen_top]
        if top:
            self.cursor["max_id"] = max(top, seen_top)
        for pid in new_ids:
            yield from self._clien_post(site, pid)
        nxt = int(self.cursor.get("next_id") or ((min(ids) - 1) if ids else 0))
        min_id = int(self.cfg.get("min_id", 1))
        consecutive_miss = 0
        while nxt > min_id:
            got = yield from self._clien_post(site, nxt)
            consecutive_miss = 0 if got else consecutive_miss + 1
            nxt -= 1
            self.cursor["next_id"] = nxt
            if consecutive_miss >= int(self.cfg.get("max_consecutive_miss", 300)):
                break

    def _clien_post(self, site: ClienSite, pid: int):
        html = self._get_html(site.post_url(pid), referer=site.list_url())
        if not html:
            return False
        post = site.parse_post(html, pid)
        if post is None:
            return False
        yield from _post_docs(post, self.board)
        return True

    # dcinside: 목록 페이지 → view → 댓글 JSON
    def _iterate_dc(self, site: DcSite) -> Iterator[Doc]:
        page = int(self.cursor.get("page", 1))
        while page <= self.max_pages:
            list_url = site.list_url(page)
            html = self._get_html(list_url)
            if html is None:
                break
            refs = site.parse_list(html)
            if not refs:
                break
            for ref in refs:
                vhtml = self._get_html(ref.url, referer=list_url)
                if not vhtml:
                    continue
                no = ref.external_id.split("/", 1)[1]
                post = site.parse_post(vhtml, no)
                if post is None:
                    continue
                esno = site.esno(vhtml)
                if esno:
                    got = 0
                    for cp in range(1, int(self.cfg.get("comment_pages", 2)) + 1):
                        r = self.http.post(
                            f"{site.host}/board/comment/",
                            referer=ref.url,
                            data=site.comment_form(no, esno, cp),
                            headers={"X-Requested-With": "XMLHttpRequest", "Origin": site.host},
                        )
                        if r is None or r.status_code != 200:
                            break
                        try:
                            comments, total = site.parse_comments(r.json())
                        except ValueError:
                            break
                        post.comments.extend(comments)
                        got += len(comments)
                        if not comments or got >= total:
                            break
                yield from _post_docs(post, self.board)
            page += 1
            self.cursor["page"] = page

    # 82cook·ruliweb·ppomppu: 목록 페이지 → 글
    def _iterate_listed(self, site) -> Iterator[Doc]:
        page = int(self.cursor.get("page", 1))
        while page <= self.max_pages:
            list_url = site.list_url(page)
            html = self._get_html(list_url)
            if html is None:
                break
            refs = site.parse_list(html)
            if not refs:
                break
            for ref in refs:
                phtml = self._get_html(ref.url, referer=list_url)
                if not phtml:
                    continue
                post = site.parse_post(phtml, ref.external_id.split("/", 1)[1])
                if post is not None:
                    yield from _post_docs(post, self.board)
            page += 1
            self.cursor["page"] = page


def make(source: Source, cursor: dict[str, Any]) -> Collector:
    return BoardCollector(source, cursor)


__all__ = ["BoardCollector", "ClienSite", "Cook82Site", "DcSite", "PpomppuSite", "RuliwebSite", "SITES", "make"]
