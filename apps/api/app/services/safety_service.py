"""수위 높은 표현(욕설·성적 표현·멸칭) 가리기 — 사용자 토글 `safe` (기본 켬).

뜻을 지우는 게 아니라 **예문·등가 표현을 숨기고 가린 수를 돌려준다**. 사용자가 끄면 그대로 보인다.
판정은 두 겹:
1) 어디에 있어도 명백한 조각(공백 제거 후 부분 일치: 씨발·존나·ㅅㅂ·섹스…) + 채굴 금칙어(멸칭, mining_service.BLOCKLIST)
2) 다른 뜻으로도 흔히 쓰이는 짧은 말(보지·자지·시발·새끼·발기·정액…)은 kiwi가 **명사**로 분석한 어절일 때만
   ('영화 보지 마', '시발점', '새끼손가락', '정액권'은 가리지 않는다).
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from functools import lru_cache

from app.services.textnorm import nospace

log = logging.getLogger("alss.safety")

# 1) 명백한 조각 — 공백·기호를 뺀 글자열에서 부분 일치
STRONG: tuple[str, ...] = (
    # 욕설
    "씨발",
    "씨빨",
    "씨팔",
    "시팔",
    "쉬발",
    "쉬팔",
    "씨바",
    "씨댕",
    "시댕",
    "쓰발",
    "쓰바",
    "썅",
    "ㅆㅂ",
    "ㅅㅂ",
    "좆",
    "좇",
    "존나",
    "존내",
    "존니",
    "조낸",
    "ㅈㄴ",
    "지랄",
    "ㅈㄹ",
    "염병",
    "옘병",
    "엿먹",
    "엿이나",
    "병신",
    "븅신",
    "빙신",
    "ㅂㅅ",
    "ㅄ",
    "개새",
    "개쌔",
    "개년",
    "개놈",
    "개같",
    "개쓰레기",
    "쌍놈",
    "쌍년",
    "썅놈",
    "썅년",
    "니미",
    "니애미",
    "느금",
    "느검",
    "늬미",
    "엠창",
    "앰창",
    "애미뒤",
    "호로새",
    "호로자식",
    "창녀",
    "창년",
    "걸레년",
    "미친놈",
    "미친년",
    "미친새",
    "또라이",
    "똘아이",
    "빡대가리",
    "대가리",
    "뒈져",
    "뒤질래",
    "뒤져라",
    "ㄳㄲ",
    "ㅅㄲ",
    "ㅈㄲ",
    "씹새",
    "씹년",
    "씹놈",
    "씹창",
    "씹질",
    "씹할",
    "씹탱",
    "씹쓰레기",
    "ㅆㄹㄱ",
    "ㅗㅗ",
    # 성적 표현
    "섹스",
    "쎅스",
    "섹파",
    "야동",
    "야설",
    "야사",
    "포르노",
    "딸딸이",
    "딸치",
    "꼴리",
    "꼴릿",
    "꼴려",
    "질내",
    "강간",
    "성폭행",
    "몰카",
    "보빨",
    "보짓",
    "자짓",
    "떡치",
    "떡쳤",
    "애무",
    "오르가즘",
    "오르가슴",
    "노팬티",
    "젖꼭지",
    "젖탱",
    "유두",
    "항문",
    "애널",
    "콘돔",
    "사까시",
    "펠라",
    "후장",
    "음경",
    "음부",
    "성교",
    "자위행위",
    "섹드립",
    "야스",
)
# 2) 중의적인 말 — kiwi 명사(NN*) 어절일 때만
AMBIGUOUS_NOUNS: frozenset[str] = frozenset(
    {"보지", "자지", "시발", "새끼", "발기", "정액", "성기", "자위", "등신", "걸레", "졸라", "씹", "꼴", "년", "놈"}
)
_HANGUL_ONLY = re.compile(r"[^0-9A-Za-z가-힣ㄱ-ㅎㅏ-ㅣ]+")


def _blocklist() -> frozenset[str]:
    try:
        from app.services.mining_service import BLOCKLIST  # 멸칭 — 채굴 금칙어와 같은 목록

        return BLOCKLIST
    except Exception:  # noqa: BLE001 — 채굴 모듈이 없어도 기본 목록으로
        return frozenset()


@lru_cache(maxsize=1)
def _strong() -> tuple[str, ...]:
    # 멸칭 중 3글자 이상만 부분 일치로 — '애자'·'한남' 같은 2글자는 '애자일'·'한남동'에 걸리므로 어절 단위(_ambiguous)로
    extra = {w for w in _blocklist() if len(nospace(w)) >= 3}
    return tuple(sorted(set(STRONG) | extra, key=len, reverse=True))


@lru_cache(maxsize=1)
def _short_slurs() -> frozenset[str]:
    """2글자 멸칭('틀딱'·'한남'·'애자'): kiwi 사전에 없어 쪼개진다 → 어절 규칙(어절 전체이거나 조사·접미사만 붙음)."""
    return frozenset(w for w in _blocklist() if len(nospace(w)) < 3)


_EOJEOL = re.compile(r"[가-힣ㄱ-ㅎㅏ-ㅣA-Za-z0-9]+")
_SUFFIXES = frozenset(
    {
        "",
        "들",
        "이",
        "가",
        "은",
        "는",
        "을",
        "를",
        "도",
        "만",
        "아",
        "야",
        "의",
        "에",
        "과",
        "와",
        "랑",
        "들이",
        "들은",
        "들도",
        "들을",
        "들의",
        "들아",
        "들은요",
        "이다",
        "이야",
        "이네",
        "이지",
        "이잖아",
        "이라고",
        "임",
        "임ㅋ",
        "새끼",
        "놈",
        "년",
        "충",
    }
)


def _short_slur_hit(text: str) -> bool:
    slurs = _short_slurs()
    if not slurs:
        return False
    for e in _EOJEOL.findall(text):
        for w in slurs:
            if e.startswith(w) and e[len(w) :] in _SUFFIXES:
                return True
    return False


def _noun_hit(text: str) -> bool:
    try:
        from app.ai.spotter import tokenize

        toks = tokenize(text)
        for i, t in enumerate(toks):
            if not (t.tag.startswith("NN") and (t.form in AMBIGUOUS_NOUNS or t.lemma in AMBIGUOUS_NOUNS)):
                continue
            nxt = toks[i + 1] if i + 1 < len(toks) else None
            # 어절이 거기서 끝나거나(공백·끝·문장부호) 조사가 붙을 때만
            # — '정액권'·'발기인'·'새끼손가락'처럼 붙은 합성어는 아님
            plural = nxt is not None and nxt.tag == "XSN" and nxt.form in ("들", "놈", "년", "새끼")
            if nxt is None or nxt.start > t.end or nxt.tag[:1] in ("J", "S") or plural:
                return True
    except Exception as e:  # noqa: BLE001 — 형태소 분석 실패면 중의어는 가리지 않는다(과잉 차단보다 누락)
        log.debug("safety tokenize failed: %s", type(e).__name__)
    return False


@lru_cache(maxsize=4096)
def is_explicit(text: str) -> bool:
    """수위 높은 표현이 들어 있으면 True. 캐시(같은 예문이 반복된다)."""
    if not text:
        return False
    flat = _HANGUL_ONLY.sub("", nospace(text))
    if any(w in flat for w in _strong()):
        return True
    return _short_slur_hit(text) or _noun_hit(text)


def filter_texts(texts: Iterable[str], *, safe: bool) -> tuple[list[str], int]:
    """(남긴 문장들, 가린 수). safe=False면 그대로."""
    items = list(texts)
    if not safe:
        return items, 0
    kept = [t for t in items if not is_explicit(t)]
    return kept, len(items) - len(kept)
