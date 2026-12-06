"""입력 정규화와 후보 표현 추출 (명세 7장 1·2단계, 형태소 분석기 없이 n-gram)."""

import re
import unicodedata

from app.settings import get_settings

_EMOJI = re.compile(
    "[\U0001f300-\U0001faff\U00002600-\U000027bf\U0001f000-\U0001f2ff\U0000fe0f\U0000200d]+", flags=re.UNICODE
)
_LAUGH = re.compile(r"([ㅋㅎㅠㅜ])\1{2,}")  # ㅋㅋㅋㅋ → ㅋㅋ
_SPACE = re.compile(r"\s+")
_NOISE_TOKEN = re.compile(r"^[ㅋㅎㅠㅜㄷㅇ]+$")  # 웃음·울음만 있는 어절은 후보에서 뺀다
_PUNCT = re.compile(r"[^\w\s']", flags=re.UNICODE)


def normalize(text: str) -> tuple[str, list[str]]:
    """(정규화 문장, 분리한 이모티콘 목록). 200자 초과 시 앞 200자만."""
    text = unicodedata.normalize("NFC", text)
    emojis = _EMOJI.findall(text)
    text = _EMOJI.sub(" ", text)
    text = _LAUGH.sub(r"\1\1", text)
    text = _SPACE.sub(" ", text).strip()
    return text[: get_settings().MAX_INPUT_CHARS], emojis


def nospace(s: str) -> str:
    return _SPACE.sub("", s)


def tokens(text: str) -> list[str]:
    out = []
    for tok in _PUNCT.sub(" ", text).split():
        if not _NOISE_TOKEN.match(tok):
            out.append(tok)
    return out


def core(text: str) -> str:
    """문장 전체가 사전 표현인지 비교할 때 쓰는 형태: 웃음·문장부호·공백 제거."""
    return "".join(tokens(text))


def ngrams(text: str, n_min: int | None = None, n_max: int | None = None) -> list[str]:
    """어절 n-gram (공백 제거 형태). 순서 유지, 중복 제거."""
    s = get_settings()
    n_min = n_min or s.NGRAM_MIN
    n_max = n_max or s.NGRAM_MAX
    toks = tokens(text)
    seen: dict[str, None] = {}
    for n in range(n_min, n_max + 1):
        for i in range(0, len(toks) - n + 1):
            g = "".join(toks[i : i + n])
            if len(g) >= 2:
                seen.setdefault(g, None)
    c = core(text)
    if c:
        seen.setdefault(c, None)
    return list(seen)
