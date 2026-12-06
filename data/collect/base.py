"""수집기 공용 기계 — 텍스트 정리·문장 분리·품질 점수·해시, robots/속도 제한 HTTP, DB Sink, 출처 동기화, 실행 루프.

원칙(ADR-008 3.1): robots.txt를 요청 전에 읽고 따른다 · 사이트당 요청 간격 ≥ COLLECT_DELAY_S, 동시 1
· 본문만(닉네임·IP·URL 저장 안 함) · 글 단위 해시로 중복 제거 · 용량 상한(CORPUS_MAX_GB)을 배치마다 확인하고 멈춘다.
"""

from __future__ import annotations

import hashlib
import html
import json
import logging
import re
import sys
import time
import unicodedata
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

import httpx
from sqlalchemy import Engine, create_engine, func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.models import CollectState, CorpusDoc, CorpusSent, CorpusSource, TermCandidate
from app.settings import get_settings
from collect.registry import SOURCES, Source, normalise_priors

log = logging.getLogger("collect")

# ---------------------------------------------------------------------------
# 텍스트
# ---------------------------------------------------------------------------
_RE_TAG = re.compile(r"<[^>]{1,400}>")
_RE_URL = re.compile(r"(?:https?://|www\.)\S+|\b[a-z0-9.-]+\.(?:com|net|org|kr|co\.kr|io|me|tv|gg)(?:/\S*)?", re.I)
_RE_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_RE_PHONE = re.compile(r"\b0\d{1,2}[-. ]?\d{3,4}[-. ]?\d{4}\b|\b01[016789]\d{7,8}\b")
_RE_MENTION = re.compile(r"(?<![\w가-힣])@[\w가-힣.]{1,30}(?:님)?")
_RE_ZW = re.compile(r"[​-‏ -‮⁠-⁤﻿­]")
_RE_WS = re.compile(r"[ \t\r\f\v 　]+")
_RE_NL = re.compile(r"\n{2,}")
_RE_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def clean_text(s: str) -> str:
    """HTML·URL·이메일·전화번호·@멘션·제로폭 문자 제거, 공백 정리, NFC. 줄바꿈은 남긴다(문장 분리에 쓴다)."""
    if not s:
        return ""
    s = unicodedata.normalize("NFC", s)
    s = re.sub(r"<br\s*/?>|</p>|</div>|</li>|</tr>", "\n", s, flags=re.I)
    s = _RE_TAG.sub(" ", s)
    s = html.unescape(s)
    s = _RE_ZW.sub("", s)
    s = _RE_CTRL.sub(" ", s)
    s = _RE_EMAIL.sub(" ", s)  # URL보다 먼저: 도메인 규칙이 메일 주소 뒷부분을 먼저 먹지 않게
    s = _RE_URL.sub(" ", s)
    s = _RE_PHONE.sub(" ", s)
    s = _RE_MENTION.sub(" ", s)
    s = _RE_WS.sub(" ", s)
    s = "\n".join(line.strip() for line in s.split("\n"))
    s = _RE_NL.sub("\n", s)
    return s.strip()


def text_hash(s: str) -> str:
    """정규화(소문자·공백 축약·NFC) 뒤 sha1. 같은 글이 공백만 달라도 같은 해시."""
    norm = " ".join(unicodedata.normalize("NFC", s).lower().split())
    return hashlib.sha1(norm.encode("utf-8")).hexdigest()


# 문장 끝: 종결 부호 묶음, 또는 ㅋㅋ/ㅎㅎ/ㅠㅠ/ㅜㅜ 웃음·울음 표기 묶음 뒤에 공백
_RE_SENT_END = re.compile(r"(?<=[.!?…。]|[ㅋㅎㅠㅜ])\s+(?=[\"'“‘(\[]?[가-힣A-Za-z0-9ㄱ-ㅎ])")
_RE_TRAIL = re.compile(r"[.!?…。]+$")


