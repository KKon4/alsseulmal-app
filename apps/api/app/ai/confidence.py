"""확신도 v2 (ADR-008 ⑦) = CONF2_W_RESOLVE·해결 + CONF2_W_VERIFY·검증 + CONF2_W_EVIDENCE·증거 + CONF2_W_GLOSS·(1−gloss).

- 해결(resolve): 탐지 span 중 sense를 고른 비율 × sense 점수 평균 (span이 없으면 0)
- 검증(verify): app/ai/verify 점수 0~1 (템플릿 치환은 검증을 따로 안 하므로 1.0)
- 증거(evidence): 상대 집단 예문·말뭉치 최고 유사도 — CONF_COS_FLOOR 보정 뒤 (ADR-001)
수치는 평가로 보정한다. v1 공식(0.5·dict + 0.3·cos + 0.2·gloss)은 제거.
"""

from dataclasses import asdict, dataclass

from app.settings import get_settings


@dataclass
class Breakdown:
    resolve: float
    verify: float
    evidence: float
    gloss: bool
    value: float = 0.0

    def to_record(self) -> dict:
        return {k: (round(v, 3) if isinstance(v, float) else v) for k, v in asdict(self).items()}


def resolve_score(span_scores: list[float], n_spans: int) -> float:
    """해결된 span들의 sense 점수 합 / 탐지 span 수."""
    if n_spans <= 0:
        return 0.0
    return max(0.0, min(1.0, sum(span_scores) / n_spans))


def corrected_cos(cos: float) -> float:
    floor = get_settings().CONF_COS_FLOOR
    if floor > 0:  # e5처럼 무관한 문장도 코사인이 높은 임베딩 보정
        cos = (cos - floor) / (1 - floor)
    return max(0.0, min(1.0, cos))


def confidence_v2(resolve: float, verify: float, evidence: float, gloss: bool) -> Breakdown:
    s = get_settings()
    v = (
        s.CONF2_W_RESOLVE * max(0.0, min(1.0, resolve))
        + s.CONF2_W_VERIFY * max(0.0, min(1.0, verify))
        + s.CONF2_W_EVIDENCE * max(0.0, min(1.0, evidence))
        + s.CONF2_W_GLOSS * (0.0 if gloss else 1.0)
    )
    return Breakdown(resolve, verify, evidence, gloss, round(max(0.0, min(1.0, v)), 2))
