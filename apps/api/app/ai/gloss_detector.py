"""뜻풀이 검출기 (명세 7장).

'뜻풀이' = 상대 집단의 말이 아니라 국어책식 설명이 돌아온 경우. 이 판단이 제품의 핵심 품질 기준이다.
규칙: 정규식 6개 + 길이 비율 + '입력 핵심 표현이 그대로 들어 있고 상대 집단 등가 표현이 하나도 없음'.
"""

import re
from collections.abc import Iterable

from app.settings import get_settings

GLOSS_PATTERNS = [
    re.compile(r"라는\s?뜻"),
    re.compile(r"(을|를)\s?의미"),
    re.compile(r"(은|는)\s.*말이다"),
    re.compile(r"신조어"),
    re.compile(r"줄임말"),
    re.compile(r"표현이다|표현입니다|표현이에요"),
]
# 아주 짧은 입력('ㄹㅇ')에 길이 비율만으로 걸리지 않도록 하는 최소 길이
GLOSS_MIN_LEN = 20
# 사전 뜻풀이 끼워 넣기 판정에 쓰는 뜻의 최소 글자 (공백·기호 제외) — '최고다' 같은 짧은 뜻은 자연스러운 말과 겹친다
SPLICE_MIN_CHARS = 6
_NON_WORD = re.compile(r"[^\w]")


def _ns(s: str) -> str:
    return re.sub(r"\s+", "", s)


def is_gloss(
    phrase: str,
    text: str,
    key_terms: Iterable[str] = (),
    target_equivalents: Iterable[str] = (),
    check_length: bool = True,
) -> bool:
    """phrase가 뜻풀이(설명문)이면 True.

    key_terms: 입력에서 찾은 핵심 표현(사전 히트 surface·variant)
    target_equivalents: 그 표현들의 상대 집단 등가 표현
    """
    phrase = (phrase or "").strip()
    if not phrase:
        return True
    if any(p.search(phrase) for p in GLOSS_PATTERNS):
        return True
    ratio = get_settings().GLOSS_LEN_RATIO
    if check_length and len(phrase) >= GLOSS_MIN_LEN and len(phrase) > ratio * max(1, len(text.strip())):
        return True
    # 번역되지 않고 입력 문장이 통째로 나온 경우 (긴 입력만)
    t = re.sub(r"[^\w]", "", text)
    if len(t) >= 6 and t in re.sub(r"[^\w]", "", phrase):
        return True
    keys = [_ns(k) for k in key_terms if k and len(_ns(k)) >= 2]
    eqs = [_ns(e) for e in target_equivalents if e]
    p = _ns(phrase)
    if keys and eqs and any(k in p for k in keys) and not any(e in p for e in eqs):
        return True
    return False


def _short(meaning: str) -> str:
    """뜻의 첫 절 (sense_service.SenseCand.short_meaning 과 같은 규칙)."""
    m = meaning.split("(")[0].split(",")[0].strip()
    return m or meaning


def splices_meaning(phrase: str, meanings: Iterable[str], allowed: Iterable[str] = ()) -> bool:
    """사전 뜻풀이를 문장에 그대로 끼워 넣었는가 (ADR-009).

    예: '주식 떡락해서 존버 중' → '주식 가격이나 가치가 크게 떨어지는 것 참고 견디자'. 풀이문과 코사인이 ≈1이라
    뜻 보존 점수로는 못 거르고, 정규식에도 안 걸린다.
    allowed: 상대 집단 등가 표현(그 안에 든 글자열은 끼워 넣기가 아니다).
    """
    p = _NON_WORD.sub("", phrase or "")
    if not p:
        return False
    ok = [_NON_WORD.sub("", a) for a in allowed if a]
    for m in meanings:
        for cand in {m, _short(m)}:
            c = _NON_WORD.sub("", cand or "")
            if len(c) >= SPLICE_MIN_CHARS and c in p and not any(c in a for a in ok):
                return True
    return False
