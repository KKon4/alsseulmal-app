"""렉시콘 잡음 정리 — 표현마다 Claude CLI(호스트)가 '탐지 사전에 둘 말인가'를 판정한다 (ADR-009 4장, 사용자 지시:
잡음 모두 해결).

문제: 채굴·참고 사전 자동 승격으로 들어온 표현 중 일반어(슈퍼스타·토너먼트)·고유명사·브랜드·정당(스파오·국힘)·쓰레기
(必要韓紙·너겟)와, 표준어인 변이형('뒈지다'의 '뒤지다' → '쓰레기통 뒤짐'을 욕으로 탐지)이 번역 탐지를 흐린다.

판정(항목마다): verdict keep|deprecate, category, bad_variants(표준어이거나 이 표현의 꼴이 아닌 변이형), reason.
적용: deprecate → slang_terms.status='deprecated'(탐지 인덱스에서 빠짐) + 같은 표면형 term_candidates →
rejected(채굴 승격이 되살리지 않게).
      bad_variants → variants 에서 뺀다. 시드·사용자 저장 표현은 상태를 바꾸지 않는다(변이형 정리만).
      평가 v2 손 라벨(eval_set_v2.jsonl)의 gold 표현은 지우지 않는다(보고만).
보류(팀장 지시 2026-10-17, '쩔수'·'답이 없다' 오탐): fragment·standard_word 판정이라도 말뭉치 빈도
≥ HOLD_MIN_FREQ 이거나 Claude 초안 확신도 ≥ HOLD_MIN_CONF 이면 폐기하지 않고 원장에 held 로만 남긴다.
      초안이 is_slang=false 라고 명시한 표현은 보류하지 않는다(HOLD_VETO_NOT_SLANG) — 일반어는 흔해서 빈도가 높다.
      이미 폐기된 것은 --rehold-dry-run 으로 목록을 보고 --rehold 로 되살린다.
되돌리기: 모든 변경은 원장(data/raw/lexicon_audit_ledger.jsonl)에 이전 값과 함께 남고 `--restore` 로 되돌린다.
판정 캐시: data/raw/lexicon_audit_verdicts.jsonl — 같은 표현을 두 번 묻지 않는다(--dry-run 결과를 --apply 가 재사용).
한도 보호: stream-json 의 rate_limit_event(5시간 사용률)가 --max-util 을 넘으면 멈춘다 (앱 번역·사람 세션과 같은 구독).

사용 (리포 루트, 호스트에서):
  uv run --with "psycopg[binary]" python data/scripts/audit_lexicon_claude.py --lang ko --dry-run
  uv run --with "psycopg[binary]" python data/scripts/audit_lexicon_claude.py --lang ko --apply
  uv run --with "psycopg[binary]" python data/scripts/audit_lexicon_claude.py --rehold-dry-run
  uv run --with "psycopg[binary]" python data/scripts/audit_lexicon_claude.py --rehold
  uv run --with "psycopg[binary]" python data/scripts/audit_lexicon_claude.py --deprecate --lang all \
        --surface 생선 --reason 팀장
  uv run --with "psycopg[binary]" python data/scripts/audit_lexicon_claude.py --restore
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from claude_bridge import LEAN_FLAGS  # 같은 폴더 (스크립트로 실행하면 sys.path[0])

ROOT = Path(__file__).resolve().parents[2]
DB_URL = os.environ.get("ALSS_DB_URL", "postgresql://alss:change-me@localhost:5432/alsseulmal")
VERDICTS = ROOT / "data" / "raw" / "lexicon_audit_verdicts.jsonl"
LEDGER = ROOT / "data" / "raw" / "lexicon_audit_ledger.jsonl"
GOLD_SET = ROOT / "data" / "eval" / "eval_set_v2.jsonl"  # 손 라벨 (말뭉치 세트 gold는 태거 출력이라 쓰지 않음)
CATEGORIES = (
    "slang", "ambiguous_slang", "junk", "proper_noun", "brand", "standard_word", "fragment", "slur", "derogatory",
    "not_this_language",
)  # fmt: skip
PROTECTED_STATUS = ("seed",)
PROTECTED_SOURCE = ("seed", "user_saved")
# 보류: 이 범주의 폐기 판정은 실제로 쓰이는 말이라는 근거(빈도·초안 확신도)가 있으면 적용하지 않는다
HOLDABLE = ("fragment", "standard_word")
HOLD_MIN_FREQ = 20  # slang_terms.freq — 말뭉치에서 탐지된 수
HOLD_MIN_CONF = 0.7  # term_candidates.draft.confidence — Claude 뜻 초안의 은어 확신도
HOLD_VETO_NOT_SLANG = True  # 초안이 is_slang=false 면 빈도·확신도로 보류하지 않는다 (--no-slang-veto 로 끔)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE = re.compile(r"(?<!\d)(?:\+?82[-\s]?)?0\d{1,2}[-\s.]?\d{3,4}[-\s.]?\d{4}(?!\d)")

SYSTEM = """당신은 한국어 세대·조직·인터넷 언어 '탐지 사전'의 감수자입니다. 이 사전은 번역 앱이 사용자 문장에서
은어·신조어를 찾는 데 씁니다.
표현이 사전에 있으면, 사용자 문장에 그 글자(와 변이형·활용형)가 나올 때마다 '이 은어다'라고 탐지됩니다.
사용자가 JSON으로 준 항목마다 이 표현을 탐지 사전에 둘지 판정해 {"items":[...]} JSON 한 덩어리로만 답하세요.
설명·머리말 금지.

