"""후보 → 뜻 초안을 호스트의 Claude CLI(`claude -p`)로 (사용자 지시: 로컬 Ollama 대신 Claude로).

컨테이너가 아니라 **호스트**에서 돈다(claude 로그인이 호스트에 있다). DB는 compose가 연 localhost:5432.
한 번에 --batch 개 후보를 묶어 JSON으로 묻고, 결과를 term_candidates.draft 에
mining_service.clean_draft 와 같은 규약으로 쓴다 (status drafted|rejected, draft 키: meaning register polarity
variants lemma pos nuance origin era group_hint example_sents confidence evidence_used + equivalents, model).
승격(promote_terms.py)은 그대로 쓴다.

동시 작업자가 같은 후보를 집지 않게 status='drafting'으로 먼저 표시(FOR UPDATE SKIP LOCKED)하고,
30분 넘게 drafting이면 new로 되돌린다 (--reset-drafting 이면 시작할 때 전부).

사용 (리포 루트, 호스트에서):
  uv run --with "psycopg[binary]" python data/scripts/draft_senses_claude.py --limit 2000 --batch 25 --workers 4
  환경: ALSS_DB_URL (기본 postgresql://alss:change-me@localhost:5432/alsseulmal)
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
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import psycopg
from claude_bridge import LEAN_FLAGS  # 같은 폴더 (스크립트로 실행하면 sys.path[0])
from psycopg.types.json import Jsonb

DB_URL = os.environ.get("ALSS_DB_URL", "postgresql://alss:change-me@localhost:5432/alsseulmal")
REGISTERS = ("감탄", "칭찬", "농담", "거절", "불만", "중립", "비하", "친근", "자조")
POS_TAGS = ("명사", "동사", "형용사", "부사", "감탄사", "구")
# apps/api/app/services/mining_service.py BLOCKLIST 와 같은 목록 (멸칭·혐오 — 사전에 올리지 않는다)
BLOCKLIST = frozenset(
    (
        "틀딱 틀딱충 급식충 한남 한남충 김치녀 맘충 꼰대충 보슬아치 짱깨 짱께 쪽바리 쪽발이 똥남아 흑형 깜둥이 병신 애자 느금마 "
        "니애미 창녀 창놈 걸레 보전깨 자박꼼 메갈 메갈리아 일베충 똥꼬충 게이새끼 레즈년 장애년 홍어 전라디언 개독 좆선족 "
        "조선족새끼 외노자 흉자 삼일한 재기해 운지 노무 조센징 조센 센징 짱개 퀴벌레 좌빨 우좀 문재앙 찢재명 찢틀러 롤대남 "
        "개딸 보빨 애미뒤진 애미애비 틀튜브 똥꼬 번퀴 착짱죽짱 개슬람 노괴 문신충 문파 우유통"
    ).split()
)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE = re.compile(r"(?<!\d)(?:\+?82[-\s]?)?0\d{1,2}[-\s.]?\d{3,4}[-\s.]?\d{4}(?!\d)")
GLOSS_SOURCES = {
    "namuwiki": "나무위키",
    "namuwiki_2021": "나무위키(2021)",
    "wiktionary_ko": "위키낱말사전",
    "wiktionary_en": "Wiktionary",
    "urimalsaem": "우리말샘",
}

SYSTEM = """당신은 한국어 세대·조직·인터넷 언어 사전 편찬자입니다. 사용자가 JSON으로 준 표현 목록 각각의 뜻을 참고 사전 발췌와 실제 사용 문장으로 판단해
{"items":[...]} JSON 한 덩어리로만 답합니다. 설명·머리말 금지. 입력 idx를 그대로 돌려주세요.

항목마다 채울 필드와 규칙
1. is_slang: 세대·집단·인터넷에서 주로 쓰는 신조어·유행어·줄임말·은어·밈·업계 말이면 true.
   false: 실존 인물 이름·별명(정치인·연예인·선수), 지명·회사·게임·상품·작품 이름, 표준어 일반 명사(편의점·도시락처럼 참고 사전에 속된 뜻이 있어도
   실제 문장에서 표준 뜻으로 쓰이면 false), 순수 욕설, 문장 조각·오타. 이때 reject_reason에 이유 한 줄.
2. is_slur: 성별·지역·인종·장애·성적 지향·연령 집단 멸칭이면 true (뜻은 적지 않음).
   is_derogatory: 특정 실존 인물(정치인·연예인 등)이나 정치 진영·팬덤을 비하하는 별명·조롱어(예: 특정 대통령 비하 별명, '-충' 류 집단 비하)면 true.
   이런 표현은 사전에 올리지 않으므로 뜻을 길게 쓸 필요 없다.
