"""뜻풀이 검출기 — 테스트 10개(뜻풀이 5, 정상 5)를 먼저 쓰고 구현한다 (명세 7장)."""

import pytest

from app.ai.gloss_detector import is_gloss

KEYS = ["폼 미쳤다", "폼미쳤다"]
EQS = ["물이 제대로 올랐네", "물이 올랐다"]

GLOSS = [
    ("'폼 미쳤다'는 실력이 최고조라는 뜻이에요", "폼 미쳤다"),
    ("이 말은 상대가 아주 잘했다는 것을 의미합니다", "폼 미쳤다 ㅋㅋ"),
    ("20대가 쓰는 신조어로 매우 잘한다는 말", "폼 미쳤다"),
    ("'찢었다'는 압도적으로 잘했다는 줄임말", "찢었음"),
    ("폼 미쳤다, 오늘 진짜 대단하다", "폼 미쳤다"),  # 핵심 표현 그대로 + 상대 집단 표현 없음
]
NORMAL = [
    ("오늘 물이 제대로 올랐네, 아주 날아다녔어", "폼 미쳤다 ㅋㅋ 오늘 완전 찢었음"),
    ("물이 올랐다", "폼 미쳤다"),
    ("he's cooking today", "폼 미쳤다"),
    ("마음만 받을게, 오늘은 빠질게", "아 회식 2차는 저는 괜찮아요"),
    ("그건 좀 어려울 듯 ㅋㅋ", "검토해 보겠습니다"),
]


@pytest.mark.parametrize("phrase,text", GLOSS)
def test_gloss_detected(phrase: str, text: str) -> None:
    assert is_gloss(phrase, text, KEYS, EQS)


@pytest.mark.parametrize("phrase,text", NORMAL)
def test_normal_not_gloss(phrase: str, text: str) -> None:
    assert not is_gloss(phrase, text, KEYS, EQS)


def test_length_ratio() -> None:
    long = "상대방의 능력이 아주 뛰어나서 모두가 감탄할 수밖에 없는 상황에 대한 이야기"
    assert is_gloss(long, "폼 미쳤다")
    assert not is_gloss("물이 올랐네", "ㄹㅇ")  # 짧은 입력에 길이 비율만으로 걸리지 않음


def test_splices_meaning_detects_dictionary_gloss_inside_sentence():
    from app.ai.gloss_detector import splices_meaning

    m = ["주식 가격이나 가치가 크게 떨어지는 것", "힘들어도 끝까지 참고 버팀"]
    assert splices_meaning("주식 가격이나 가치가 크게 떨어지는 것 참고 견디자", m)
    assert not splices_meaning("주식이 폭삭 내려앉아서 그냥 참고 버티는 중이네, 하하", m)
    # 짧은 뜻(6자 미만)은 자연스러운 말과 겹치니 보지 않는다
    assert not splices_meaning("오늘 정말 최고다", ["최고다"])
    # 첫 절만 끼워 넣어도 (sense.short_meaning) 잡는다
    assert splices_meaning(
        "꾸민 듯 안 꾸민 듯 자연스러운 모습 입고 나갈래", ["꾸민 듯 안 꾸민 듯 자연스러운 모습, 수수한 멋"]
    )
    # 상대 집단 등가 표현 안의 글자열이면 끼워 넣기가 아니다
    assert not splices_meaning("오늘 물이 제대로 올랐네", ["물이 제대로 올랐네"], allowed=["물이 제대로 올랐네"])