판정 기준
- keep: 세대·집단·인터넷·업계에서 쓰는 신조어·유행어·줄임말·은어·밈이고, 그 글자가 나오면 대부분 그 뜻으로 쓰인다.
  category "slang". 표준어와 글자가 같아도 은어 쓰임이 흔하고 문맥으로 구별되는 핵심 은어(예: '인정'(동의),
    '찢었다', '터졌다'(웃김/장애))는
  keep + category "ambiguous_slang".
  표준 구·단어를 줄이거나 비튼 말('쩔수'=어쩔 수 없다, '차피'=어차피, '맞말'=맞는 말)은 fragment가 아니라 slang.
  커뮤니티에서 관용구로 굳은 표현('답이 없다', '큰 그림', '그들만의 리그', '보고 있나')은 ambiguous_slang.
- deprecate: 아래 중 하나. category에 이유를 고른다.
  junk(뜻이 깨졌거나 말장난 한자 표기·의미 없는 조각·참고 사전 머리글을 잘못 뽑은 것), proper_noun(실존
    인물·지명·작품·게임·캐릭터 이름),
  brand(회사·상품·서비스·정당·단체 이름과 그 약칭), standard_word(표준어 일반 단어로, 은어 쓰임이 드물거나 표준
    뜻과 같아 탐지하면 대부분 오탐),
  fragment(문장 조각·오타), slur(성별·지역·인종·장애·성적 지향·연령 집단 멸칭), derogatory(실존 인물·정치
    진영·팬덤 비하 별명·조롱어),
  not_this_language(lang과 다른 언어 표현이거나, 영어 lang인데 영어 일반어의 일반 뜻이라 영어 문장에서 탐지하면
    대부분 오탐: free·cat·book 류).
- 확신이 없으면 keep. 뜻풀이(meaning)가 틀린 것은 이 판정의 대상이 아니다(표현 자체가 은어면 keep).
- 근거: freq는 말뭉치에서 탐지된 수, draft_conf는 뜻 초안 때 매긴 은어 확신도(0~1, 없으면 null),
  is_slang은 초안 단계의 은어 판정(null=모름). freq·draft_conf가 높으면 실제로 쓰이는 은어일 가능성이 크니
  fragment·standard_word로 버리기 전에 다시 보라. 다만 표준어 일반 단어는 흔해서 freq가 높을 수 있다.

bad_variants: 주어진 variants 중 지워야 할 것 — 표준어 단어라 그 글자가 나오면 대부분 다른 뜻인 것('뒈지다'의
variant '뒤지다'),
  또는 이 표현의 표기 변이가 아닌 엉뚱한 말. 정상 변이는 남긴다. 없으면 [].