3. meaning: 40자 이내 표준어 뜻풀이 한 문장. 참고 사전 발췌를 우선하되 실제 문장과 어긋나면 문장을 따른다. 영어 표현(lang en)의 meaning은 한국어로.
4. register: 감탄|칭찬|농담|거절|불만|중립|비하|친근|자조 중 하나. polarity: -1|0|1.
5. variants: 실제 문장에 보이는 표기 변이·활용형 최대 5개(없으면 []). lemma: 기본형(용언은 '-다'). pos: 명사|동사|형용사|부사|감탄사|구.
6. nuance: 60자 이내 어감·쓰는 상황. origin: 80자 이내 유래(모르면 ""). era: '2023~' 꼴 또는 "".
7. group_hint: gen10|gen20|gen30|gen40|gen50|org_dev|org_sales|org_plan|org_new|lang_en_genz|lang_ja 중 주로 쓰는 집단 하나, 확신 없으면 "".
   영어 Slang은 lang_en_genz.
8. example_sents: 뜻을 잘 보여 주는 실제 사용 문장의 색인(0부터) 최대 3개. 문장을 새로 만들지 말 것.
9. confidence 0~1: 사전 발췌와 문장이 맞으면 높게(0.8+), 문장만 있고 뜻이 불확실하면 0.5 이하.
10. equivalents: 선택. 다른 집단이 같은 상황에서 실제로 쓰는 한 마디를 알면 {"gen50": ["물이 올랐네"], "lang_en_genz": ["he's cooking"]}처럼.
    뜻풀이가 아니라 그 집단이 내뱉는 말만. 모르면 {}.

