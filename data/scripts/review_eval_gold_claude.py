"""평가 세트 gold 재검토 — 말뭉치 표본(eval_set_v2_corpus.jsonl)의 gold_terms는 표본을 뽑을 때의 탐지기 출력이라
오탐('광주에 가보지 않은' → '가보자고')이 정답으로 들어 있다(순환 지표).
호스트 Claude CLI가 문장마다 '실제로 Slang으로 쓰인 표현'을
다시 고른다 (ADR-009, 사용자 지시: 약점 모두 해결).

출력: 같은 행 + gold_terms(재검토) + gold_terms_auto(원래 값) + gold_note. 원본 파일은 바꾸지 않는다.
사용 (리포 루트, 호스트): uv run --with "psycopg[binary]" python data/scripts/review_eval_gold_claude.py \
        --in data/eval/eval_set_v2_corpus.jsonl --out data/eval/eval_set_v2_corpus_reviewed.jsonl
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
from claude_bridge import LEAN_FLAGS  # noqa: E402

SYSTEM = """당신은 한국어 세대·인터넷 언어 평가 세트의 라벨 검수자입니다.
항목마다 문장(text)과 자동 탐지된 후보(auto)를 봅니다.
문장에서 실제로 신조어·유행어·줄임말·은어·밈·업계 말(표준어가 아닌 집단 말)로 쓰인 표현만 gold로 고르세요.
- auto 후보가 문장에서 일반 단어로 쓰였거나(예: '가보지 않은'을 '가보자고'로 탐지)
  다른 낱말의 일부면 빼세요.
- auto에 없더라도 문장에 분명한 은어·줄임말이 있으면 문장에 쓰인 꼴(기본형 가능)로 더하세요.
  욕설·비속어 단독은 넣지 않습니다.
- 없으면 [].
{"items":[{"idx":0,"gold":["..."],"note":"10자 이내"}]} JSON 한 덩어리로만 답하세요. 모든 idx에 답하세요."""


def review(rows: list[dict[str, Any]], model: str, timeout: int) -> dict[int, dict[str, Any]]:
    items = [{"idx": i, "text": r["text"], "auto": r.get("gold_terms") or []} for i, r in enumerate(rows)]
    cmd = ["claude", "-p", "--output-format", "json", "--model", model, *LEAN_FLAGS, "--system-prompt", SYSTEM]
    r = subprocess.run(
        cmd, input=json.dumps({"items": items}, ensure_ascii=False), capture_output=True, text=True,
        timeout=timeout, cwd="/tmp",
    )  # fmt: skip
    env = json.loads(r.stdout)
    if env.get("is_error"):
        raise SystemExit(f"claude 오류: {str(env.get('result'))[:200]}")
    text = str(env.get("result") or "")
    data = json.loads(text[text.find("{") : text.rfind("}") + 1])
    return {int(x["idx"]): x for x in data.get("items") or [] if isinstance(x, dict) and "idx" in x}


def merge(rows: list[dict[str, Any]], got: dict[int, dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for i, r in enumerate(rows):
        g = got.get(i)
        gold = [str(x).strip() for x in (g or {}).get("gold") or [] if str(x).strip()] if g else r.get("gold_terms")
        out.append(
            {
                **r,
                "gold_terms": gold or [],
                "gold_terms_auto": r.get("gold_terms") or [],
                "gold_note": str((g or {}).get("note") or ("미검토" if g is None else ""))[:20],
            }
        )
    return out


def exclude_policy_terms(rows: list[dict[str, Any]], verdicts: Path | None = None) -> list[dict[str, Any]]:
    """멸칭·비하어는 정책상 사전에 올리지 않는다(ADR-008 BLOCKLIST, 감사 slur/derogatory) → gold에서 빼고 따로 둔다."""
    from draft_senses_claude import BLOCKLIST

    banned: set[str] = set()
    if verdicts is not None and verdicts.exists():
        for line in verdicts.read_text(encoding="utf-8").splitlines():
            v = json.loads(line) if line.strip() else {}
            if v.get("category") in ("slur", "derogatory"):
                banned.add("".join(str(v.get("surface", "")).split()))
    out = []
    for r in rows:
        keep, drop = [], []
        for g in r.get("gold_terms") or []:
            k = "".join(g.split())
            (drop if k in banned or any(b in k for b in BLOCKLIST) else keep).append(g)
        out.append({**r, "gold_terms": keep, "gold_excluded_policy": drop})
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--in", dest="src", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--model", default="sonnet")
    ap.add_argument("--batch", type=int, default=30)
    ap.add_argument("--timeout", type=int, default=300)
    ap.add_argument("--filter-only", action="store_true", help="--out 파일에 정책 필터만 다시 적용 (Claude 호출 없음)")
    args = ap.parse_args()
    verdicts = Path(__file__).resolve().parents[2] / "data" / "raw" / "lexicon_audit_verdicts.jsonl"
    if args.filter_only:
        rows = [json.loads(x) for x in Path(args.out).read_text(encoding="utf-8").splitlines() if x.strip()]
        rows = exclude_policy_terms(rows, verdicts)
        Path(args.out).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
        print(json.dumps({"rows": len(rows), "excluded": sum(len(r["gold_excluded_policy"]) for r in rows)}))
        return 0
    rows = [json.loads(x) for x in Path(args.src).read_text(encoding="utf-8").splitlines() if x.strip()]
    got: dict[int, dict[str, Any]] = {}
    for a in range(0, len(rows), args.batch):
        part = review(rows[a : a + args.batch], args.model, args.timeout)
        got.update({a + k: v for k, v in part.items()})
    merged = exclude_policy_terms(merge(rows, got), verdicts)
    Path(args.out).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in merged), encoding="utf-8")
    changed = sum(sorted(r["gold_terms"]) != sorted(r["gold_terms_auto"]) for r in merged)  # 재검토로 바뀐 문장 수
    print(json.dumps({"rows": len(merged), "reviewed": len(got), "changed": changed}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