입력 항목: {"idx", "surface", "lang", "variants", "senses":[{"group","meaning"}], "evidence":[실제 사용 문장],
  "freq", "draft_conf", "is_slang"}
출력 항목: {"idx": 0, "verdict": "keep|deprecate", "category": "...", "bad_variants": [], "reason": "20자 이내"}
입력 idx를 그대로 돌려주고, 모든 항목에 답하세요."""

_print_lock = threading.Lock()


def log(**kw: Any) -> None:
    with _print_lock:
        print(json.dumps({"ts": int(time.time()), **kw}, ensure_ascii=False), flush=True)


def nospace(s: str) -> str:
    return re.sub(r"\s+", "", s or "").lower()


def contains_pii(t: str) -> bool:
    return bool(_EMAIL.search(t) or _PHONE.search(t))


def gold_terms(path: Path = GOLD_SET) -> set[str]:
    out: set[str] = set()
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        for g in json.loads(line).get("gold_terms") or []:
            for a in g if isinstance(g, list) else [g]:
                out.add(nospace(str(a)))
    return out


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def append_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with _print_lock, path.open("a", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def clean_verdict(raw: Any, variants: list[str]) -> dict[str, Any] | None:
    """Claude 출력 한 항목 → 정규화한 판정 (모르는 값은 keep 쪽으로)."""
    if not isinstance(raw, dict):
        return None
    verdict = str(raw.get("verdict") or "").strip().lower()
    if verdict not in ("keep", "deprecate"):
        return None
    cat = str(raw.get("category") or "").strip()
    if cat not in CATEGORIES:
        cat = "slang" if verdict == "keep" else "junk"
    if verdict == "keep" and cat not in ("slang", "ambiguous_slang"):
        verdict = "deprecate"  # 범주가 deprecate 사유면 범주를 믿는다
    if verdict == "deprecate" and cat in ("slang", "ambiguous_slang"):
        verdict = "keep"
    vset = {nospace(v): v for v in variants}
    bad = []
    for b in raw.get("bad_variants") or []:
        k = nospace(str(b))
        if k in vset and vset[k] not in bad:
            bad.append(vset[k])
    return {
        "verdict": verdict,
        "category": cat,
        "bad_variants": bad,
        "reason": " ".join(str(raw.get("reason") or "").split())[:60],
    }


def should_hold(category: str, sig: dict[str, Any], *, veto: bool = HOLD_VETO_NOT_SLANG) -> bool:
    """fragment·standard_word 폐기 판정을 보류할까 — 실제로 쓰이는 말이라는 근거가 있으면 (팀장 지시)."""
    if category not in HOLDABLE:
        return False
    if veto and sig.get("is_slang") is False:
        return False  # 초안도 은어가 아니라고 했다 — 빈도는 일반어라서 높을 수 있다
    return int(sig.get("freq") or 0) >= HOLD_MIN_FREQ or float(sig.get("draft_conf") or 0.0) >= HOLD_MIN_CONF


def parse_stream(stdout: str) -> tuple[dict[str, Any] | None, float | None, str]:
    """stream-json 출력 → (JSON 결과, 5시간 사용률, 오류)."""
    util: float | None = None
    result: str | None = None
    err = ""
    for line in stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            d = json.loads(line)
        except json.JSONDecodeError:
            continue
        if d.get("type") == "rate_limit_event":
            info = d.get("rate_limit_info") or {}
            w = ((info.get("unifiedWindows") or {}).get("five_hour") or {}).get("utilization")
            if isinstance(w, int | float):
                util = float(w)
        elif d.get("type") == "result":
            if d.get("is_error"):
                err = str(d.get("result") or "error")[:200]
            result = str(d.get("result") or "")
    if result is None:
        return None, util, err or "no_result"
    a, b = result.find("{"), result.rfind("}")
    if a < 0 or b <= a:
        return None, util, err or "no_json"
    try:
        data = json.loads(result[a : b + 1])
    except json.JSONDecodeError:
        return None, util, "bad_json"
    return (data if isinstance(data, dict) else None), util, err


def call_claude(
    items: list[dict[str, Any]], model: str, timeout: int
) -> tuple[dict[str, Any] | None, float | None, str]:
    cmd = ["claude", "-p", "--output-format", "stream-json", "--verbose", "--model", model, *LEAN_FLAGS]
    cmd += ["--system-prompt", SYSTEM]
    try:
        r = subprocess.run(
            cmd, input=json.dumps({"items": items}, ensure_ascii=False), capture_output=True, text=True,
            timeout=timeout, cwd="/tmp",
        )  # fmt: skip
    except subprocess.TimeoutExpired:
        return None, None, "timeout"
    return parse_stream(r.stdout)


TERMS_SQL = """
SELECT t.id, t.surface, t.lang, t.status, t.source, coalesce(t.variants, '{}')
FROM slang_terms t
WHERE t.status <> 'deprecated' AND (%(lang)s = 'all' OR t.lang = %(lang)s)
ORDER BY CASE t.source WHEN 'gloss' THEN 0 WHEN 'corpus' THEN 1 WHEN 'namuwiki' THEN 2 ELSE 3 END, t.id
"""
SENSES_SQL = """
SELECT s.term_id, g.code, s.meaning FROM senses s JOIN groups g ON g.id = s.group_id
WHERE s.term_id = ANY(%(ids)s) ORDER BY s.id
"""
EVIDENCE_SQL = """
SELECT x.term_id, x.text FROM (
  SELECT s.term_id, cs.text, row_number() OVER (PARTITION BY s.term_id ORDER BY se.weight DESC, cs.id) AS rn
  FROM senses s JOIN sense_evidence se ON se.sense_id = s.id JOIN corpus_sents cs ON cs.id = se.sent_id
  WHERE s.term_id = ANY(%(ids)s)
) x WHERE x.rn <= 3
"""
# 보류 근거: 말뭉치 빈도 + 같은 표면형 후보의 Claude 초안 (온전한 초안 = is_slang true, raw 만 = 초안이 거절)
SIGNALS_SQL = """
SELECT t.id, t.freq,
  max(CASE WHEN jsonb_typeof(c.draft->'confidence') = 'number' THEN (c.draft->>'confidence')::float END),
  coalesce(bool_or(c.draft ? 'confidence'), false),
  coalesce(bool_or(c.draft->'raw'->>'is_slang' = 'false'), false)
