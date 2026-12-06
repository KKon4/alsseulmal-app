from app.ai.confidence import confidence_v2, resolve_score
from app.ai.prompts import render
from app.services.textnorm import core, ngrams, normalize
from app.services.translate_service import _mood


def test_normalize_laugh_and_emoji() -> None:
    t, emojis = normalize("폼 미쳤다 ㅋㅋㅋㅋㅋ 🔥🔥  오늘")
    assert t == "폼 미쳤다 ㅋㅋ 오늘"
    assert emojis


def test_normalize_truncates_200() -> None:
    assert len(normalize("가" * 500)[0]) == 200


def test_ngrams_and_core() -> None:
    g = ngrams("폼 미쳤다 ㅋㅋ 오늘 완전 찢었음")
    assert "폼미쳤다" in g and "찢었음" in g and "ㅋㅋ" not in g
    assert core("폼 미쳤다!! ㅋㅋㅋ") == "폼미쳤다"


def test_confidence_v2_formula() -> None:
    bd = confidence_v2(1.0, 1.0, 0.5, False)
    assert bd.value == round(0.4 + 0.3 + 0.1 + 0.1, 2) and bd.to_record()["evidence"] == 0.5
    assert confidence_v2(0.0, 0.0, 0.0, True).value == 0.0
    assert resolve_score([0.85, 0.5], 2) == 0.675 and resolve_score([], 0) == 0.0
    assert resolve_score([0.9], 2) == 0.45  # 둘 중 하나만 해결


def test_mood_picks_first_valid() -> None:
    assert _mood("감탄|칭찬|농담") == "감탄"
    assert _mood("놀람", "칭찬") == "칭찬"
    assert _mood(None) == "중립"


def test_render_keeps_json_braces() -> None:
    p = render(
        "translate_v2",
        src_group_labels="20대",
        src_group_style="s",
        tgt_group_labels="50대+",
        tgt_group_style="t",
        slot_plan="- [폼 미쳤다] 뜻: 실력이 최고조 | 50대+ 표현 후보: 물이 올랐다",
        evidence="(없음)",
        examples="(없음)",
        chips="(미지정)",
        text="폼 미쳤다",
        foreign_hint="{}",
    )
    assert '{"phrase": "..."' in p and "[입력]\n폼 미쳤다" in p and "{text}" not in p and "{slot_plan}" not in p


def test_prod_requires_strong_jwt_secret() -> None:
    import pytest

    from app.settings import Settings

    with pytest.raises(ValueError):
        Settings(APP_ENV="prod", JWT_SECRET="dev-insecure-change-me")
    assert Settings(APP_ENV="prod", JWT_SECRET="x" * 40).APP_ENV == "prod"
