"""표현 탐지기 (ADR-008 ① Spot): 문장 속에서 렉시콘 표현이 어디에 있는지 찾는다.

v1은 어절 n-gram + trigram 유사도였다(활용형·조사·띄어쓰기 변이를 놓침). v2는 kiwipiepy 형태소열 위에서
  (a) 표면형: 토큰 창의 공백 제거 글자열 == 표제어·변이형의 공백 제거형
  (b) 기본형: 토큰 창의 내용 형태소 lemma 열 == 표제어의 lemma 열  ('찢었음'·'찢었던데' → '찢다')
  (c) 오타:   짧은 창(4~12자)과 같은 첫 글자 표제어 사이 rapidfuzz ≥ SPOT_FUZZY_RATIO
로 찾고, 겹치는 span은 긴 것·확실한 것부터 남긴다. 집단으로 거르지 않는다 — 선택(Sense)에서 가중한다.

렉시콘 인덱스는 메모리에 둔다(표현 수만 개 규모). DB에서 읽어 만드는 쪽은 services/lexicon_service.py.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

from rapidfuzz import fuzz, process

from app.settings import get_settings

# 기본형 열을 만들 때 빼는 품사: 조사(J*), 어미(E*), 접미사 일부, 기호·공백·웃음
_SKIP_TAG_PREFIX = ("J", "E", "S", "W", "Z", "UN")
_SKIP_TAGS = {"XSN", "XSV", "XSA", "VCP", "VCN"}
_PUNCT_TAGS = {"SF", "SP", "SS", "SE", "SO", "SW", "SB"}
_SPACE = re.compile(r"\s+")
_LAUGH = re.compile(r"[ㅋㅎㅠㅜ]+")
MAX_WINDOW = 8  # 토큰 창 최대 길이 (표현 하나가 형태소 8개를 넘는 경우는 드물다)


def nospace(s: str) -> str:
    return _SPACE.sub("", s)


@dataclass(frozen=True)
class LexEntry:
    """인덱스에 올리는 표현 하나. usage = {집단 코드: 사용 비중 0~1}."""

    term_id: int
    surface: str
    variants: tuple[str, ...] = ()
    lemma: str | None = None
    status: str = "verified"
    lang: str = "ko"
    usage: dict[str, float] = field(default_factory=dict, hash=False, compare=False)

    @property
    def verified(self) -> bool:
        return self.status in ("seed", "verified")


@dataclass
class Span:
    start: int  # 원문 글자 오프셋
    end: int
    text: str  # 원문에서 그대로 잘라낸 조각
    term_id: int
    surface: str  # 렉시콘 표제어
    match: str  # surface | variant | lemma | fuzzy
    score: float  # 1.0(정확) ~ SPOT_FUZZY_RATIO(오타)

    def to_dict(self) -> dict[str, Any]:
        return {
            "start": self.start,
            "end": self.end,
            "text": self.text,
            "term_id": self.term_id,
            "surface": self.surface,
            "match": self.match,
            "score": round(self.score, 3),
        }


_MATCH_RANK = {"surface": 0, "variant": 1, "lemma": 2, "fuzzy": 3}


@dataclass
class Tok:
    form: str
    tag: str
    lemma: str
    start: int
    end: int

    @property
    def content(self) -> bool:
        if self.tag in _SKIP_TAGS or self.tag.startswith(_SKIP_TAG_PREFIX):
            return False
        return bool(self.lemma)


_kiwi_lock = threading.Lock()


@lru_cache(maxsize=1)
def get_kiwi() -> Any:
    """프로세스당 하나. 모델 로딩에 1~2초 걸리므로 처음 쓸 때 만든다 (main._warmup이 미리 부른다)."""
    from kiwipiepy import Kiwi

    return Kiwi(num_workers=1)


def tokenize(text: str) -> list[Tok]:
    """kiwi 형태소열 (원문 오프셋 포함). 웃음 표기는 토큰으로 두되 내용 형태소에서 빠진다(S* 태그)."""
    kiwi = get_kiwi()
    with _kiwi_lock:  # Kiwi.tokenize는 스레드 안전하지만 lru_cache 초기화와 겹치지 않게
        toks = kiwi.tokenize(text, normalize_coda=True, z_coda=False)
    out: list[Tok] = []
    for t in toks:
        lemma = getattr(t, "lemma", None) or t.form
        # 보조 용언·용언은 lemma('찢다'), 그 외는 형태 그대로
        out.append(Tok(form=t.form, tag=t.tag, lemma=lemma, start=t.start, end=t.start + t.len))
    return out


def lemma_key(toks: Iterable[Tok]) -> tuple[str, ...]:
    return tuple(t.lemma for t in toks if t.content)


class LexiconIndex:
    """표현 → 탐지용 색인. entries가 바뀌면 새로 만든다 (services/lexicon_service가 주기적으로 재적재)."""

    def __init__(self, entries: Iterable[LexEntry]):
        s = get_settings()
        self.fuzzy_ratio = s.SPOT_FUZZY_RATIO * 100
        self.min_chars = s.SPOT_MIN_CHARS
        self.entries: dict[int, LexEntry] = {}
        self.by_form: dict[str, tuple[int, str]] = {}  # 공백 제거 표면형 → (term_id, 'surface'|'variant')
        self.by_lemma: dict[tuple[str, ...], int] = {}  # 내용 lemma 열 → term_id
        self.fuzzy_buckets: dict[str, list[str]] = {}  # 첫 글자 → [공백 제거 표면형…] (오타 탐색 후보)
        self.max_form_len = 0
        for e in entries:
            self._add(e)

    def _add(self, e: LexEntry) -> None:
        self.entries[e.term_id] = e
        forms = [(e.surface, "surface")] + [(v, "variant") for v in e.variants]
        for raw, kind in forms:
            f = nospace(raw).lower()
            if len(f) < self.min_chars:
                continue
            # 표제어가 변이형보다, 먼저 등록된 것이 우선
            # (같은 글자열이 두 표현에 걸치면 verified 쪽이 먼저 오도록 호출부가 정렬)
            prev = self.by_form.get(f)
            if prev is None or (_MATCH_RANK[kind] < _MATCH_RANK[prev[1]] and not self.entries[prev[0]].verified):
                self.by_form[f] = (e.term_id, kind)
            self.max_form_len = max(self.max_form_len, len(f))
            if 4 <= len(f) <= 12 and e.lang == "ko":
                self.fuzzy_buckets.setdefault(f[0], []).append(f)
        # 기본형 열: 표제어(와 변이형)를 kiwi로 분석해 내용 lemma 열을 만든다. 한 토큰짜리 보통명사는 과탐지 위험이 커서
        # 두 글자 이상일 때만 (예: '폼' 단독은 제외, '찢다'·'개꿀'·'폼 미치다'는 포함)
        if e.lang != "ko":
            return
        for raw, _ in forms:
            toks = tokenize(raw)
            key = lemma_key(toks)
            if not key or key in self.by_lemma:
                continue
            if len(key) == 1 and (len(key[0]) < 2 or _is_common_verb_key(key[0])):
                continue
            # '다음에'·'나중에'처럼 조사까지가 표현인 말: 기본형 열이 ('다음',) 하나로 줄면
            # '다음 경기'를 전부 잡는다 → 표면형만
            # '고생했어' → ('고생',)·'합성이네' → ('합성',)도 같다: '-하다'·'-이다'가 뜻을 정하는데 떨어져 나간다
            if len(key) == 1 and any(t.tag[:1] == "J" or t.tag in ("XSV", "XSA", "VCP") for t in toks):
                continue
            # 'n트' → ('트다',): 로마자·숫자가 표현의 일부인데 기본형 열에서 빠진다 → 표면형만
            if any(t.tag in ("SL", "SN") for t in toks):
                continue
            # '가보자고' → ('가다', '보다')·'이게뭐노' → ('이것', '뭐'): 흔한 용언·대명사만 남는 열은
            # '가보지 않은'·'이게 뭐하는'까지 잡는다 → 표면형만
            if all(_is_common_verb_key(k) or k in _COMMON_PRONOUNS for k in key):
                continue
            self.by_lemma[key] = e.term_id

    # ---------- 탐지 ----------
    def spot(
        self,
        text: str,
        *,
        fuzzy: bool = True,
        statuses: Iterable[str] | None = None,
        langs: Iterable[str] | None = None,
    ) -> list[Span]:
        """langs: 켤 렉시콘 언어(예 {'ko'} 또는 {'ko','en'}). 영어 표제어(free·cat·book 같은 일반어의 속어 뜻)는
        영어 집단이 출발·상대에 있을 때만 켜는 용도. None이면 전부."""
        if not text or not self.entries:
            return []
        allow = set(statuses) if statuses else None
        allow_langs = set(langs) if langs else None
        toks = tokenize(text)
        cands: list[Span] = []
        n = len(toks)
        lowered = text.lower()
        for i in range(n):
            if toks[i].tag in _PUNCT_TAGS:  # 문장부호·웃음에서 시작하는 창은 없다 (외국어 SL·숫자 SN은 허용)
                continue
            for j in range(i, min(n, i + MAX_WINDOW)):
                win = toks[i : j + 1]
                f = nospace(lowered[win[0].start : win[-1].end])
                if len(f) > self.max_form_len + 3:
                    break
                hit = self.by_form.get(f)
                if hit:
                    cands.append(self._span(text, toks, i, j, hit[0], hit[1], 1.0))
                lk = lemma_key(win)
                if lk and win[0].content and win[-1].content and _inner_ok(win):
                    tid = self.by_lemma.get(lk)
                    if tid is not None and not (hit and hit[0] == tid):
                        cands.append(self._span(text, toks, i, j, tid, "lemma", 0.97))
                if fuzzy and not hit and 4 <= len(f) <= 12 and f[0] in self.fuzzy_buckets and j - i <= 3:
                    best = process.extractOne(
                        f, self.fuzzy_buckets[f[0]], scorer=fuzz.ratio, score_cutoff=self.fuzzy_ratio
                    )
                    if best:
                        tid, kind = self.by_form[best[0]]
                        cands.append(self._span(text, toks, i, j, tid, "fuzzy", best[1] / 100))
        if allow is not None:
            cands = [c for c in cands if self.entries[c.term_id].status in allow]
        if allow_langs is not None:
            cands = [c for c in cands if self.entries[c.term_id].lang in allow_langs]
        return _resolve(cands)

    def _span(self, text: str, toks: list[Tok], i: int, j: int, term_id: int, match: str, score: float) -> Span:
        # 뒤에 붙은 어미·조사·접미사('찢' + '었음', '나중' + '에')까지 span에 넣는다 — 치환할 때 통째로 바꾸기 위해
        end = toks[j].end
        k = j + 1
        # kiwi는 '쳤'=치+었처럼 한 음절을 두 형태소가 나눠 가져 오프셋이 겹칠 수 있다 → 인접(start <= end)로 본다
        while k < len(toks) and toks[k].start <= end and (toks[k].tag[:1] in ("E", "J") or toks[k].tag in _SKIP_TAGS):
            end = toks[k].end
            k += 1
        start = toks[i].start
        return Span(start, end, text[start:end], term_id, self.entries[term_id].surface, match, score)

    def usage(self, term_id: int) -> dict[str, float]:
        e = self.entries.get(term_id)
        return dict(e.usage) if e else {}


# 흔한 용언 기본형: 단독 키로 올리면 '간다·갔다·했어'를 전부 잡는다 (예: 변이형 '가보자고'의 키가 ('가다',)로 줄 때)
_COMMON_VERBS = frozenset(
    (
        "가다 오다 하다 보다 되다 주다 받다 타다 사다 쓰다 자다 먹다 살다 알다 "
        "말다 나다 내다 들다 두다 서다 차다 치다 켜다 끄다 쉬다 싸다 뛰다 뜨다 "
        "지다 짓다 잡다 넣다 놓다 묻다 믿다 밀다 열다 울다 웃다 읽다 입다 있다 "
        "없다 같다 좋다 크다 작다 많다 적다 길다 짧다 높다 낮다 늦다 빠르다 싫다 "
        "아니다 모르다 만들다 다르다 그렇다 이렇다 어떻다 바라다 생각하다 말하다 "
        "않다 버리다 싶다 놓다 계시다 드리다 "  # 보조용언 ('가 버리다'·'해 보다' 류 조합 키 거르기용)
    ).split()
)


_COMMON_PRONOUNS = frozenset("이것 그것 저것 이거 그거 저거 뭐 무엇 어디 누구 언제 왜 나 너 저 우리 너희 이 그".split())


def _inner_ok(win: list[Tok]) -> bool:
    """기본형 창 안쪽에 접미사·기호가 끼면 다른 말이다 ('네들덕에' ≠ '네덕'). 어미·조사(E*/J*)만 사이에 올 수 있다.

    '-하다'를 만드는 접미사(XSV·XSA)는 같은 말의 활용이라 허용한다 ('검토해 볼게요' = '검토해 보겠습니다').
    """
    return all(t.content or t.tag[:1] in ("E", "J") or t.tag in ("XSV", "XSA") for t in win[1:-1])


def _is_common_verb_key(lemma: str) -> bool:
    return lemma in _COMMON_VERBS


def _resolve(cands: list[Span]) -> list[Span]:
    """겹치는 후보 중 (긴 것, 확실한 매칭, 높은 점수) 순으로 남긴다. 같은 표현이 두 번 나오면 둘 다 남는다."""
    cands.sort(key=lambda c: (-(c.end - c.start), _MATCH_RANK[c.match], -c.score, c.start))
    kept: list[Span] = []
    for c in cands:
        if any(not (c.end <= k.start or c.start >= k.end) for k in kept):
            continue
        kept.append(c)
    kept.sort(key=lambda c: c.start)
    return kept


def strip_laugh(text: str) -> str:
    return _LAUGH.sub("", text)