출력 형식 (항목마다):
{"idx": 0, "is_slang": true, "is_slur": false, "is_derogatory": false, "meaning": "", "register": "중립", "polarity": 0, "variants": [], "lemma": "", "pos": "명사",
 "nuance": "", "origin": "", "era": "", "group_hint": "", "example_sents": [], "confidence": 0.5, "reject_reason": "", "equivalents": {}}"""

_print_lock = threading.Lock()


def log(**kw: Any) -> None:
    with _print_lock:
        print(json.dumps({"ts": int(time.time()), **kw}, ensure_ascii=False), flush=True)


def nospace(s: str) -> str:
    return re.sub(r"\s+", "", s)


def contains_pii(t: str) -> bool:
    return bool(_EMAIL.search(t) or _PHONE.search(t))


def trim_glosses(glosses: list[dict[str, Any]], limit: int = 500) -> list[str]:
    out: list[str] = []
    used = 0
    # strong 등급·참고 사전 순으로
    order = sorted(glosses, key=lambda g: (g.get("match") == "weak", str(g.get("source", ""))))
    for g in order:
        txt = " ".join(str(g.get("gloss", "")).split())
        if not txt:
            continue
        src = GLOSS_SOURCES.get(str(g.get("source", "")), str(g.get("source", "")))
        line = f"[{src}] {txt}"[: max(40, limit - used)]
        out.append(line)
        used += len(line)
        if used >= limit:
            break
    return out


def clean_draft(
    raw: dict[str, Any], n_evidence: int, groups: set[str], surface: str
) -> tuple[dict[str, Any] | None, str]:
    """mining_service.clean_draft 와 같은 규약 (+ equivalents)."""
    if not isinstance(raw, dict):
        return None, "not_object"
    if any(b in nospace(surface) for b in BLOCKLIST):
        return None, "blocklist"
    if raw.get("is_slur") is True:
        return None, "slur"
    if raw.get("is_derogatory") is True:  # 인물·진영 비하 별명은 번역 사전에 올리지 않는다
        return None, "derogatory"
    if raw.get("is_slang") is False:
        why = " ".join(str(raw.get("reject_reason") or "").split())[:120]
        return None, f"not_slang:{why}" if why else "not_slang"
    meaning = " ".join(str(raw.get("meaning") or "").split())
    if len(meaning) < 2:
        return None, "no_meaning"
    if any(b in nospace(meaning) for b in BLOCKLIST):
        return None, "blocklist_meaning"
    register = str(raw.get("register") or "중립").strip()
    if register not in REGISTERS:
        register = "중립"
    try:
        polarity = max(-1, min(1, int(raw.get("polarity") or 0)))
    except (TypeError, ValueError):
        polarity = 0
    pos = str(raw.get("pos") or "").strip()
    if pos not in POS_TAGS:
        pos = "구" if " " in surface.strip() else "명사"
    variants: list[str] = []
    for v in raw.get("variants") or [] if isinstance(raw.get("variants"), list) else []:
        vs = " ".join(str(v).split())
        if 1 <= len(vs) <= 40 and nospace(vs).lower() != nospace(surface).lower() and vs not in variants:
            variants.append(vs)
    try:
        conf = max(0.0, min(1.0, float(raw.get("confidence", 0.5))))
    except (TypeError, ValueError):
        conf = 0.5
    gh = str(raw.get("group_hint") or "").strip()
    if gh not in groups:
        gh = ""
    idxs: list[int] = []
    for x in raw.get("example_sents") or []:
        try:
            i = int(x)
        except (TypeError, ValueError):
            continue
        if 0 <= i < n_evidence and i not in idxs:
            idxs.append(i)
    eqs: dict[str, list[str]] = {}
    if isinstance(raw.get("equivalents"), dict):
        for g, ps in raw["equivalents"].items():
            if g in groups and isinstance(ps, list):
                clean = [" ".join(str(p).split())[:60] for p in ps if str(p).strip()][:3]
                if clean:
                    eqs[g] = clean
    lemma = " ".join(str(raw.get("lemma") or surface).split())[:120]
    return {
        "meaning": meaning[:60],
        "register": register,
        "polarity": polarity,
        "variants": variants[:8],
        "lemma": lemma or surface,
        "pos": pos,
        "nuance": " ".join(str(raw.get("nuance") or "").split())[:80],
        "origin": " ".join(str(raw.get("origin") or "").split())[:120],
        "era": " ".join(str(raw.get("era") or "").split())[:24],
        "group_hint": gh,
        "example_sents": idxs[:3],
        "confidence": round(conf, 3),
        "equivalents": eqs,
        "model": "claude-cli",
    }, ""


def call_claude(payload: dict[str, Any], model: str, timeout: int) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    # 가벼운 호출(ADR-009): 사용자 설정·MCP 서버를 싣지 않는다 — 안 그러면 MCP 도구 정의만 수십만 토큰이 매번 붙는다
    cmd = ["claude", "-p", "--output-format", "json", "--model", model, *LEAN_FLAGS, "--system-prompt", SYSTEM]
    user = json.dumps(payload, ensure_ascii=False)
    try:
        r = subprocess.run(cmd, input=user, capture_output=True, text=True, timeout=timeout, cwd="/tmp")
    except subprocess.TimeoutExpired:
        return None, {"error": "timeout"}
    if r.returncode != 0:
        return None, {"error": f"exit {r.returncode}", "stderr": r.stderr[-300:]}
    try:
        env = json.loads(r.stdout)
    except json.JSONDecodeError:
        return None, {"error": "bad_envelope", "stdout": r.stdout[-300:]}
    meta = {
        "cost_usd": env.get("total_cost_usd"),
        "ms": env.get("duration_api_ms"),
        "in": (env.get("usage") or {}).get("input_tokens"),
        "cache_read": (env.get("usage") or {}).get("cache_read_input_tokens"),
        "cache_create": (env.get("usage") or {}).get("cache_creation_input_tokens"),
        "out": (env.get("usage") or {}).get("output_tokens"),
    }
    text = env.get("result") or ""
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        a, b = text.find("{"), text.rfind("}")
        if a < 0 or b <= a:
            return None, {**meta, "error": "no_json", "result": text[:300]}
        try:
            data = json.loads(text[a : b + 1])
        except json.JSONDecodeError:
            return None, {**meta, "error": "bad_json", "result": text[:300]}
    return data if isinstance(data, dict) else None, meta


CLAIM_SQL = """
UPDATE term_candidates SET status = 'drafting', updated_at = now()
WHERE id IN (SELECT id FROM term_candidates WHERE status = 'new' AND score >= %(min_score)s
             ORDER BY score DESC, id LIMIT %(n)s FOR UPDATE SKIP LOCKED)