def split_sents(s: str) -> list[str]:
    """빠른 규칙 분리: 줄바꿈 → 종결 부호(.!?…)·웃음 표기 뒤 공백. 2글자 미만 조각은 앞 문장에 붙인다."""
    out: list[str] = []
    for line in s.split("\n"):
        line = line.strip()
        if not line:
            continue
        for piece in _RE_SENT_END.split(line):
            piece = piece.strip()
            if not piece:
                continue
            if len(_RE_TRAIL.sub("", piece)) < 2 and out:
                out[-1] = out[-1] + " " + piece
            else:
                out.append(piece)
    return out


_RE_HANGUL = re.compile(r"[가-힣]")
_RE_LATIN = re.compile(r"[A-Za-z]")
_RE_JAMO = re.compile(r"[ㄱ-ㅎㅏ-ㅣ]")
_RE_DIGIT_PUNCT = re.compile(r"[\d\W_]")
_RE_REPEAT = re.compile(r"(.)\1{5,}")


def quality(s: str) -> float:
    """0~1. 길이 6~200 적정(400 이상 0), 한글·로마자 비율, 반복 문자, 숫자·기호 비중, URL 잔재."""
    n = len(s)
    if n < 6:
        return 0.0
    if "http" in s or "www." in s:
        return 0.0
    q = 1.0
    if n > 200:
        q *= max(0.0, 1.0 - (n - 200) / 200)
        if q == 0.0:
            return 0.0
    body = s.replace(" ", "")
    if not body or len(set(body)) <= 2:  # "ㅋㅋㅋㅋㅋㅋ", "ㅠㅠㅠㅠ"
        return 0.0
    letters = len(_RE_HANGUL.findall(body)) + len(_RE_LATIN.findall(body))
    jamo = len(_RE_JAMO.findall(body))
    ratio = (letters + 0.5 * jamo) / len(body)
    if ratio < 0.5:
        q *= max(0.0, ratio / 0.5)
    if len(_RE_DIGIT_PUNCT.findall(body)) / len(body) > 0.5:
        q *= 0.5
    m = _RE_REPEAT.search(body)
    if m:
        q *= 0.6
    if len(set(body)) < max(3, len(body) * 0.2):  # "ㅋㅋㅋㅋㅋㅋ", "아아아아"
        q *= 0.5
    return round(min(1.0, max(0.0, q)), 3)


def parse_dt(s: str | None) -> datetime | None:
    """게시판 시각 문자열 → aware datetime(KST 가정). 못 읽으면 None."""
    if not s:
        return None
    s = s.strip()
    from datetime import timedelta, timezone

    kst = timezone(timedelta(hours=9))
    for fmt in (
        "%Y-%m-%dT%H:%M:%S%z",
        "%Y-%m-%d %H:%M:%S",
        "%Y.%m.%d %H:%M:%S",
        "%Y.%m.%d (%H:%M:%S)",
        "%Y-%m-%d %H:%M",
        "%Y.%m.%d %H:%M",
        "%y.%m.%d %H:%M",
        "%y.%m.%d %H:%M:%S",
        "%Y-%m-%d",
        "%Y.%m.%d",
        "%y/%m/%d",
        "%y.%m.%d",
    ):
        try:
            dt = datetime.strptime(s, fmt)
        except ValueError:
            continue
        return dt if dt.tzinfo else dt.replace(tzinfo=kst)
    return None


# ---------------------------------------------------------------------------
# 수집 항목
# ---------------------------------------------------------------------------
@dataclass
class Doc:
    text: str
    kind: str = "post"  # post | comment | row
    external_id: str | None = None
    board: str | None = None
    posted_at: datetime | None = None
    title: str | None = None  # meta={title}만. 닉네임·id·IP·URL은 절대 넣지 않는다


@dataclass
class Candidate:
    surface: str
    gloss: str
    source: str  # namuwiki | wiktionary_ko | wiktionary_en | urimalsaem | urban_dictionary
    title: str = ""
    url: str = ""
    lang: str = "ko"
    lemma: str | None = None
    note: str = ""  # 출처 어댑터의 판정 등급 등 (예: 나무위키 "strong"/"weak"). glosses[].match 로 저장


# ---------------------------------------------------------------------------
# HTTP: robots + 속도 제한 + 백오프
# ---------------------------------------------------------------------------
class SourceBlocked(Exception):
    """403 두 번 — 사이트가 우리를 막았다. 출처 실행을 멈춘다."""


