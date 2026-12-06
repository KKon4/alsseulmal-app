"""MVP2 계측 (ADR-015, 01-analysis.md M-1~M-8): 화면이 보내는 이벤트를 쌓고 지표로 요약한다.

이벤트에는 이름과 개수·코드만 담는다 — 문서 내용·원문·질문은 받지 않는다(허용 목록, 값 길이 제한).
"""

import hashlib
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth_deps import Principal
from app.errors import api_error
from app.models import Event, User
from app.schemas import MetricsOut
from app.services import budget, srs

ALLOWED = {
    "visit",  # 하루 한 번 (props: badge 수, segment, o1 켬 여부)
    "segment_set",
    "sample_open",
    # 서류 넣기 진입 — props.from: button | palette | way | terms | terms-empty | shortcut | deadline | guide
    # (way = 문서 화면의 넣는 방법 버튼, ADR-017 · guide = '서명 전에 볼 것' 시트)
    "doc_add_open",
    "doc_extract",
    "doc_analyzed",  # 서버가 남긴다
    # 서버가 남긴다 — 발췌 번역 (유저테스트 R4, ADR-019). 개수만: lang·n·ok·sample·mismatch·failed·off
    "doc_translated",
    "finding_open",
    "quote_view",  # 원문 대조를 펼쳐 봄
    "fulltext_view",
    "qa_ask",
    "deadline_view",
    "deadline_done",
    "deadline_verify",
    "deadline_snooze",
    "deadline_edit",
    "alert_shown",  # 기기 알림을 띄움
    "alert_action",  # 알림에서 고른 행동 (props.action: open | snooze30 | tomorrow)
    "alert_preview",
    "os_on",
    "pass_view",  # 요금 안내를 봄
    "pass_interest",  # '출시되면 알려 주세요' (props.plan)
    "expert_help",
    "season_add",
    "term_open",  # 서류 용어를 열어 봄 (props: code · from: doc | inline | mine | search | all · mine) — ADR-016
    # 유저테스트(2026-11-28) 개선이 실제로 쓰이는지 본다
    "privacy_open",  # '내 서류는 어떻게 되나요?'
    "how_open",  # '어떻게 찾았나요?'
    "guide_open",  # '서명 전에 볼 것' (props.doc_type)
    "ics_export",  # 캘린더 파일로 내보냄 (props.n)
    "o1_open",  # 옵션 모듈 O1(조직 말 학습) 사용 — 기능 스위치가 켜진 빌드만
    "o1_cta",  # 옵션 모듈 → 서류 넣기 띠 클릭
}
_MAX_KEYS = 12
_MAX_STR = 40


