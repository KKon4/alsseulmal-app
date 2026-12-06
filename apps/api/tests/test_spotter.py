"""표현 탐지기 (ADR-008 ①): 표면형·변이형·기본형(활용)·오타, 겹침 해소, 어미까지 span."""

from app.ai.spotter import LexEntry, LexiconIndex


def _idx() -> LexiconIndex:
    return LexiconIndex(
        [
            LexEntry(1, "폼 미쳤다", ("폼미쳤다", "폼 미쳤음"), status="seed", usage={"gen20": 0.8}),
            LexEntry(2, "찢었다", ("찢었음", "완전 찢음"), status="seed"),
            LexEntry(3, "나중에", ("나중에 봐",), status="seed"),
            LexEntry(4, "럭키비키", (), status="ai_candidate"),
            LexEntry(5, "폼", (), status="verified"),  # 짧은 표현은 긴 표현에 덮인다
            LexEntry(6, "he's cooking", (), status="seed", lang="en"),
        ]
    )


def test_surface_and_variant_spacing():
    sp = _idx().spot("오늘 폼미쳤다 진짜")
    assert [(x.surface, x.match) for x in sp] == [("폼 미쳤다", "surface")]  # 공백 제거형이 표제어와 같다
    assert sp[0].text == "폼미쳤다"
    sp = _idx().spot("오늘 폼 미쳤음")
    assert [(x.surface, x.match) for x in sp] == [("폼 미쳤다", "variant")]


def test_conjugation_via_lemma_and_span_includes_ending():
    sp = _idx().spot("김 대리님 요즘 폼 미쳤던데요")
    assert [(x.surface, x.match) for x in sp] == [("폼 미쳤다", "lemma")]
    assert sp[0].text == "폼 미쳤던데요"
    sp = _idx().spot("어제 무대 완전 찢었음 ㅋㅋ")
    assert sp[0].surface == "찢었다" and sp[0].text.startswith("완전 찢었음")


def test_typo_fuzzy():
    sp = _idx().spot("걔 폼미쳣다")
    assert sp and sp[0].surface == "폼 미쳤다" and sp[0].match in ("fuzzy", "lemma")


def test_longest_wins_and_no_group_filter():
    sp = _idx().spot("나중에 봐 ㅋㅋ 폼 미쳤다")
    assert [x.surface for x in sp] == ["나중에", "폼 미쳤다"]
    assert sp[0].text == "나중에 봐"


def test_status_filter_and_candidates_detected_by_default():
    idx = _idx()
    assert [x.surface for x in idx.spot("완전 럭키비키잖아")] == ["럭키비키"]
    assert idx.spot("완전 럭키비키잖아", statuses=("seed", "verified")) == []


def test_english_entry_surface_only():
    sp = _idx().spot("bro he's cooking fr")
    assert [x.surface for x in sp] == ["he's cooking"]


def test_no_match_fast_and_empty():
    idx = _idx()
    assert idx.spot("") == []
    assert idx.spot("오늘 점심 뭐 먹지") == []


def test_single_short_verb_lemma_not_indexed():
    """가보자고의 기본형 열이 (가다,)로 줄면 간다·갔다를 전부 잡는다 → 한 글자 어간 용언 단독 키는 올리지 않는다."""
    idx = LexiconIndex([LexEntry(9, "가보자고", (), status="seed"), LexEntry(2, "찢었다", (), status="seed")])
    assert idx.spot("나 먼저 간다") == []
    assert idx.spot("어제 갔다 왔어") == []
    assert [x.surface for x in idx.spot("오늘 발표 찢었음")] == ["찢었다"]  # 두 글자 어간은 유지


def test_langs_filter_keeps_english_lexicon_off_for_korean_pairs():
    """영어 표제어는 영어 집단이 있을 때만 — 한국어끼리 번역에서 'free' 같은 일반어의 속어 뜻이 끼어들지 않게."""
    idx = LexiconIndex(
        [LexEntry(6, "he's cooking", (), status="seed", lang="en"), LexEntry(2, "찢었다", (), status="seed")]
    )
    assert idx.spot("bro he's cooking 찢었다", langs={"ko"}) and all(
        x.surface == "찢었다" for x in idx.spot("bro he's cooking 찢었다", langs={"ko"})
    )
    assert [x.surface for x in idx.spot("bro he's cooking", langs={"ko", "en"})] == ["he's cooking"]