class SizeCapReached(Exception):
    """CORPUS_MAX_GB 도달."""


class RobotsRules:
    """robots.txt 한 호스트분. urllib.robotparser는 `*`·`$` 와일드카드를 모르고 '먼저 나온 규칙'이 이기므로
    (clien `Disallow: /*?*`, DC `Allow: /` + 갤러리별 Disallow) Google 규격대로 '가장 긴 일치'가 이기게 구현."""

    def __init__(self, body: str, ua: str):
        self.rules: list[tuple[bool, str, re.Pattern[str]]] = []  # (allow?, pattern, regex)
        token = ua.split("/")[0].split(" ")[0].lower()
        groups: list[tuple[list[str], list[tuple[bool, str]]]] = []
        agents: list[str] = []
        rules: list[tuple[bool, str]] = []
        last_was_agent = False
        for raw in body.splitlines():
            line = raw.split("#", 1)[0].strip()
            if not line or ":" not in line:
                continue
            key, _, val = line.partition(":")
            key, val = key.strip().lower(), val.strip()
            if key == "user-agent":
                if not last_was_agent and agents:
                    groups.append((agents, rules))
                    agents, rules = [], []
                agents.append(val.lower())
                last_was_agent = True
            elif key in ("allow", "disallow"):
                rules.append((key == "allow", val))
                last_was_agent = False
            else:
                last_was_agent = False
        if agents:
            groups.append((agents, rules))
        chosen: list[tuple[bool, str]] | None = None
        for ag, rl in groups:  # 우리 토큰이 든 그룹 > `*`
            if any(a != "*" and (a in token or token in a) for a in ag):
                chosen = rl
                break
        if chosen is None:
            for ag, rl in groups:
                if "*" in ag:
                    chosen = rl
                    break
        for allow, pat in chosen or []:
            if not pat:
                continue  # 'Disallow:' 빈 값 = 전부 허용
            self.rules.append((allow, pat, self._compile(pat)))

    @staticmethod
    def _compile(pat: str) -> re.Pattern[str]:
        anchored = pat.endswith("$")
        core = pat[:-1] if anchored else pat
        rx = "".join(".*" if ch == "*" else re.escape(ch) for ch in core)
        return re.compile("^" + rx + ("$" if anchored else ""))

    def allowed(self, path: str) -> bool:
        """가장 긴 일치가 이기고 같으면 Allow. 단 보수적으로, 와일드카드가 든 Disallow(`/*?*` 같은 사이트 전역 제약)는
        일치하면 항상 이긴다 — 사이트 의도를 넓게 읽는 쪽이 안전하다."""
        best: tuple[int, bool] | None = None
        for allow, pat, rx in self.rules:
            if rx.match(path):
                if not allow and ("*" in pat or pat.endswith("$")):
                    return False
                score = len(pat)
                if best is None or score > best[0] or (score == best[0] and allow):
                    best = (score, allow)
        return True if best is None else best[1]


class RobotsCache:
    """호스트별 robots.txt 캐시. 우리 UA 기준. 4xx면 전부 허용, 5xx/네트워크 오류면 보수적으로 금지."""

    def __init__(self, ua: str, client: httpx.Client | None = None):
        self.ua = ua
        self.client = client
        self._cache: dict[str, RobotsRules | None] = {}

    def _load(self, host: str, scheme: str) -> RobotsRules | None:
        url = f"{scheme}://{host}/robots.txt"
        try:
            client = self.client or httpx.Client(timeout=15, headers={"User-Agent": self.ua}, follow_redirects=True)
            r = client.get(url)
        except httpx.HTTPError as e:
            log.warning(json.dumps({"event": "robots_error", "host": host, "error": str(e)}, ensure_ascii=False))
            return None
        if r.status_code >= 500:
            return None
        if r.status_code >= 400:
            return RobotsRules("", self.ua)  # 없는 robots → 전부 허용
        return RobotsRules(r.text, self.ua)

    def parse_text(self, host: str, body: str) -> None:
        """테스트·오프라인용: robots 본문을 직접 넣는다."""
        self._cache[host] = RobotsRules(body, self.ua)

    def allowed(self, url: str) -> bool:
        parts = urlsplit(url)
        host = parts.netloc
        if host not in self._cache:
            self._cache[host] = self._load(host, parts.scheme or "https")
        rules = self._cache[host]
        if rules is None:
            return False
        path = parts.path or "/"
        if parts.query:
            path += "?" + parts.query
        return rules.allowed(path)


