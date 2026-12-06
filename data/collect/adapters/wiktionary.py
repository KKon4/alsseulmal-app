"""위키낱말사전 덤프(pages-articles.xml.bz2) 스트리밍 → 속어·은어 라벨이 붙은 뜻 → term_candidates.

ko: '== 한국어 ==' 절의 뜻 줄(#)에 {{속어}}·{{은어}}·{{비속어}}·{{신조어}}·{{인터넷 (은어)}} 틀,
    {{lb|ko|…속어…}}, (속어)/(은어) 괄호 라벨.
en: '==English==' 절의 뜻 줄에 {{lb|en|…}} 라벨 토큰 중 'slang'(Internet slang 포함)이 있는 것.
    'informal'만으로는 뽑지 않는다.
덤프는 data/raw/dumps/ 에 내려받아(이어받기) bz2 + iterparse로 읽는다.
커서 {pages}: 처리한 page 수(재시작 시 그만큼 건너뜀).
"""

from __future__ import annotations

import bz2
import re
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from typing import Any

from collect._paths import RAW
from collect.base import Candidate, Collector, Doc, Http, clean_text
from collect.registry import Source

_KO_LABEL_TPL = re.compile(r"\{\{\s*(속어|은어|비속어|신조어|인터넷 은어|인터넷 속어|인터넷)\s*[|}]")
_KO_LABEL_LB = re.compile(r"\{\{\s*(?:lb|label|라벨|분야)\s*\|\s*ko\s*\|[^}]*?(속어|은어|신조어|인터넷)")
# "(속어)", "(속어, 경멸적인 의미)", "(영국, 호주, 속어)", "([[은어]])" — 괄호 안 라벨 목록에 속어류 토큰이 있으면
_KO_LABEL_PAREN = re.compile(
    r"[(（]\s*(?:[^()（）]{0,60}?[,、·\s])?\s*(?:\[\[)?"
    r"(속어|은어|비속어|신조어|인터넷 은어|인터넷 속어|인터넷 용어)(?:\]\])?"
    r"(?:\s*[,、·][^()（）]{0,60})?\s*[)）]"
)
_KO_LABEL_LINK = re.compile(r"\[\[(속어|은어|비속어|신조어)\]\]")
# "숫자 0의 속어", "'좆'의 속어인", "속된 말", "형태=속어"
_KO_LABEL_FREE = re.compile(r"의 (?:속어|은어|비속어)(?:인|이다|\.|,|\s|$)|속된 말|형태=(?:속어|은어|비속어)")
_EN_LB = re.compile(r"\{\{\s*(?:lb|label|lbl)\s*\|\s*en\s*\|([^}]*)\}\}")

_RE_L2 = re.compile(r"^==\s*([^=]+?)\s*==\s*$", re.M)


def section(text: str, heading: str) -> str | None:
    """2단계 머리글(== X ==) 절 본문."""
    heads = list(_RE_L2.finditer(text))
    for i, m in enumerate(heads):
        if m.group(1).strip().lower() == heading.lower():
            end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
            return text[m.end() : end]
    return None


def def_lines(sec: str) -> list[str]:
    """뜻 줄: '# ...' (예문 '#:'·'#*'·하위 '##' 제외)."""
    out = []
    for line in sec.split("\n"):
        if line.startswith("#") and not line.startswith(("#:", "#*", "##")):
            out.append(line[1:].strip())
    return out


_RE_TPL_L = re.compile(r"\{\{\s*(?:l|m|w|link|ll)\s*\|\s*[a-z-]+\s*\|\s*([^}|]+)(?:\|[^}]*)?\}\}")
_RE_TPL_GLOSS = re.compile(r"\{\{\s*(?:gloss|gl|q|qualifier|i)\s*\|\s*([^}]*)\}\}")
_RE_TPL_NG = re.compile(r"\{\{\s*(?:n-g|non-gloss definition|non-gloss|ngd)\s*\|\s*([^}]*)\}\}")
_RE_TPL = re.compile(r"\{\{[^{}]*\}\}")
_RE_WLINK2 = re.compile(r"\[\[[^\]|]*\|([^\]]*)\]\]")
_RE_WLINK1 = re.compile(r"\[\[([^\]]*)\]\]")