RETURNING id, surface, lang, freq, usage, glosses, evidence
"""


def work(worker: int, args: argparse.Namespace, groups: set[str], totals: dict[str, Any]) -> None:
    with psycopg.connect(DB_URL, autocommit=False) as conn:
        while True:
            with totals["lock"]:
                if totals["claimed"] >= args.limit:
                    return
                n = min(args.batch, args.limit - totals["claimed"])
                totals["claimed"] += n
            with conn.cursor() as cur:
                cur.execute(CLAIM_SQL, {"n": n, "min_score": args.min_score})
                rows = cur.fetchall()
            conn.commit()
            if not rows:
                return
            items: list[dict[str, Any]] = []
            evid: dict[int, list[dict[str, Any]]] = {}
            for i, (_cid, surface, lang, freq, usage, glosses, evidence) in enumerate(rows):
                ev = [
                    e
                    for e in (evidence or [])
                    if isinstance(e, dict) and e.get("text") and not contains_pii(str(e["text"]))
                ][:5]
                evid[i] = ev
                items.append(
                    {
                        "idx": i,
                        "surface": surface,
                        "lang": lang or "ko",
                        "freq": freq or 0,
                        "usage": {
                            k: round(float(v), 2)
                            for k, v in sorted((usage or {}).items(), key=lambda kv: -float(kv[1]))[:4]
                        },
                        "glosses": trim_glosses(glosses or []),
                        "evidence": [str(e["text"])[:120] for e in ev],
                    }
                )
            t0 = time.monotonic()
            data, meta = call_claude({"items": items}, args.model, args.timeout)
            out_by_idx: dict[int, dict[str, Any]] = {}
            if data:
                for it in data.get("items") or []:
                    try:
                        out_by_idx[int(it.get("idx"))] = it
                    except (TypeError, ValueError):
                        continue
            drafted = rejected = missing = 0
            with conn.cursor() as cur:
                for i, (cid, surface, *_rest) in enumerate(rows):
                    raw = out_by_idx.get(i)
                    if raw is None:
                        cur.execute("UPDATE term_candidates SET status='new', updated_at=now() WHERE id=%s", (cid,))
                        missing += 1
                        continue
                    draft, reason = clean_draft(raw, len(evid[i]), groups, surface)
                    if draft is None:
                        rejected += 1
                        cur.execute(
                            "UPDATE term_candidates SET status='rejected', reason=%s, draft=%s, updated_at=now() WHERE id=%s",
                            (
                                reason,
                                Jsonb(
                                    {
                                        "raw": {
                                            k: raw.get(k)
                                            for k in (
                                                "is_slang",
                                                "is_slur",
                                                "is_derogatory",
                                                "reject_reason",
                                                "meaning",
                                            )
                                        },
                                        "model": "claude-cli",
                                    }
                                ),
                                cid,
                            ),
                        )
                    else:
                        drafted += 1
                        draft["evidence_used"] = [evid[i][j] for j in draft["example_sents"]]
                        cur.execute(
                            "UPDATE term_candidates SET status='drafted', reason='', draft=%s, updated_at=now() WHERE id=%s",
                            (Jsonb(draft), cid),
                        )
            conn.commit()
            with totals["lock"]:
                totals["drafted"] += drafted
                totals["rejected"] += rejected
                totals["missing"] += missing
                totals["cost"] += float(meta.get("cost_usd") or 0)
                totals["calls"] += 1
            log(
                event="batch", worker=worker, n=len(rows), drafted=drafted, rejected=rejected, missing=missing,
                wall_s=round(time.monotonic() - t0, 1), **{k: v for k, v in meta.items() if k != "stderr"},
                total_drafted=totals["drafted"], total_rejected=totals["rejected"], total_cost=round(totals["cost"], 3),
            )  # fmt: skip
            if (
                meta.get("error")
                and meta["error"] in ("timeout", "exit 1")
                and "Not logged in" in str(meta.get("stderr", ""))
            ):
                log(event="fatal", reason="claude not logged in")
                sys.exit(2)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=2000)
    ap.add_argument("--batch", type=int, default=25)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--model", default="sonnet")
    ap.add_argument("--min-score", type=float, default=0.0)
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument(
        "--reset-drafting", action="store_true", help="다른 드래프터가 없을 때: drafting 전부를 new로 되돌리고 시작"
    )
    args = ap.parse_args()
    with psycopg.connect(DB_URL, autocommit=True) as conn:
        groups = {r[0] for r in conn.execute("SELECT code FROM groups").fetchall()}
        stale = "" if args.reset_drafting else " AND updated_at < now() - interval '30 minutes'"
        n_stale = conn.execute("UPDATE term_candidates SET status='new' WHERE status='drafting'" + stale).rowcount
    totals: dict[str, Any] = {
        "lock": threading.Lock(),
        "claimed": 0,
        "drafted": 0,
        "rejected": 0,
        "missing": 0,
        "cost": 0.0,
        "calls": 0,
    }
    log(event="start", limit=args.limit, batch=args.batch, workers=args.workers, model=args.model, reset_stale=n_stale)
    t0 = time.monotonic()
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        for w in range(args.workers):
            ex.submit(work, w, args, groups, totals)
    log(
        event="done", drafted=totals["drafted"], rejected=totals["rejected"], missing=totals["missing"], calls=totals["calls"],
        cost_usd=round(totals["cost"], 3), minutes=round((time.monotonic() - t0) / 60, 1),
    )  # fmt: skip


if __name__ == "__main__":
    main()