class RateLimiter:
    """호스트별 마지막 요청 시각. 같은 호스트에 delay_s 미만 간격으로 요청하지 않는다."""

    def __init__(self, delay_s: float):
        self.delay_s = delay_s
        self._last: dict[str, float] = {}

    def wait(self, host: str) -> None:
        now = time.monotonic()
        last = self._last.get(host)
        if last is not None:
            gap = self.delay_s - (now - last)
            if gap > 0:
                time.sleep(gap)
        self._last[host] = time.monotonic()


class Http:
    """robots 확인 → 속도 제한 → 요청. 429/5xx는 지수 백오프(최대 5회), 403은 두 번이면 SourceBlocked."""

    def __init__(self, ua: str, delay_s: float, robots: RobotsCache | None = None, timeout: float = 30.0):
        self.ua = ua
        self.client = httpx.Client(
            timeout=timeout,
            headers={"User-Agent": ua, "Accept-Language": "ko,en;q=0.8"},
            follow_redirects=True,
        )
        self.robots = robots or RobotsCache(ua, self.client)
        self.limiter = RateLimiter(delay_s)
        self.forbidden = 0
        self.n_requests = 0
        self.skipped_robots = 0

    def request(self, method: str, url: str, *, referer: str | None = None, **kw: Any) -> httpx.Response | None:
        """허용되지 않은 URL은 None. 재시도 뒤에도 실패면 None. 403 2회 → SourceBlocked."""
        if not self.robots.allowed(url):
            self.skipped_robots += 1
            log.info(json.dumps({"event": "robots_skip", "url": url}))
            return None
        host = urlsplit(url).netloc
        headers = dict(kw.pop("headers", {}) or {})
        if referer:
            headers["Referer"] = referer
        backoff = max(1.0, self.limiter.delay_s)
        for attempt in range(5):
            self.limiter.wait(host)
            self.n_requests += 1
            try:
                r = self.client.request(method, url, headers=headers, **kw)
            except httpx.HTTPError as e:
                log.warning(json.dumps({"event": "http_error", "url": url, "error": str(e), "attempt": attempt}))
                time.sleep(backoff)
                backoff *= 2
                continue
            if r.status_code == 403:
                self.forbidden += 1
                log.warning(json.dumps({"event": "forbidden", "url": url, "count": self.forbidden}))
                if self.forbidden >= 2:
                    raise SourceBlocked(url)
                return None
            if r.status_code == 429 or r.status_code >= 500:
                log.warning(json.dumps({"event": "retry", "url": url, "status": r.status_code, "sleep": backoff}))
                time.sleep(backoff)
                backoff *= 2
                continue
            if r.status_code == 200:
                self.forbidden = 0
            return r
        return None

    def get(self, url: str, **kw: Any) -> httpx.Response | None:
        return self.request("GET", url, **kw)

    def post(self, url: str, **kw: Any) -> httpx.Response | None:
        return self.request("POST", url, **kw)

    def download(self, url: str, dest: str, chunk: int = 1 << 20) -> str:
        """큰 파일을 data/raw/ 로 스트리밍 내려받기. 크기가 같으면 건너뛰고, 다르면 Range로 이어받기."""
        import os

        if not self.robots.allowed(url):
            raise SourceBlocked(f"robots disallows {url}")
        head = self.client.head(url)
        total = int(head.headers.get("Content-Length", "0") or 0)
        have = os.path.getsize(dest) if os.path.exists(dest) else 0
        if total and have == total:
            return dest
        headers = {"Range": f"bytes={have}-"} if have and total and have < total else {}
        mode = "ab" if headers else "wb"
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with self.client.stream("GET", url, headers=headers, timeout=120) as r:
            r.raise_for_status()
            with open(dest, mode) as f:
                for part in r.iter_bytes(chunk):
                    f.write(part)
        return dest