def clean_wikitext(s: str) -> str:
    s = _RE_TPL_L.sub(r"\1", s)
    s = _RE_TPL_GLOSS.sub(r"(\1)", s)
    s = _RE_TPL_NG.sub(r"\1", s)
    for _ in range(3):  # 중첩 틀
        s = _RE_TPL.sub(" ", s)
    s = _RE_WLINK2.sub(r"\1", s)
    s = _RE_WLINK1.sub(lambda m: m.group(1).split("#")[0], s)
    s = re.sub(r"'''|''", "", s)
    s = re.sub(r"<ref[^>]*>.*?</ref>|<ref[^>]*/>", " ", s, flags=re.S)
    s = re.sub(r"\(\s*\)", "", s)
    return " ".join(clean_text(s).split())


def ko_slang_defs(text: str) -> list[str]:
    sec = section(text, "한국어")
    if sec is None:
        return []
    out = []
    for line in def_lines(sec):
        if (
            _KO_LABEL_TPL.search(line)
            or _KO_LABEL_LB.search(line)
            or _KO_LABEL_PAREN.search(line)
            or _KO_LABEL_LINK.search(line)
            or _KO_LABEL_FREE.search(line)
        ):
            d = re.sub(r"^\s*[(（][^)）]{0,80}[)）]\s*", "", clean_wikitext(line))  # 앞의 라벨 괄호는 뗀다
            if len(d) >= 2:
                out.append(d)
    return out


def _en_is_slang(labels: str) -> bool:
    toks = [t.strip().lower() for t in re.split(r"[|_,;]", labels)]
    toks = [t for t in toks if t]
    if "slang" in toks:
        return True
    return any(t.endswith(" slang") or t.startswith("slang ") for t in toks)


def en_slang_defs(text: str) -> list[str]:
    sec = section(text, "English")
    if sec is None:
        return []
    out = []
    for line in def_lines(sec):
        m = _EN_LB.search(line)
        if m and _en_is_slang(m.group(1)):
            d = clean_wikitext(line)
            if len(d) >= 3:
                out.append(d)
    return out


def iter_pages(fileobj) -> Iterator[tuple[str, str, str]]:
    """(title, ns, text) — 메모리에 전체를 올리지 않는다."""
    title = ns = txt = None
    for _event, el in ET.iterparse(fileobj, events=("end",)):
        tag = el.tag.rsplit("}", 1)[-1]
        if tag == "title":
            title = el.text or ""
        elif tag == "ns":
            ns = el.text or "0"
        elif tag == "text":
            txt = el.text or ""
        elif tag == "page":
            yield title or "", ns or "0", txt or ""
            title = ns = txt = None
            el.clear()


def extract(edition: str, title: str, text: str) -> list[str]:
    return ko_slang_defs(text) if edition == "ko" else en_slang_defs(text)


class WiktionaryCollector(Collector):
    def iterate(self) -> Iterator[Doc | Candidate]:
        edition = self.cfg["edition"]
        lang = self.cfg.get("lang", edition)
        url = self.source.url
        dest = str(RAW / "dumps" / url.rsplit("/", 1)[-1])
        http = self.http or Http(ua=_ua(), delay_s=1.0)
        self.http = http
        http.download(url, dest)
        skip = int(self.cursor.get("pages", 0))
        n = 0
        with bz2.BZ2File(dest, "rb") as f:
            for title, ns, text in iter_pages(f):
                n += 1
                if n <= skip:
                    continue
                self.cursor["pages"] = n
                if ns != "0" or not title or len(title) > 40 or ":" in title:
                    continue
                defs = extract(edition, title, text)
                if not defs:
                    continue
                gloss = " / ".join(defs[:3])
                base = "https://ko.wiktionary.org/wiki/" if edition == "ko" else "https://en.wiktionary.org/wiki/"
                yield Candidate(
                    surface=title,
                    gloss=gloss,
                    source=f"wiktionary_{edition}",
                    title=title,
                    url=base + title.replace(" ", "_"),
                    lang=lang,
                )
        self.cursor["done"] = True


def _ua() -> str:
    from app.settings import get_settings

    return get_settings().COLLECT_USER_AGENT


def make(source: Source, cursor: dict[str, Any]) -> Collector:
    return WiktionaryCollector(source, cursor)
