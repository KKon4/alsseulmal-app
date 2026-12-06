"""나무위키 덤프(HF parquet) → 신조어·유행어·줄임말·인터넷 은어 문서만 골라 term_candidates 후보.

판정(is_slang_article): 제목 ≤ 15자 · 넘겨주기/특수 이름공간 아님 · 인물/작품/게임 표가 없음 ·
  (a) 정리한 본문 앞 400자에 신조어 계열 낱말이 있거나
  (b) 제목에 공백이 없고 본문이 "…의 줄임말/…을 뜻하는 신조어"류로 시작.
gloss = 정리한 첫 1~3문장 ≤ 600자. glosses[].gloss 에 그 값을, title 에 문서 제목을 둔다.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Iterable, Iterator
from typing import Any

from sqlalchemy import text as sql_text

from collect.adapters import hf_common
from collect.base import Candidate, Collector, Doc, clean_text, get_sync_engine, split_sents
from collect.registry import Source

SLANG_WORDS = (
    "신조어",
    "유행어",
    "인터넷 은어",
    "은어",
    "속어",
    "비속어",
    "줄임말",
    "준말",
    "밈",
    "급식체",
    "축약어",
    "인터넷 용어",
    "커뮤니티 용어",
    "디시 용어",
    "유행하는 말",
)
_SLANG_ALT = "|".join(re.escape(w) for w in SLANG_WORDS)
# "X는 … 신조어이다 / 은어로 / 줄임말이며 / 밈의 하나" — 문서 주제가 그 '말'이라고 말하는 정의문
_RE_SLANG_DEF = re.compile(
    rf"(?<![가-힣])(?:{_SLANG_ALT})"
    r"(?:이다|다\.|다$|이며|며|로|로서|로써|인 |이자|이기도|의 (?:하나|일종)|로 쓰|로 통|를 말|을 말|이라고|라고"
    r"|\.|,|\s*$)"
    r"|(?:을|를) (?:뜻하는|가리키는|일컫는|이르는|의미하는|부르는) "
    r"(?:신조어|유행어|인터넷 은어|은어|속어|비속어|줄임말|밈)"
)
_RE_LEAD_DEF = re.compile(
    r"^.{0,60}?(의 줄임말|을 줄인 말|를 줄인 말|을 뜻하는 신조어|를 뜻하는 신조어|을 의미하는 신조어"
    r"|를 의미하는 신조어|을 줄여 부르는|를 줄여 부르는|의 준말)",
    re.S,
)
# 나무위키가 직접 붙인 분류 틀: [include(틀:속어 유행어 관련 정보)] 등 — 가장 강한 신호
_RE_TPL_SLANG = re.compile(
    r"\[include\(틀:[^)\]\n]{0,60}(속어|유행어|신조어|은어|인터넷 용어|밈)[^)\]\n]{0,60}\)", re.I
)
# 동음이의·안내 문서
_RE_DISAMBIG = re.compile(r"다른 뜻|동음이의|항목으로|문서로|를 찾으신|을 찾으신|넘겨주기|리다이렉트")
# 첫 문장이 작품·인물·단체·게임을 소개하는 글
_RE_WORK = re.compile(
    r"(노래|수록곡|앨범|음반|싱글|코너|등장인물|캐릭터|작품|소설|영화|드라마|애니메이션|게임|밴드|가수|배우|성우|기업|회사|프로그램|방송"
    r"|유닛|단체|기관|정당|선수|감독|작가|만화|웹툰|시리즈|브랜드|제품|스킬|아이템|카드|무기|종족|지역|도시|국가|학교|대학)"
    r"(?:이다|다\.|다$|이며|로|의|인|에서|에 등장|로 등장|을 말|를 말|\s*$)"
)
# 인물·작품·게임·단체 문서의 표(infobox) 행에 흔한 항목 이름
_RE_ENTITY = re.compile(
    r"\|\|\s*(?:'''|\[\[)?\s*(출생|사망|국적|본관|신체|데뷔|소속사|소속|발매일|발매|개발사|개발|유통사|장르|플랫폼"
    r"|방영 기간|방영|연출|감독|출판사|작가|레이블|설립|창립|본사|대표|학력|종교|직업|가족|서비스 시작|등급)"
    r"\s*(?:'''|\]\])?\s*\|\|"
)
_RE_HANGUL = re.compile(r"[가-힣]")
_RE_REDIRECT = re.compile(r"^\s*#(redirect|넘겨주기)", re.I)
_RE_NS = re.compile(r"^(파일|틀|분류|사용자|나무위키|휴지통|포털|위키|도움말|템플릿):")

# --- 나무마크 정리 ---
_RE_FOOT = re.compile(r"\[\*[^\[\]]*(?:\[[^\[\]]*\][^\[\]]*)*\]")
_RE_LINK = re.compile(r"\[\[(?:파일|분류|틀):[^\]]*\]\]")
_RE_LINK2 = re.compile(r"\[\[([^\]|]*)\|([^\]]*)\]\]")
_RE_LINK1 = re.compile(r"\[\[([^\]]*)\]\]")
_RE_MACRO = re.compile(
    r"\[(?:목차|각주|include|youtube|nicovideo|kakaotv|age|date|br|clearfix|anchor|ruby|math)[^\]]*\]", re.I
)
_RE_BRACE3 = re.compile(
    r"\{\{\{#!(?:wiki|folding|html|syntax)[^\n]*\n?|\{\{\{(?:#[0-9a-zA-Z,]+|\+\d|-\d) ?|\}\}\}|\{\{\{"
)
_RE_QUOTE = re.compile(r"'''|''|~~|--|__|\^\^|,,")
_RE_HEAD = re.compile(r"^\s*={1,6}#?\s*.*?\s*#?={1,6}\s*$", re.M)
_RE_TABLE = re.compile(r"^\s*\|\|.*$", re.M)
_RE_ATTACH = re.compile(r"attachment:[^\s\]]+|https?://\S+")
_RE_LIST = re.compile(r"^\s*(?:\*|1\.|a\.|>)+\s*", re.M)


def strip_namumark(src: str) -> str:
    s = src
    s = _RE_BRACE3.sub(" ", s)
    s = _RE_FOOT.sub(" ", s)
    s = _RE_LINK.sub(" ", s)
    s = _RE_LINK2.sub(r"\2", s)
    s = _RE_LINK1.sub(lambda m: m.group(1).split("#")[0], s)
    s = _RE_MACRO.sub(" ", s)
    s = _RE_TABLE.sub(" ", s)
    s = _RE_HEAD.sub("\n", s)
    s = _RE_ATTACH.sub(" ", s)
    s = _RE_QUOTE.sub("", s)
    s = _RE_LIST.sub("", s)
    return clean_text(s)


def lead_paragraph(src: str) -> str:
    """첫 머리글(== ==) 앞 본문. 머리글이 먼저 오면 첫 절."""
    body = _RE_REDIRECT.sub("", src)
    parts = _RE_HEAD.split(body, maxsplit=2)
    lead = parts[0].strip()
    if len(strip_namumark(lead)) < 20 and len(parts) > 1:
        lead = parts[1]
    return lead


_RE_SLANG_WORD = re.compile(rf"(?<![가-힣])(?:{_SLANG_ALT})")
# 로마자 제목(UDP·SMTP)은 줄임말·축약어가 아니라 이 강한 낱말이 있어야 한다.
# 한글 표준어 약어(원전·수녀)는 걸러내지 못한다 — kiwi 사전은 썩소·세체 같은 은어도 일반 명사로 알아
# '표준어 여부' 신호가 못 된다. 채굴 단계의 말뭉치 빈도가 가른다.
_RE_SLANG_STRONG_WORD = re.compile(r"(?<![가-힣])(?:신조어|유행어|인터넷 은어|은어|속어|비속어|밈|급식체)")
_RE_LATIN_TITLE = re.compile(r"^[A-Za-z0-9 .\-]+$")


def classify_article(title: str, text: str) -> str:
    """'이 문서의 주제가 신조어·은어·유행어·줄임말·밈이다'를 판정.
    "strong": 분류 틀이 붙었거나 머리글이 정의문("…은 신조어이다", "…의 줄임말")
    "weak": 첫 두 문장에 그런 낱말이 언급됨 · "": 아님. 채굴은 strong을 먼저, weak은 빈도 증거가 있을 때만."""
    if not title or len(title) > 15 or "/" in title or _RE_NS.match(title) or _RE_REDIRECT.match(text or ""):
        return ""
    if not _RE_HANGUL.search(title) and len(title) > 12:  # 긴 로마자·숫자 제목(프로토콜·약어·곡명)은 뺀다
        return ""
    head = text[:3000]
    if _RE_ENTITY.search(head):
        return ""
    lead = strip_namumark(lead_paragraph(head))
    if not lead or _RE_DISAMBIG.search(lead[:150]):
        return ""
    if _RE_TPL_SLANG.search(head[:600]):
        return "strong"
    sents = split_sents(lead)
    first = sents[0] if sents else lead[:200]
    head2 = " ".join(sents[:2])[:250]
    if _RE_WORK.search(first) and not _RE_SLANG_DEF.search(first):
        return ""  # 첫 문장이 작품·인물·단체 소개면(그 안에 '밈'이 언급돼도) 아니다
    if _RE_LATIN_TITLE.match(title) and not _RE_SLANG_STRONG_WORD.search(head2):
        return ""  # UDP·SMTP 같은 약어
    tier = ""
    if _RE_SLANG_DEF.search(head2):
        tier = "strong"
    elif " " not in title and _RE_HANGUL.search(title) and _RE_LEAD_DEF.search(lead[:120]):
        tier = "strong"
    elif _RE_HANGUL.search(title) and _RE_SLANG_WORD.search(head2):
        tier = "weak"
    return tier


def is_slang_article(title: str, text: str) -> bool:
    return bool(classify_article(title, text))


def make_gloss(text: str, max_chars: int = 600) -> str:
    lead = strip_namumark(lead_paragraph(text[:6000]))
    sents = split_sents(lead)
    out = " ".join(sents[:3]).strip()
    return out[:max_chars]


def surface_from_title(title: str) -> str:
    """'나중에(은어)' → '나중에'. 뒤 괄호 수식만 떼고 나머지는 그대로."""
    return re.sub(r"\s*\([^)]*\)\s*$", "", title).strip()


# ---------------------------------------------------------------- --fill-glosses
_RE_REDIRECT_TARGET = re.compile(r"^\s*#(?:redirect|넘겨주기)\s+(.+?)\s*$", re.I | re.M)


def norm_key(s: str) -> str:
    """제목·표면형 비교 키: NFC, 공백 제거, 대소문자 무시."""
    return "".join(unicodedata.normalize("NFC", s).split()).casefold()


def parse_redirect(text: str) -> str | None:
    m = _RE_REDIRECT_TARGET.search(text[:300] if text else "")
    return m.group(1).split("#")[0].strip() if m else None


def load_fill_targets() -> dict[str, set[str]]:
    """norm_key → 표면형 집합. 나무위키 gloss가 아직 없는 term_candidates + slang_terms 표면형."""
    engine = get_sync_engine()
    targets: dict[str, set[str]] = {}
    with engine.connect() as c:
        rows = c.execute(
            sql_text(
                'SELECT surface FROM term_candidates WHERE NOT (glosses @> \'[{"source": "namuwiki"}]\'::jsonb) '
                "UNION SELECT surface FROM slang_terms"
            )
        ).scalars()
        for surf in rows:
            if surf and len(surf) <= 120:
                targets.setdefault(norm_key(surf), set()).add(surf)
    engine.dispose()
    return targets


def iter_fill_glosses(
    scan: Callable[[], Iterable[tuple[str, str]]], targets: dict[str, set[str]]
) -> Iterator[Candidate]:
    """슬랭 필터 없이, 제목이 대상 표면형과 정확히(공백·대소문자 무시) 일치하는 문서의 머리글을 gloss로.
    '제목(수식)' 꼴도 수식을 뗀 제목으로 비교. 넘겨주기 문서는 대상 제목을 모아 두고 2차 훑기에서 채운다."""
    needed: dict[str, set[str]] = {}
    done: set[str] = set()

    def emit(title: str, body: str, surfaces: set[str]) -> Iterator[Candidate]:
        gloss = make_gloss(body)
        if len(gloss) < 5:
            return
        for surf in surfaces:
            if surf in done:
                continue
            done.add(surf)
            yield Candidate(
                surface=surf,
                gloss=gloss,
                source="namuwiki",
                title=title,
                url=f"https://namu.wiki/w/{title}",
                lang="ko",
                note="title",
            )

    for title, body in scan():
        if not title or not body:
            continue
        keys = {norm_key(title), norm_key(surface_from_title(title))}
        surfaces: set[str] = set()
        for k in keys:
            surfaces |= targets.get(k, set())
        if not surfaces:
            continue
        target = parse_redirect(body)
        if target:
            needed.setdefault(norm_key(target), set()).update(surfaces)
            continue
        yield from emit(title, body, surfaces)
    if needed:
        for title, body in scan():
            if not title or not body:
                continue
            surfaces = needed.get(norm_key(title), set()) - done
            if not surfaces or parse_redirect(body):
                continue
            yield from emit(title, body, surfaces)


class NamuwikiCollector(Collector):
    def _scan(self, files: list[str], cols: list[str]) -> Iterator[tuple[str, str]]:
        tcol, xcol = self.cfg.get("title_column", "title"), self.cfg.get("text_column", "text")
        nscol = self.cfg.get("namespace_column")
        for fn in files:
            path = hf_common.download(self.cfg["repo"], fn)
            for _rg, data in hf_common.iter_row_groups(path, cols, 0):
                ns = data.get(nscol) if nscol else None
                for i, (title, body) in enumerate(zip(data[tcol], data[xcol], strict=True)):
                    if ns is not None and str(ns[i]) not in ("0", "문서", ""):
                        continue
                    yield title, body

    def iterate(self) -> Iterator[Doc | Candidate]:
        if self.cfg.get("fill_glosses"):
            yield from self._iterate_fill()
            return
        yield from self._iterate_filter()

    def _iterate_fill(self) -> Iterator[Doc | Candidate]:
        files = hf_common.resolve_files(self.cfg)
        tcol, xcol = self.cfg.get("title_column", "title"), self.cfg.get("text_column", "text")
        nscol = self.cfg.get("namespace_column")
        cols = [tcol, xcol] + ([nscol] if nscol else [])
        targets = load_fill_targets()
        self.cursor["targets"] = len(targets)
        n = 0
        for cand in iter_fill_glosses(lambda: self._scan(files, cols), targets):
            n += 1
            self.cursor["filled"] = n
            yield cand
        self.cursor["done"] = True

    def _iterate_filter(self) -> Iterator[Doc | Candidate]:
        files = hf_common.resolve_files(self.cfg)
        tcol, xcol = self.cfg.get("title_column", "title"), self.cfg.get("text_column", "text")
        nscol = self.cfg.get("namespace_column")
        cols = [tcol, xcol] + ([nscol] if nscol else [])
        shard0, rg0 = int(self.cursor.get("shard", 0)), int(self.cursor.get("rg", 0))
        self.cursor["n_shards"] = len(files)
        src_name = "namuwiki"
        for si in range(shard0, len(files)):
            path = hf_common.download(self.cfg["repo"], files[si])
            for rg, data in hf_common.iter_row_groups(path, cols, rg0 if si == shard0 else 0):
                ns = data.get(nscol) if nscol else None
                for i, (title, body) in enumerate(zip(data[tcol], data[xcol], strict=True)):
                    if ns is not None and str(ns[i]) not in ("0", "문서", ""):
                        continue
                    tier = classify_article(title, body) if title and body else ""
                    if not tier:
                        continue
                    gloss = make_gloss(body)
                    if len(gloss) < 5:
                        continue
                    yield Candidate(
                        surface=surface_from_title(title),
                        gloss=gloss,
                        source=src_name,
                        title=title,
                        url=f"https://namu.wiki/w/{title}",
                        lang="ko",
                        note=tier,
                    )
                self.cursor.update(
                    {"shard": si, "rg": rg + 1, "rows": int(self.cursor.get("rows", 0)) + len(data[tcol])}
                )
            self.cursor.update({"shard": si + 1, "rg": 0})
        self.cursor["done"] = True


def make(source: Source, cursor: dict[str, Any]) -> Collector:
    return NamuwikiCollector(source, cursor)