# ---------------------------------------------------------------------------
# DB
# ---------------------------------------------------------------------------
def get_sync_engine(url: str | None = None) -> Engine:
    return create_engine(url or get_settings().DATABASE_URL, pool_pre_ping=True, hide_parameters=True)


def corpus_bytes(engine: Engine) -> int:
    """corpus_docs + corpus_sents (인덱스·TOAST 포함) 바이트."""
    with engine.connect() as c:
        return int(
            c.execute(
                text("SELECT pg_total_relation_size('corpus_docs') + pg_total_relation_size('corpus_sents')")
            ).scalar()
            or 0
        )


def upsert_sources(engine: Engine, sources: Iterable[Source] = SOURCES) -> int:
    """레지스트리 → corpus_sources.

    없는 행은 넣고(enabled는 레지스트리 기본값), 있는 행은 메타데이터만 갱신(enabled는 건드리지 않는다).
    """
    n = 0
    with engine.begin() as c:
        for s in sources:
            priors = normalise_priors(s.group_priors)
            stmt = pg_insert(CorpusSource).values(
                code=s.code,
                name=s.name,
                kind=s.kind,
                license=s.license,
                url=s.url,
                lang=s.lang,
                group_priors=priors,
                enabled=s.enabled,
                notes=s.notes,
            )
            stmt = stmt.on_conflict_do_update(
                index_elements=[CorpusSource.code],
                set_={
                    "name": stmt.excluded.name,
                    "kind": stmt.excluded.kind,
                    "license": stmt.excluded.license,
                    "url": stmt.excluded.url,
                    "lang": stmt.excluded.lang,
                    "group_priors": stmt.excluded.group_priors,
                    "notes": stmt.excluded.notes,
                },
            )
            c.execute(stmt)
            n += 1
    return n


def source_row(engine: Engine, code: str) -> CorpusSource | None:
    with engine.connect() as c:
        return c.execute(select(CorpusSource).where(CorpusSource.code == code)).first()  # type: ignore[return-value]


MAX_DOC_CHARS = 20_000
MAX_SENT_CHARS = 1_000
MIN_SENT_QUALITY = 0.3


