"""수위 높은 표현 가리기 (safety_service): 명백한 조각·멸칭은 어디서든, 중의어는 명사 어절일 때만."""

from app.services.safety_service import filter_texts, is_explicit


def test_strong_fragments_and_slurs_are_explicit():
    bad = ["아 씨발 진짜", "ㅅㅂ 왜이럼", "존나 웃기네", "병신같은 소리"]
    bad += ["섹스 얘기", "틀딱들 또 시작", "개새끼야", "ㅈㄴ좋음"]
    for t in bad:
        assert is_explicit(t), t


def test_ambiguous_words_are_not_flagged_in_ordinary_use():
    ok = ["영화 보지 마", "시발점에서 출발", "잠을 자지 않고 버텼다"]
    ok += ["정액권 끊었다", "발기인 총회", "그 리팩토링은 나중에 해요", "애자일하게 가죠", "한남동에서 보자"]
    for t in ok:
        assert not is_explicit(t), t


def test_filter_texts_counts_hidden():
    kept, n = filter_texts(["좋아요", "ㅈㄴ 좋아요", "굿"], safe=True)
    assert kept == ["좋아요", "굿"] and n == 1
    assert filter_texts(["ㅈㄴ"], safe=False) == (["ㅈㄴ"], 0)
