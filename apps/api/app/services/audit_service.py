"""시드 뜻 감사 (10주차 테스트 보고서 TC-INT-HAL-003 대응).

사전 항목은 사람이 쓴 데이터라 조회 때는 검증 없이 그대로 보여 준다(사전 히트 = LLM 0회, 수 ms). 그래서 시드에 틀린 뜻이
들어가면 그대로 사실처럼 보인다. 이 감사는 시드를 바꾼 뒤·배포 전에 한 번 돌려 "표현·조직 맥락과 맞지 않는 뜻"을 LLM이
걸러 senses.audit='implausible'로 표시한다. 표시된 뜻은 조회(sense_service·prefix 검색)와 퀴즈 풀(quiz_service)에서
빠지므로 틀린 뜻이 사용자에게 가지 않는다. 판정은 보수적이다: 자리표시자·무관한 뜻·명백한 오류만 implausible,
은어·비유·줄임말·조직 특유의 쓰임은 ok. 결과는 senses.audit_reason에 한 줄로 남는다.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import text as sql
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.llm import LLM, LLMError
from app.services import group_service

log = logging.getLogger("alss.audit")
BATCH = 12
NAME = "seed_audit"

ROWS_SQL = sql(
    """
    SELECT s.id, t.surface, g.label, s.meaning, s.nuance, s.audit,
           COALESCE((SELECT string_agg(x.text, ' / ' ORDER BY x.id) FROM examples x WHERE x.sense_id = s.id), '')
             AS examples
    FROM senses s
    JOIN slang_terms t ON t.id = s.term_id
    JOIN groups g ON g.id = s.group_id
    WHERE t.status IN ('seed', 'verified') AND t.lang = 'ko'
      AND g.code = ANY(CAST(:codes AS text[]))
      AND (CAST(:force AS boolean) OR s.audit = '')
    ORDER BY s.id
    LIMIT :limit
    """
)
APPLY_SQL = sql("UPDATE senses SET audit = :v, audit_reason = :r WHERE id = :id")
UNFLAG_SQL = sql("UPDATE senses SET audit = '', audit_reason = '' WHERE audit = 'implausible'")

PROMPT = """당신은 조직 은어 사전의 감수자입니다.
아래 항목마다 **뜻 칸의 문장 자체**가 그 표현의 뜻으로 맞는지 판정하세요. 어감·예문은 참고일 뿐이며,
어감·예문이 타당하더라도 뜻 칸이 아래에 해당하면 implausible 입니다.
- implausible: 뜻 칸이 자리표시자·시험용 문구·무의미한 글자("틀린 뜻", "TODO", "테스트", 숫자만 등)이거나,
  표현과 무관한 내용이거나, 명백히 틀린 설명일 때
- ok: 뜻 칸이 은어·비유·줄임말·조직 특유의 쓰임으로 조금이라도 그럴듯할 때
모든 항목의 id를 빠짐없이, 항목에 적힌 id 숫자 그대로 돌려주세요.
JSON만 출력: {{"verdicts":[{{"id":<id 숫자>,"verdict":"ok","reason":"한 줄"}}]}} (verdict는 ok 또는 implausible)

항목:
{items}"""


@dataclass
class AuditSummary:
    checked: int = 0
    ok: int = 0
    flagged: int = 0
    errors: int = 0  # LLM 호출 실패로 못 본 항목
    unjudged: int = 0  # 응답에 id가 빠진 항목 — ok로 간주하지 않고 미판정('')으로 둔다
    flagged_items: list[dict[str, Any]] = field(default_factory=list)


def _item_line(n: int, r: Any) -> str:
    ex = (r["examples"] or "")[:160]
    head = f'{n}. id={r["id"]} · 표현 "{r["surface"]}" · 조직 {r["label"]} · 뜻 "{r["meaning"]}"'
    return f'{head} · 어감 "{r["nuance"] or ""}" · 예문 "{ex}"'


async def _judge(llm: LLM, rows: list[Any]) -> dict[int, tuple[str, str]]:
    prompt = PROMPT.format(items="\n".join(_item_line(i + 1, r) for i, r in enumerate(rows)))
    raw = await llm.complete_json(prompt, name=NAME, timeout=120, temperature=0.0, max_tokens=1500)
    out: dict[int, tuple[str, str]] = {}
    for v in raw.get("verdicts") or []:
        try:
            sid = int(v.get("id"))
        except (TypeError, ValueError):
            continue
        verdict = "implausible" if str(v.get("verdict", "")).lower().startswith("implaus") else "ok"
        out[sid] = (verdict, str(v.get("reason") or "")[:200])
    return out


async def run(
    db: AsyncSession,
    llm: LLM,
    *,
    codes: list[str] | None = None,
    limit: int = 0,
    force: bool = False,
    dry_run: bool = False,
) -> AuditSummary:
    """조직 사전(seed·verified, 한국어) 뜻을 BATCH개씩 LLM에 물어 implausible을 표시한다.
    force=False면 아직 판정하지 않은 뜻만 본다."""
    groups = await group_service.by_code(db)
    codes = codes or [c for c, g in groups.items() if g.axis == "org"]
    rows = list((await db.execute(ROWS_SQL, {"codes": codes, "force": force, "limit": limit or 1_000_000})).mappings())
    summary = AuditSummary()
    for i in range(0, len(rows), BATCH):
        batch = rows[i : i + BATCH]
        try:
            verdicts = await _judge(llm, batch)
        except (LLMError, ValueError, TypeError) as e:
            summary.errors += len(batch)
            log.warning(json.dumps({"event": NAME, "ok": False, "reason": type(e).__name__}))
            continue
        for r in batch:
            got = verdicts.get(int(r["id"]))
            if got is None:
                summary.unjudged += 1
                continue
            verdict, reason = got
            summary.checked += 1
            if verdict == "implausible":
                summary.flagged += 1
                summary.flagged_items.append(
                    {
                        "id": int(r["id"]),
                        "surface": r["surface"],
                        "group": r["label"],
                        "meaning": r["meaning"],
                        "reason": reason,
                    }
                )
            else:
                summary.ok += 1
            if not dry_run:
                await db.execute(APPLY_SQL, {"v": verdict, "r": reason, "id": int(r["id"])})
    if not dry_run:
        await db.commit()
    return summary


async def unflag(db: AsyncSession) -> int:
    """implausible 표시를 모두 되돌린다(감사 재실행 전·오판 복구용)."""
    res: Any = await db.execute(UNFLAG_SQL)
    await db.commit()
    return int(res.rowcount or 0)