class Sink:
    """배치 적재. docs → ON CONFLICT (source_id, text_hash) DO NOTHING RETURNING id → 그 글의 문장(quality ≥ 0.3).
    후보(term_candidates)는 surface 단위 upsert, glosses는 (source, title) 중복 없이 합친다.
    flush마다 collect_state(cursor·stats)를 저장하고 용량 상한을 확인한다."""

    def __init__(
        self,
        engine: Engine,
        source_id: int,
        source_code: str,
        *,
        cursor: dict[str, Any] | None = None,
        batch_size: int = 200,
        max_bytes: int | None = None,
        log_every: int = 1000,
    ):
        self.engine = engine
        self.source_id = source_id
        self.source_code = source_code
        self.cursor: dict[str, Any] = cursor if cursor is not None else {}
        self.batch_size = batch_size
        self.max_bytes = max_bytes if max_bytes is not None else int(get_settings().CORPUS_MAX_GB * (1 << 30))
        self.log_every = log_every
        self._docs: list[Doc] = []
        self._cands: dict[str, list[Candidate]] = {}
        self.stats: dict[str, int] = {
            "docs_seen": 0,
            "docs_inserted": 0,
            "docs_dup": 0,
            "docs_skipped": 0,
            "sents_inserted": 0,
            "cands_seen": 0,
            "cands_upserted": 0,
        }
        self._since_log = 0
        self.t0 = time.monotonic()

    # -- 입력 --
    def add(self, item: Doc | Candidate) -> None:
        if isinstance(item, Doc):
            self.add_doc(item)
        else:
            self.add_candidate(item)

    def add_doc(self, d: Doc) -> None:
        self.stats["docs_seen"] += 1
        d.text = clean_text(d.text)
        if len(d.text) < 2:
            self.stats["docs_skipped"] += 1
            return
        if len(d.text) > MAX_DOC_CHARS:
            d.text = d.text[:MAX_DOC_CHARS]
        self._docs.append(d)
        if len(self._docs) >= self.batch_size:
            self.flush()

    def add_candidate(self, c: Candidate) -> None:
        self.stats["cands_seen"] += 1
        c.surface = " ".join(c.surface.split())
        if not c.surface or len(c.surface) > 120:
            return
        c.gloss = clean_text(c.gloss)[:600]
        bucket = self._cands.setdefault(c.surface, [])
        if not any(x.source == c.source and x.title == c.title for x in bucket):
            bucket.append(c)
        if len(self._cands) >= self.batch_size * 2:
            self.flush()

    # -- 적재 --
    def check_cap(self) -> None:
        used = corpus_bytes(self.engine)
        if used >= self.max_bytes:
            raise SizeCapReached(f"corpus {used / (1 << 30):.2f} GB ≥ cap {self.max_bytes / (1 << 30):.2f} GB")

    def flush(self) -> None:
        if self._docs:
            self.check_cap()
            self._flush_docs()
        if self._cands:
            self._flush_cands()
        self.save_state()
        if self._since_log >= self.log_every:
            self._since_log = 0
            self.log_progress()

    def _flush_docs(self) -> None:
        docs, self._docs = self._docs, []
        rows = []
        seen: set[str] = set()
        for d in docs:
            h = text_hash(d.text)
            if h in seen:
                self.stats["docs_dup"] += 1
                continue
            seen.add(h)
            rows.append(
                {
                    "source_id": self.source_id,
                    "external_id": (d.external_id or None) and d.external_id[:80],
                    "board": (d.board or None) and d.board[:60],
                    "kind": d.kind[:8],
                    "text_hash": h,
                    "text": d.text,
                    "posted_at": d.posted_at,
                    "meta": {"title": d.title[:200]} if d.title else {},
                }
            )
        if not rows:
            return
        by_hash = {r["text_hash"]: r for r in rows}
        with self.engine.begin() as c:
            stmt = (
                pg_insert(CorpusDoc)
                .on_conflict_do_nothing(constraint="uq_corpus_docs_hash")
                .returning(CorpusDoc.id, CorpusDoc.text_hash)
            )
            inserted = c.execute(stmt, rows).all()
            self.stats["docs_inserted"] += len(inserted)
            self.stats["docs_dup"] += len(rows) - len(inserted)
            sent_rows = []
            for doc_id, h in inserted:
                r = by_hash[h]
                for i, s in enumerate(split_sents(r["text"])):
                    if len(s) > MAX_SENT_CHARS:
                        continue
                    q = quality(s)
                    if q < MIN_SENT_QUALITY:
                        continue
                    sent_rows.append(
                        {
                            "doc_id": doc_id,
                            "source_id": self.source_id,
                            "idx": min(i, 32000),
                            "text": s,
                            "n_chars": len(s),
                            "term_ids": [],
                            "quality": q,
                            "posted_at": r["posted_at"],
                        }
                    )
            if sent_rows:
                c.execute(CorpusSent.__table__.insert(), sent_rows)
                self.stats["sents_inserted"] += len(sent_rows)
        self._since_log += len(rows)

    def _flush_cands(self) -> None:
        cands, self._cands = self._cands, {}
        surfaces = list(cands)
        with self.engine.begin() as c:
            existing = {
                row.surface: row
                for row in c.execute(
                    select(TermCandidate.id, TermCandidate.surface, TermCandidate.glosses).where(
                        TermCandidate.surface.in_(surfaces)
                    )
                )
            }
            new_rows = []
            for surf, bucket in cands.items():
                entries = [
                    {
                        "source": c.source,
                        "title": c.title,
                        "gloss": c.gloss,
                        "url": c.url,
                        **({"match": c.note} if c.note else {}),
                    }
                    for c in bucket
                ]
                if surf in existing:
                    glosses = list(existing[surf].glosses or [])
                    added = [
                        e
                        for e in entries
                        if not any(g.get("source") == e["source"] and g.get("title") == e["title"] for g in glosses)
                    ]
                    if not added:
                        continue
                    c.execute(
                        TermCandidate.__table__.update()
                        .where(TermCandidate.id == existing[surf].id)
                        .values(glosses=glosses + added, updated_at=func.now())
                    )
                    self.stats["cands_upserted"] += 1
                else:
                    first = bucket[0]
                    new_rows.append(
                        {
                            "surface": surf,
                            "lemma": first.lemma,
                            "lang": first.lang,
                            "glosses": entries,
                            "status": "new",
                        }
                    )
            if new_rows:
                c.execute(pg_insert(TermCandidate).on_conflict_do_nothing(index_elements=["surface"]), new_rows)
                self.stats["cands_upserted"] += len(new_rows)
        self._since_log += len(surfaces)

    def save_state(self) -> None:
        stats = dict(self.stats)
        stats["elapsed_s"] = int(time.monotonic() - self.t0)
        stats["updated_at"] = datetime.now(UTC).isoformat(timespec="seconds")
        with self.engine.begin() as c:
            stmt = pg_insert(CollectState).values(source_code=self.source_code, cursor=self.cursor, stats=stats)
            c.execute(
                stmt.on_conflict_do_update(
                    index_elements=[CollectState.source_code],
                    set_={"cursor": stmt.excluded.cursor, "stats": stmt.excluded.stats, "updated_at": func.now()},
                )
            )

    def log_progress(self) -> None:
        el = max(1e-6, time.monotonic() - self.t0)
        log.info(
            json.dumps(
                {
                    "event": "progress",
                    "source": self.source_code,
                    **self.stats,
                    "docs_per_min": round(self.stats["docs_inserted"] / el * 60, 1),
                    "cursor": self.cursor,
                },
                ensure_ascii=False,
                default=str,
            )
        )


