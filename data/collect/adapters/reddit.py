"""Reddit — OAuth client_credentials(앱 자격증명)로 서브레딧 글·댓글.

비인증 접근은 차단되므로 REDDIT_CLIENT_ID/SECRET 없으면 꺼짐.

커서 {sub_idx, after}. 글 = 제목 + 본문(kind=post), 댓글(kind=comment, depth ≤ 2). 작성자(author)는 읽지 않는다.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

from app.settings import get_settings
from collect.base import Candidate, Collector, Doc, Http
from collect.registry import Source

log = logging.getLogger("collect.reddit")
TOKEN_URL = "https://www.reddit.com/api/v1/access_token"
API = "https://oauth.reddit.com"


def _ts(v: Any) -> datetime | None:
    try:
        return datetime.fromtimestamp(float(v), tz=UTC)
    except (TypeError, ValueError):
        return None


def parse_listing(data: dict[str, Any], sub: str) -> tuple[list[Doc], list[str], str | None]:
    """목록 JSON → (글 Doc, 글 id 목록, after 커서)."""
    docs, ids = [], []
    d = data.get("data") or {}
    for ch in d.get("children") or []:
        p = ch.get("data") or {}
        if p.get("stickied") or p.get("removed_by_category"):
            continue
        text = (p.get("title") or "").strip()
        body = (p.get("selftext") or "").strip()
        if body and body not in ("[removed]", "[deleted]"):
            text = f"{text}\n{body}"
        if not text:
            continue
        pid = p.get("id") or ""
        ids.append(pid)
        docs.append(
            Doc(
                text=text,
                kind="post",
                external_id=f"{sub}/{pid}",
                board=sub,
                posted_at=_ts(p.get("created_utc")),
                title=p.get("title"),
            )
        )
    return docs, ids, d.get("after")


def parse_comments(data: Any, sub: str, pid: str, max_depth: int = 2) -> list[Doc]:
    """/comments/<id> JSON(두 번째 listing) → 댓글 Doc. [deleted]/[removed]는 뺀다."""
    out: list[Doc] = []

    def walk(children: list[dict[str, Any]], depth: int) -> None:
        for ch in children:
            if ch.get("kind") != "t1":
                continue
            c = ch.get("data") or {}
            body = (c.get("body") or "").strip()
            if body and body not in ("[removed]", "[deleted]"):
                out.append(
                    Doc(
                        text=body,
                        kind="comment",
                        external_id=f"{sub}/{pid}#{c.get('id')}",
                        board=sub,
                        posted_at=_ts(c.get("created_utc")),
                    )
                )
            rep = c.get("replies")
            if depth < max_depth and isinstance(rep, dict):
                walk((rep.get("data") or {}).get("children") or [], depth + 1)

    listing = data[1] if isinstance(data, list) and len(data) > 1 else data
    if isinstance(listing, dict):
        walk((listing.get("data") or {}).get("children") or [], 0)
    return out


class RedditCollector(Collector):
    def __init__(self, source: Source, cursor: dict[str, Any], http: Http | None = None):
        super().__init__(source, cursor, http)
        st = get_settings()
        self.http = http or Http(ua=st.REDDIT_USER_AGENT, delay_s=max(1.0, st.COLLECT_DELAY_S))

    def _token(self) -> str:
        st = get_settings()
        r = self.http.client.post(
            TOKEN_URL,
            data={"grant_type": "client_credentials"},
            auth=(st.REDDIT_CLIENT_ID, st.REDDIT_CLIENT_SECRET),
            headers={"User-Agent": st.REDDIT_USER_AGENT},
        )
        r.raise_for_status()
        return r.json()["access_token"]

    def iterate(self) -> Iterator[Doc | Candidate]:
        token = self._token()
        headers = {"Authorization": f"bearer {token}"}
        subs: list[str] = self.cfg["subreddits"]
        listing = self.cfg.get("listing", "new")
        n_comments = int(self.cfg.get("comments_per_post", 60))
        i = int(self.cursor.get("sub_idx", 0))
        after = self.cursor.get("after")
        while i < len(subs):
            sub = subs[i]
            url = f"{API}/r/{sub}/{listing}?limit=100&raw_json=1" + (f"&after={after}" if after else "")
            r = self.http.get(url, headers=headers)
            if r is None or r.status_code != 200:
                log.warning(
                    json.dumps({"event": "reddit_list_fail", "sub": sub, "status": r.status_code if r else None})
                )
                break
            docs, ids, after = parse_listing(r.json(), sub)
            for d, pid in zip(docs, ids, strict=True):
                yield d
                if n_comments:
                    cr = self.http.get(f"{API}/comments/{pid}?limit={n_comments}&depth=2&raw_json=1", headers=headers)
                    if cr is not None and cr.status_code == 200:
                        yield from parse_comments(cr.json(), sub, pid)
            self.cursor["after"] = after
            if not after or not ids:
                i += 1
                after = None
                self.cursor.update({"sub_idx": i, "after": None})
        self.cursor["done"] = True


def make(source: Source, cursor: dict[str, Any]) -> Collector:
    return RedditCollector(source, cursor)