def _clean(props: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in list(props.items())[:_MAX_KEYS]:
        key = str(k)[:24]
        if isinstance(v, bool | int | float) or v is None:
            out[key] = v
        elif isinstance(v, str):
            out[key] = v[:_MAX_STR]
    return out


def anon_key(token: str | None) -> str | None:
    return hashlib.sha256(token.encode()).hexdigest()[:24] if token else None


async def record(
    db: AsyncSession, who: Principal | User | None, name: str, props: dict[str, Any] | None = None
) -> None:
    """이벤트 1건을 세션에 추가한다 (commit 은 호출부)."""
    if name not in ALLOWED:
        raise api_error(400, "VALIDATION_ERROR", "알 수 없는 이벤트예요", "name")
    user = who.user if isinstance(who, Principal) else who
    token = who.trial_token if isinstance(who, Principal) else None
    db.add(
        Event(
            user_id=user.id if user else None,
            anon=None if user else anon_key(token),
            name=name,
            props=_clean(props or {}),
        )
    )


def _rate(a: int, b: int) -> float | None:
    return round(a / b, 3) if b else None


async def metrics(db: AsyncSession, days: int = 30) -> MetricsOut:
    now = datetime.now(UTC)
    since = now - timedelta(days=days)
    rows = (
        await db.execute(
            select(Event.user_id, Event.anon, Event.name, Event.props, Event.created_at).where(
                Event.created_at >= since
            )
        )
    ).all()
    actors: dict[str, set[str]] = {}
    counts: dict[str, int] = {}
    visits: dict[str, list[datetime]] = {}
    badge_users: set[str] = set()
    first: dict[tuple[str, str], datetime] = {}
    plans: dict[str, int] = {}
    actions: dict[str, int] = {}
    for uid, anon, name, props, at in rows:
        who = f"u{uid}" if uid else f"a{anon}"
        actors.setdefault(name, set()).add(who)
        counts[name] = counts.get(name, 0) + 1
        first.setdefault((who, name), at)
        if name == "visit":
            visits.setdefault(who, []).append(at)
            if int((props or {}).get("badge") or 0) > 0:
                badge_users.add(who)
        elif name == "pass_interest":
            plan = str((props or {}).get("plan") or "?")
            plans[plan] = plans.get(plan, 0) + 1
        elif name == "alert_action":
            if (props or {}).get("source") == "preview":
                counts[name] -= 1  # 화면의 미리보기에서 누른 것은 알림 반응이 아니다 (alert_preview 로 따로 센다)
                continue
            act = str((props or {}).get("action") or "?")
            actions[act] = actions.get(act, 0) + 1

    def n(name: str) -> int:
        return len(actors.get(name, set()))

    # 배지를 본 사용자의 7일 재방문: 첫 방문 뒤 1~7일 사이에 다시 온 비율 (첫 방문이 7일보다 전인 사용자만)
    eligible = returned = 0
    for who in badge_users:
        days_seen = sorted({srs.local_day(t) for t in visits.get(who, [])})
        if not days_seen or (srs.local_day(now) - days_seen[0]).days < 7:
            continue
        eligible += 1
        if any(0 < (d - days_seen[0]).days <= 7 for d in days_seen[1:]):
            returned += 1
    # 옵션 모듈(O1)을 쓴 사람 중 그 뒤에 문서를 점검한 비율
    o1_users = actors.get("o1_open", set())
    converted = sum(
        1
        for who in o1_users
        if (who, "doc_analyzed") in first and first[(who, "doc_analyzed")] >= first[(who, "o1_open")]
    )
    seg_count = {"A": 0, "B": 0}
    for (seg,) in (await db.execute(select(User.segment).where(User.segment.in_(("A", "B"))))).all():
        seg_count[seg] += 1
    active = {w for ws in actors.values() for w in ws}
    cost = await budget.used_krw(db)
    return MetricsOut(
        since=since,
        days=days,
        users={"active": len(active), "segment_a": seg_count["A"], "segment_b": seg_count["B"], "o1": len(o1_users)},
        funnel={
            "doc_add_open": counts.get("doc_add_open", 0),
            "doc_analyzed": counts.get("doc_analyzed", 0),
            "finding_open": counts.get("finding_open", 0),
            "quote_view": counts.get("quote_view", 0),
            "alert_shown": counts.get("alert_shown", 0),
            "alert_action": counts.get("alert_action", 0),
            "deadline_done": counts.get("deadline_done", 0),
            "deadline_verify": counts.get("deadline_verify", 0),
            "pass_view": counts.get("pass_view", 0),
            "pass_interest": counts.get("pass_interest", 0),
            **{f"alert_action_{k}": v for k, v in sorted(actions.items())},
            **{f"pass_interest_{k}": v for k, v in sorted(plans.items())},
        },
        rates={
            "alert_response": _rate(counts.get("alert_action", 0), counts.get("alert_shown", 0)),  # M-1 알림 반응률
            "badge_7d_return": _rate(returned, eligible),  # M-2 배지 본 사용자의 7일 재방문
            "doc_to_pass": _rate(n("pass_interest"), n("doc_analyzed")),  # M-3 서류 넣기 → 점검 패스 관심
            "quote_view_per_doc": _rate(
                counts.get("quote_view", 0), counts.get("doc_analyzed", 0)
            ),  # M-4 원문 대조 열람
            "o1_to_doc": _rate(converted, len(o1_users)),  # M-8 옵션 모듈 → 문서 점검 전환 (기준 3%)
            "llm_krw_per_active_user": round(cost / len(active), 1)
            if active
            else None,  # M-8 1인 월 원가 근사(기준 100원)
        },
        notes=[
            "M-4의 '신뢰도 효과'와 M-5 지불의사 금액은 인터뷰 항목이다. "
            "여기서는 원문 대조 열람률과 요금제별 관심 수만 센다.",
            "M-6 범용 AI 대비 위험 발견률은 make eval-docs (data/eval/reports/docs_v1.md).",
            "llm_krw_per_active_user 는 이번 달 LLM 비용 ÷ 기간 내 활성 사용자 — 사용자별 원가의 근사값이다.",
        ],
    )