def test_lemma_window_rejects_inner_suffix():
    """'네들덕에'는 '네덕'이 아니다(사이에 접미사 '들'). 어미·조사만 끼는 '생각 좀 해볼게'는 여전히 잡는다."""
    idx = LexiconIndex([LexEntry(11, "네덕", (), status="verified"), LexEntry(3, "생각 좀 해 보자", (), status="seed")])
    assert idx.spot("다 네들덕에 이모양이다") == []
    assert [x.surface for x in idx.spot("그건 생각 좀 해볼게")] == ["생각 좀 해 보자"]


def test_particle_and_common_verb_lemma_keys_not_indexed():
    """잡음 정리(ADR-009): 조사까지가 표현인 '다음에'는 '다음 경기'를,
    흔한 용언 조합 '가보자고'는 '가보지 않은'을 잡지 않는다.

    표면형·변이형 일치와 활용형('찢었음'·'나중에요'·'폼 미쳤던데')은 그대로.
    """
    idx = LexiconIndex(
        [
            LexEntry(26, "다음에", ("다음 기회에",), status="seed"),
            LexEntry(3, "나중에", ("나중에 봐",), status="seed"),
            LexEntry(9, "가보자고", ("가자고",), status="seed"),
            LexEntry(2, "찢었다", (), status="seed"),
            LexEntry(1, "폼 미쳤다", (), status="seed"),
            LexEntry(7, "검토해 보겠습니다", (), status="seed"),
        ]
    )
    assert idx.spot("중꺾마! 다음 경기 또 하면 되지") == []
    assert idx.spot("광주에 가보지 않은 사람") == []
    assert [x.surface for x in idx.spot("다음에 밥 한번 먹자")] == ["다음에"]
    assert [(x.surface, x.text) for x in idx.spot("그건 나중에요")] == [("나중에", "나중에요")]
    assert [x.surface for x in idx.spot("오늘 발표 찢었음 가보자고")] == ["찢었다", "가보자고"]
    assert [x.surface for x in idx.spot("김 대리 요즘 폼 미쳤던데")] == ["폼 미쳤다"]
    assert [x.surface for x in idx.spot("그 건은 검토해 볼게요")] == ["검토해 보겠습니다"]  # ('검토','보다')는 유지


def test_lemma_keys_that_drop_the_distinctive_part_not_indexed():
    """'고생했어'('-하다')·'합성이네'('-이다')·'이게뭐노'('-노')·'n트'(로마자)는
    기본형 열이 뜻을 정하는 부분을 잃는다 → 표면형만.

    '찢었다'·'인정'·'킹받네'·'폼 미쳤다'처럼 기본형 열이 표현 자체인 것은 계속 활용형을 잡는다.
    """
    idx = LexiconIndex(
        [
            LexEntry(31, "고생 많았다", ("고생했어",), status="seed"),
            LexEntry(32, "합성이네", ("합성임",), status="verified"),
            LexEntry(33, "이게뭐노", (), status="verified"),
            LexEntry(34, "n트", (), status="verified"),
            LexEntry(35, "인정", (), status="verified"),
            LexEntry(36, "킹받네", (), status="verified"),
        ]
    )
    assert idx.spot("국민들 허벌고생하게 만드는구먼") == []
    assert idx.spot("진짜 안 어울리네 합성인 줄") == []
    assert idx.spot("도대체 지금 이게 뭐하는 짓입니까") == []
    assert idx.spot("오버 홀트 (지미") == []
    assert [x.surface for x in idx.spot("오늘 고생했어 이게뭐노 합성이네")] == ["고생 많았다", "이게뭐노", "합성이네"]
    assert [x.surface for x in idx.spot("그건 인정해 진짜 킹받았어")] == ["인정", "킹받네"]