FROM slang_terms t
LEFT JOIN term_candidates c
  ON c.draft IS NOT NULL
 AND lower(regexp_replace(c.surface, '\\s', '', 'g')) = lower(regexp_replace(t.surface, '\\s', '', 'g'))
WHERE t.id = ANY(%(ids)s)
GROUP BY t.id, t.freq
"""


def term_signals(conn: Any, ids: Iterable[int]) -> dict[int, dict[str, Any]]:
    """term_id → {freq, draft_conf, is_slang}.

    is_slang: 온전한 초안이 있으면 True, 초안이 거절만 했으면 False, 초안이 없으면 None.
    """
    ids = list(ids)
    if not ids:
        return {}
    out: dict[int, dict[str, Any]] = {}
    for tid, freq, conf, drafted, said_not in conn.execute(SIGNALS_SQL, {"ids": ids}).fetchall():
        out[tid] = {
            "freq": int(freq or 0),
            "draft_conf": None if conf is None else round(float(conf), 2),
            "is_slang": True if drafted else (False if said_not else None),
        }
    return out


def load_terms(conn: Any, lang: str, limit: int, done: set[int]) -> list[dict[str, Any]]:
    rows = [r for r in conn.execute(TERMS_SQL, {"lang": lang}).fetchall() if r[0] not in done][: limit or None]
    ids = [r[0] for r in rows]
    senses: dict[int, list[dict[str, str]]] = {}
    ev: dict[int, list[str]] = {}
    sig = term_signals(conn, ids)
    if ids:
        for tid, code, meaning in conn.execute(SENSES_SQL, {"ids": ids}).fetchall():
            senses.setdefault(tid, []).append({"group": code, "meaning": (meaning or "")[:80]})
        for tid, text in conn.execute(EVIDENCE_SQL, {"ids": ids}).fetchall():
            if text and not contains_pii(text):
                ev.setdefault(tid, []).append(" ".join(text.split())[:120])
    return [
        {
            "id": tid,
            "surface": surface,
            "lang": tlang,
            "status": status,
            "source": source,
            "variants": list(variants)[:8],
            "senses": senses.get(tid, [])[:3],
            "evidence": ev.get(tid, []),
            **sig.get(tid, {"freq": 0, "draft_conf": None, "is_slang": None}),
        }
        for tid, surface, tlang, status, source, variants in rows
    ]


def judge(terms: list[dict[str, Any]], args: argparse.Namespace) -> None:
    """판정만 (DB 안 바꿈). 결과는 VERDICTS 에 쌓인다."""
    batches = [terms[i : i + args.batch] for i in range(0, len(terms), args.batch)]
    state = {"stop": False, "done": 0, "util": None}
    fields = ("surface", "lang", "variants", "senses", "evidence", "freq", "draft_conf", "is_slang")

    def run(batch: list[dict[str, Any]]) -> None:
        if state["stop"]:
            return
        items = [{k: t.get(k) for k in fields} | {"idx": i} for i, t in enumerate(batch)]
        data, util, err = call_claude(items, args.model, args.timeout)
        if util is not None:
            state["util"] = util
            if util >= args.max_util:
                state["stop"] = True
                log(event="stop", reason="rate_limit_utilization", util=util)
        if data is None:
            log(event="batch", ok=False, error=err, n=len(batch))
            return
        by_idx = {x.get("idx"): x for x in data.get("items") or [] if isinstance(x, dict)}
        rows = []
        for i, t in enumerate(batch):
            v = clean_verdict(by_idx.get(i), t["variants"])
            if v is not None:
                rows.append({"id": t["id"], "surface": t["surface"], "lang": t["lang"], **v, "model": args.model})
        append_jsonl(VERDICTS, rows)
        state["done"] += len(rows)
        dep = sum(r["verdict"] == "deprecate" for r in rows)
        log(event="batch", ok=True, n=len(batch), judged=len(rows), deprecate=dep, util=util, total=state["done"])

    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        list(ex.map(run, batches))
    log(event="judged", total=state["done"], util=state["util"], stopped=state["stop"])


def apply(
    conn: Any, verdicts: list[dict[str, Any]], gold: set[str], *, veto: bool = HOLD_VETO_NOT_SLANG
) -> dict[str, int]:
    """판정 → DB. 원장에 이전 값을 남긴다. 이미 원장에 있는 id는 건너뛴다(보류한 것도).

    표현 하나씩 커밋한다 — 채굴 루프·태거가 같은 행(freq·usage)을 계속 고치므로 큰 트랜잭션은 교착에 걸린다.
    교착이면 그 표현만 몇 번 다시 한다.
    """
    applied = {r["id"] for r in read_jsonl(LEDGER) if not r.get("restored")}
    stats = {
        "deprecated": 0,
        "held": 0,
        "variants_cleaned": 0,
        "protected_gold": 0,
        "protected_seed": 0,
        "skipped": 0,
        "failed": 0,
    }
    latest = {v["id"]: v for v in verdicts}  # 같은 id가 여러 번이면 마지막 판정
    for tid, v in latest.items():
        if tid in applied:
            stats["skipped"] += 1
            continue
        for attempt in range(4):
            try:
                entry = _apply_one(conn, tid, v, gold, stats, veto=veto)
                conn.commit()
                break
            except Exception as e:  # noqa: BLE001 — 교착·직렬화 실패는 다시, 그 밖은 기록하고 넘어간다
                conn.rollback()
                if "deadlock" not in str(e).lower() or attempt == 3:
                    stats["failed"] += 1
                    log(event="apply_failed", id=tid, error=type(e).__name__)
                    entry = None
                    break
                time.sleep(0.2 * (attempt + 1))
        if entry is not None:
            append_jsonl(LEDGER, [entry])  # 커밋한 것만 원장에
    return stats


def _apply_one(
    conn: Any, tid: int, v: dict[str, Any], gold: set[str], stats: dict[str, int], *, veto: bool = HOLD_VETO_NOT_SLANG
) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT surface, status, source, coalesce(variants, '{}') FROM slang_terms WHERE id = %s FOR UPDATE", (tid,)
    ).fetchone()
    if row is None:
        return None
    surface, status, source, variants = row
    new_status = status
    sig: dict[str, Any] | None = None
    if v["verdict"] == "deprecate":
        if status in PROTECTED_STATUS or source in PROTECTED_SOURCE:
            stats["protected_seed"] += 1
        elif nospace(surface) in gold:
            stats["protected_gold"] += 1
        else:
            s = term_signals(conn, [tid]).get(tid, {})
            if should_hold(v["category"], s, veto=veto):
                sig = s  # 보류 — 상태·후보는 그대로, 원장에 범주와 근거만
                stats["held"] += 1
            else:
                new_status = "deprecated"
    # 시드·사용자 저장 표현의 변이형은 사람이 고른 것 — 건드리지 않는다. 평가 gold 와 같은 변이형도 남긴다
    protected = status in PROTECTED_STATUS or source in PROTECTED_SOURCE
    bad = set() if protected else {nospace(b) for b in v.get("bad_variants") or []} - gold
    new_variants = [x for x in variants if nospace(x) not in bad]
    changed = new_status != status or new_variants != list(variants)
    if not changed and sig is None:
        return None
    if changed:
        conn.execute("UPDATE slang_terms SET status = %s, variants = %s WHERE id = %s", (new_status, new_variants, tid))
    cand_ids: list[int] = []
    if new_status == "deprecated":
        stats["deprecated"] += 1
        cand_ids = [
            r[0]
            for r in conn.execute(
                "UPDATE term_candidates SET status = 'rejected', reason = %s "
                "WHERE lower(regexp_replace(surface, '\\s', '', 'g')) = %s AND status <> 'rejected' RETURNING id",
                (f"audit:{v['category']}", nospace(surface)),
            ).fetchall()
        ]
    if new_variants != list(variants):
        stats["variants_cleaned"] += 1
    entry = {
        "id": tid,
        "surface": surface,
        "old_status": status,
        "new_status": new_status,
        "old_variants": list(variants),
        "new_variants": new_variants,
        "candidates_rejected": cand_ids,
        "category": v["category"],
        "reason": v.get("reason", ""),
        "ts": int(time.time()),
    }
    if sig is not None:
        entry |= {"held": True, "signals": sig}
    return entry


def restore(conn: Any, only: Callable[[dict[str, Any]], bool] | None = None, *, reason: str = "audit:restored") -> int:
    """원장대로 되돌린다. only 가 있으면 그 조건에 맞는 줄만 (예: 시드 변이형만).

    바뀐 칸만 되돌리고, 후보는 아직 rejected 인 것만 되살린다 — 사람이 먼저 손본 것(reason)을 덮지 않게.
    """
    rows = [r for r in read_jsonl(LEDGER) if not r.get("restored") and (only is None or only(r))]
    for r in rows:
        if r["old_status"] != r["new_status"]:
            conn.execute("UPDATE slang_terms SET status = %s WHERE id = %s", (r["old_status"], r["id"]))
        if r["old_variants"] != r["new_variants"]:
            conn.execute("UPDATE slang_terms SET variants = %s WHERE id = %s", (r["old_variants"], r["id"]))
        if r.get("candidates_rejected"):
            conn.execute(
                "UPDATE term_candidates SET status = 'promoted', reason = %s "
                "WHERE id = ANY(%s) AND status = 'rejected'",
                (reason, r["candidates_rejected"]),
            )
    conn.commit()
    if rows:
        all_rows = read_jsonl(LEDGER)
        picked = [not r.get("restored") and (only is None or only(r)) for r in all_rows]
        LEDGER.write_text(
            "".join(
                json.dumps({**r, "restored": True} if p else r, ensure_ascii=False) + "\n"
                for r, p in zip(all_rows, picked, strict=True)
            ),
            encoding="utf-8",
        )
    return len(rows)


def rehold_targets(conn: Any, *, veto: bool = HOLD_VETO_NOT_SLANG) -> list[dict[str, Any]]:
    """이미 폐기한 fragment·standard_word 중 지금 보류 기준에 드는 원장 줄 (+ 근거·현재 상태)."""
    rows = [
        r
        for r in read_jsonl(LEDGER)
        if not r.get("restored")
        and not r.get("held")
        and r.get("new_status") == "deprecated"
        and r.get("category") in HOLDABLE
    ]
    sig = term_signals(conn, {r["id"] for r in rows})
    now = dict(conn.execute("SELECT id, status FROM slang_terms WHERE id = ANY(%s)", (list(sig),)).fetchall())
    return [
        {**r, "signals": sig[r["id"]], "status_now": now.get(r["id"])}
        for r in rows
        if r["id"] in sig and should_hold(r["category"], sig[r["id"]], veto=veto)
    ]


def rehold(conn: Any, gold: set[str], *, veto: bool = HOLD_VETO_NOT_SLANG) -> dict[str, int]:
    """rehold_targets 를 되살리고(후보 reason=audit:held) 같은 판정을 다시 적용해 원장에 held 로 남긴다."""
    targets = rehold_targets(conn, veto=veto)
    ids = {r["id"] for r in targets}
    n = restore(
        conn,
        lambda r: r["id"] in ids and not r.get("held") and r.get("new_status") == "deprecated",
        reason="audit:held",
    )
    cached = {v["id"]: v for v in read_jsonl(VERDICTS) if v["id"] in ids}
    verdicts = [
        cached.get(r["id"])
        or {"id": r["id"], "verdict": "deprecate", "category": r["category"], "bad_variants": [], "reason": ""}
        for r in targets
    ]
    return {"restored": n, **apply(conn, verdicts, gold, veto=veto)}


MANUAL_CATEGORY = "manual"  # 사람이 고른 폐기 — HOLDABLE 이 아니라 --rehold 가 되살리지 않는다


def deprecate_by_hand(conn: Any, surfaces: list[str], *, lang: str = "all", reason: str = "") -> list[dict[str, Any]]:
    """사람(팀장)이 고른 표면형을 폐기: deprecated + 같은 표면형 후보 rejected(승격 루프가 되살리지 않게).

    원장에 category=manual 로 남겨 --restore 로 되돌릴 수 있다. 보류(held) 줄은 그대로 둬 --apply 도 다시 보지 않는다.
    시드·사용자 저장 표현은 건드리지 않는다. 표현 하나씩 커밋 (채굴 루프와 교착 방지).
    """
    rows = conn.execute(
        "SELECT id FROM slang_terms WHERE surface = ANY(%s) AND status <> 'deprecated' "
        "AND (%s = 'all' OR lang = %s) ORDER BY id",
        (surfaces, lang, lang),
    ).fetchall()
    done: list[dict[str, Any]] = []
    for (tid,) in rows:
        for attempt in range(4):
            try:
                surface, status, source, variants = conn.execute(
                    "SELECT surface, status, source, coalesce(variants, '{}') FROM slang_terms "
                    "WHERE id = %s FOR UPDATE",
                    (tid,),
                ).fetchone()
                if status in PROTECTED_STATUS or source in PROTECTED_SOURCE:
                    conn.rollback()
                    log(event="manual_skip_protected", id=tid, surface=surface)
                    break
                conn.execute("UPDATE slang_terms SET status = 'deprecated' WHERE id = %s", (tid,))
                cand_ids = [
                    r[0]
                    for r in conn.execute(
                        "UPDATE term_candidates SET status = 'rejected', reason = %s "
                        "WHERE lower(regexp_replace(surface, '\\s', '', 'g')) = %s AND status <> 'rejected' "
                        "RETURNING id",
                        (f"audit:{MANUAL_CATEGORY}", nospace(surface)),
                    ).fetchall()
                ]
                conn.commit()
                entry = {
                    "id": tid,
                    "surface": surface,
                    "old_status": status,
                    "new_status": "deprecated",
                    "old_variants": list(variants),
                    "new_variants": list(variants),
                    "candidates_rejected": cand_ids,
                    "category": MANUAL_CATEGORY,
                    "reason": reason[:60],
                    "ts": int(time.time()),
                }
                append_jsonl(LEDGER, [entry])
                done.append(entry)
                break
            except Exception as e:  # noqa: BLE001 — 교착이면 다시
                conn.rollback()
                if "deadlock" not in str(e).lower() or attempt == 3:
                    log(event="manual_failed", id=tid, error=type(e).__name__)
                    break
                time.sleep(0.2 * (attempt + 1))
    return done


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--lang", default="ko", help="ko | en | all")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--batch", type=int, default=40)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--model", default="sonnet")
    ap.add_argument("--timeout", type=int, default=240)
    ap.add_argument("--max-util", type=float, default=0.8, help="5시간 사용률이 이 이상이면 멈춤")
    ap.add_argument("--no-slang-veto", action="store_true", help="보류 때 초안 is_slang=false 도 빈도·확신도로 보류")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="판정만 (캐시에 쌓음)")
    mode.add_argument("--apply", action="store_true", help="판정(없으면 묻고) → DB 적용")
    mode.add_argument("--restore", action="store_true", help="원장대로 되돌리기")
    mode.add_argument("--restore-protected", action="store_true", help="시드·사용자 저장 표현에 한 변경만 되돌리기")
    mode.add_argument("--rehold-dry-run", action="store_true", help="이미 폐기한 것 중 보류 기준에 드는 목록")
    mode.add_argument("--rehold", action="store_true", help="그 목록을 되살리고 원장에 held 로 남기기")
    mode.add_argument("--deprecate", action="store_true", help="--surface 로 준 표현을 사람 판단으로 폐기")
    mode.add_argument("--report", action="store_true", help="판정 캐시 요약")
    ap.add_argument("--surface", action="append", default=[], help="--deprecate 대상 표면형 (여러 번)")
    ap.add_argument("--reason", default="", help="--deprecate 사유 (원장에 남음)")
    args = ap.parse_args(argv)
    veto = not args.no_slang_veto

    import psycopg  # 호스트에서 uv run --with "psycopg[binary]"

    with psycopg.connect(DB_URL, autocommit=False) as conn:
        if args.restore:
            log(event="restored", n=restore(conn))
            return 0
        if args.restore_protected:
            log(event="restored", n=restore(conn, lambda r: r.get("old_status") in PROTECTED_STATUS))
            return 0
        if args.rehold_dry_run:
            for r in rehold_targets(conn, veto=veto):
                keys = ("id", "surface", "category", "status_now", "signals")
                print(json.dumps({k: r.get(k) for k in keys}, ensure_ascii=False))
            return 0
        if args.rehold:
            log(event="reheld", **rehold(conn, gold_terms(), veto=veto))
            return 0
        if args.deprecate:
            done = deprecate_by_hand(conn, args.surface, lang=args.lang, reason=args.reason)
            log(event="manual_deprecated", n=len(done), surfaces=[d["surface"] for d in done])
            return 0
        cached = read_jsonl(VERDICTS)
        if args.report:
            from collections import Counter

            c = Counter((v["lang"], v["verdict"], v["category"]) for v in cached)
            for k, n in sorted(c.items(), key=lambda x: -x[1]):
                print(n, *k)
            print(sum(1 for r in read_jsonl(LEDGER) if r.get("held") and not r.get("restored")), "held (ledger)")
            return 0
        done = {v["id"] for v in cached}
        terms = load_terms(conn, args.lang, args.limit, done)
        log(event="start", todo=len(terms), cached=len(done), lang=args.lang, model=args.model)
        if terms:
            judge(terms, args)
        if args.apply:
            gold = gold_terms()
            wanted = {
                r[0]
                for r in conn.execute(
                    "SELECT id FROM slang_terms WHERE %(lang)s = 'all' OR lang = %(lang)s", {"lang": args.lang}
                )
            }
            verdicts = [v for v in read_jsonl(VERDICTS) if v["id"] in wanted]
            log(event="applied", **apply(conn, verdicts, gold, veto=veto))
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).parent))
    raise SystemExit(main())