def load_state(engine: Engine, code: str) -> tuple[dict[str, Any], dict[str, Any]]:
    with engine.connect() as c:
        row = c.execute(select(CollectState.cursor, CollectState.stats).where(CollectState.source_code == code)).first()
    return (dict(row.cursor or {}), dict(row.stats or {})) if row else ({}, {})


# ---------------------------------------------------------------------------
# Collector 기반 클래스·실행 루프
# ---------------------------------------------------------------------------
class Collector:
    """어댑터 공통.

    iterate()가 Doc/Candidate를 내보내고 cursor(dict)를 제자리에서 갱신하면 Sink가 flush마다 저장한다.
    """

    def __init__(self, source: Source, cursor: dict[str, Any], http: Http | None = None):
        self.source = source
        self.cfg = source.config
        self.cursor = cursor
        self.http = http

    def iterate(self) -> Iterator[Doc | Candidate]:  # pragma: no cover - 어댑터가 구현
        raise NotImplementedError

    def close(self) -> None:
        if self.http is not None:
            self.http.client.close()


@dataclass
class RunLimits:
    max_docs: int | None = None
    max_minutes: float | None = None


@dataclass
class RunResult:
    stopped_by: str = "exhausted"  # exhausted | max_docs | max_minutes | size_cap | blocked | error
    stats: dict[str, Any] = field(default_factory=dict)


def run_collector(collector: Collector, sink: Sink, limits: RunLimits | None = None) -> RunResult:
    """항목을 Sink에 넣고, 한도·상한·차단을 만나면 깨끗하게(flush 후) 멈춘다."""
    limits = limits or RunLimits()
    res = RunResult()
    t0 = time.monotonic()
    n_items = 0
    try:
        for item in collector.iterate():
            sink.add(item)
            n_items += 1
            if limits.max_docs and sink.stats["docs_seen"] + sink.stats["cands_seen"] >= limits.max_docs:
                res.stopped_by = "max_docs"
                break
            if limits.max_minutes and (time.monotonic() - t0) / 60 >= limits.max_minutes:
                res.stopped_by = "max_minutes"
                break
        sink.flush()
    except SizeCapReached as e:
        res.stopped_by = "size_cap"
        log.error(json.dumps({"event": "size_cap", "detail": str(e)}))
    except SourceBlocked as e:
        res.stopped_by = "blocked"
        log.error(json.dumps({"event": "blocked", "detail": str(e)}))
        sink.flush()
    except KeyboardInterrupt:
        res.stopped_by = "interrupted"
        sink.flush()
    finally:
        collector.close()
    sink.log_progress()
    res.stats = dict(sink.stats)
    return res


def setup_logging(level: int = logging.INFO) -> None:
    h = logging.StreamHandler(sys.stderr)
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [h]
    root.setLevel(level)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
