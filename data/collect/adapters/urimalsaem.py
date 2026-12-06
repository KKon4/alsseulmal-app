"""우리말샘 Open API — term_candidates 중 아직 우리말샘 뜻이 없는 후보를 조회해 glosses에 보강한다.

키 필요: URIMALSAEM_KEY.

커서 {last_id}: 조회를 마친 후보 id. 응답 구조가 조금씩 달라 item/sense 가 dict 또는 list 모두 허용한다.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

from sqlalchemy import select

from app.models import TermCandidate
from app.settings import get_settings
from collect.base import Candidate, Collector, Doc, Http, get_sync_engine
from collect.registry import Source

API = "https://opendict.korean.go.kr/api/search"


def _as_list(v: Any) -> list[Any]:
    if v is None:
        return []
    return v if isinstance(v, list) else [v]


def norm_word(w: str) -> str:
    """'나중-에', '먹방^01', '먹방01' → 표제어 본체."""
    return re.sub(r"[\-^ ]|\d+$", "", w or "")


def parse_search(data: dict[str, Any], surface: str) -> list[tuple[str, str, str]]:
    """검색 JSON → [(표제어, 뜻, 링크)] 중 표면형과 일치하는 것만."""
    out = []
    ch = data.get("channel") or {}
    for item in _as_list(ch.get("item")):
        word = item.get("word") or (item.get("wordinfo") or {}).get("word") or ""
        if norm_word(word) != norm_word(surface):
            continue
        for s in _as_list(item.get("sense")):
            si = s.get("senseinfo") if isinstance(s.get("senseinfo"), dict) else s
            definition = (si.get("definition") or "").strip()
            if definition:
                out.append((word, definition, s.get("link") or si.get("link") or ""))
    return out


class UrimalsaemCollector(Collector):
    def __init__(self, source: Source, cursor: dict[str, Any], http: Http | None = None):
        super().__init__(source, cursor, http)
        st = get_settings()
        self.http = http or Http(ua=st.COLLECT_USER_AGENT, delay_s=max(0.5, st.COLLECT_DELAY_S / 2))
        self.key = st.URIMALSAEM_KEY

    def iterate(self) -> Iterator[Doc | Candidate]:
        engine = get_sync_engine()
        last = int(self.cursor.get("last_id", 0))
        batch = int(self.cfg.get("batch", 200))
        while True:
            with engine.connect() as c:
                rows = c.execute(
                    select(TermCandidate.id, TermCandidate.surface)
                    .where(
                        TermCandidate.id > last,
                        TermCandidate.lang == "ko",
                        TermCandidate.status.in_(("new", "drafted")),
                    )
                    .order_by(TermCandidate.id)
                    .limit(batch)
                ).all()
            if not rows:
                break
            for cid, surface in rows:
                r = self.http.get(
                    API, params={"key": self.key, "q": surface, "req_type": "json", "num": 10, "part": "word"}
                )
                last = cid
                self.cursor["last_id"] = last
                if r is None or r.status_code != 200:
                    continue
                try:
                    hits = parse_search(r.json(), surface)
                except ValueError:
                    continue
                if hits:
                    word, definition, link = hits[0]
                    gloss = " / ".join(d for _, d, _ in hits[:3])
                    yield Candidate(surface=surface, gloss=gloss, source="urimalsaem", title=word, url=link, lang="ko")
        engine.dispose()
        self.cursor["done"] = True


def make(source: Source, cursor: dict[str, Any]) -> Collector:
    return UrimalsaemCollector(source, cursor)
