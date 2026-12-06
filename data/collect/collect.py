"""말뭉치·렉시콘 수집 CLI (ADR-008 3장). apps/api 에서: uv run python ../../data/collect/collect.py <명령>

sources                       출처 표(enabled·문서·문장·후보 수·텍스트 바이트)
run <code|all> [--max-docs N] [--max-minutes M] [--since-id X] [--reset-cursor]
                              collect_state 에서 이어서 수집. all = DB enabled ∩ COLLECT_ENABLED_SOURCES(있으면)
status                        출처별 행 수·커서·docs/시간
size                          corpus_docs+corpus_sents 바이트 vs CORPUS_MAX_GB
purge <code> --yes            그 출처의 docs/sents/(그 출처 gloss만 가진) 후보 삭제 + 상태 초기화
enable <code> | disable <code> corpus_sources.enabled 토글 (DC처럼 기본 꺼진 출처를 사람이 켤 때)
"""

from __future__ import annotations

import argparse
import dataclasses
import fcntl
import json
import logging
import os
import sys
import time
from typing import Any

import _paths  # noqa: F401
from sqlalchemy import Engine, delete, func, select, text, update

from app.models import CollectState, CorpusDoc, CorpusSent, CorpusSource, TermCandidate
from app.settings import get_settings
from collect import adapters
from collect.base import (
    RunLimits,
    Sink,
    corpus_bytes,
    get_sync_engine,
    load_state,
    run_collector,
    setup_logging,
    upsert_sources,
)
from collect.registry import BY_CODE, SOURCES, get

log = logging.getLogger("collect.cli")
LOCK_DIR = "/tmp/alsm_collect"


def _fmt_bytes(n: int | float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.1f}{unit}"
        n /= 1024
    return f"{n:.2f}TB"


def _counts(engine: Engine) -> dict[str, dict[str, Any]]:
    with engine.connect() as c:
        src = {r.id: r for r in c.execute(select(CorpusSource))}
        docs = dict(c.execute(select(CorpusDoc.source_id, func.count()).group_by(CorpusDoc.source_id)).all())
        tbytes = dict(
            c.execute(
                select(CorpusDoc.source_id, func.sum(func.octet_length(CorpusDoc.text))).group_by(CorpusDoc.source_id)
            ).all()
        )
        sents = dict(c.execute(select(CorpusSent.source_id, func.count()).group_by(CorpusSent.source_id)).all())
        cands = dict(
            c.execute(
                text(
                    "SELECT g->>'source' AS src, count(DISTINCT tc.id) FROM term_candidates tc, "
                    "jsonb_array_elements(tc.glosses) g GROUP BY 1"
                )
            ).all()
        )
        states = {r.source_code: r for r in c.execute(select(CollectState))}
    out = {}
    for sid, r in src.items():
        st = states.get(r.code)
        out[r.code] = {
            "enabled": r.enabled,
            "kind": r.kind,
            "docs": int(docs.get(sid, 0)),
            "sents": int(sents.get(sid, 0)),
            "text_bytes": int(tbytes.get(sid) or 0),
            "cands": int(cands.get(_gloss_source(r.code), 0)),
            "cursor": dict(st.cursor) if st else {},
            "stats": dict(st.stats) if st else {},
            "updated_at": st.updated_at.isoformat(timespec="minutes") if st else "",
        }
    return out


def _gloss_source(code: str) -> str:
    """glosses[].source 이름 — namuwiki_2021도 'namuwiki'로 적는다."""
    return "namuwiki" if code.startswith("namuwiki") else code


def cmd_sources(engine: Engine, _a: argparse.Namespace) -> None:
    upsert_sources(engine)
    rows = _counts(engine)
    print(f"{'code':<22}{'on':<4}{'kind':<8}{'docs':>10}{'sents':>10}{'cands':>8}{'text':>9}  requires")
    for code, r in rows.items():
        src = BY_CODE.get(code)
        req = ""
        if src and src.requires:
            missing = [k for k in src.requires if not getattr(get_settings(), k, "")]
            req = ("MISSING " + ",".join(missing)) if missing else "ok"
        print(
            f"{code:<22}{'Y' if r['enabled'] else '-':<4}{r['kind']:<8}{r['docs']:>10}{r['sents']:>10}{r['cands']:>8}"
            f"{_fmt_bytes(r['text_bytes']):>9}  {req}"
        )
    print(f"\ncorpus tables: {_fmt_bytes(corpus_bytes(engine))} / cap {get_settings().CORPUS_MAX_GB} GB")


def cmd_status(engine: Engine, _a: argparse.Namespace) -> None:
    rows = _counts(engine)
    for code, r in rows.items():
        if not r["stats"] and not r["docs"]:
            continue
        st = r["stats"]
        el = max(1, int(st.get("elapsed_s", 0) or 0))
        per_h = (st.get("docs_inserted", 0) + st.get("cands_upserted", 0)) / el * 3600 if st else 0
        print(
            f"{code:<22} docs={r['docs']:<9} sents={r['sents']:<9} cands={r['cands']:<7} "
            f"text={_fmt_bytes(r['text_bytes']):<9} "
            f"rate={per_h:,.0f}/h last={r['updated_at']} cursor={json.dumps(r['cursor'], ensure_ascii=False)[:120]}"
        )
    print(f"\ncorpus tables: {_fmt_bytes(corpus_bytes(engine))} / cap {get_settings().CORPUS_MAX_GB} GB")


def cmd_size(engine: Engine, _a: argparse.Namespace) -> None:
    used = corpus_bytes(engine)
    cap = get_settings().CORPUS_MAX_GB * (1 << 30)
    print(
        json.dumps(
            {
                "used_bytes": used,
                "used_gb": round(used / (1 << 30), 3),
                "cap_gb": get_settings().CORPUS_MAX_GB,
                "pct": round(used / cap * 100, 1),
            }
        )
    )


def _resolve_codes(engine: Engine, arg: str) -> list[str]:
    if arg != "all":
        return [c.strip() for c in arg.split(",") if c.strip()]
    env = [c.strip() for c in get_settings().COLLECT_ENABLED_SOURCES.split(",") if c.strip()]
    with engine.connect() as c:
        enabled = [
            r.code
            for r in c.execute(
                select(CorpusSource.code).where(CorpusSource.enabled.is_(True)).order_by(CorpusSource.id)
            )
        ]
    codes = [c for c in enabled if c in BY_CODE]
    if env:
        codes = [c for c in codes if c in env]
    return codes


def run_one(engine: Engine, code: str, a: argparse.Namespace) -> dict[str, Any]:
    src = get(code)
    state_key = code
    if getattr(a, "fill_glosses", False):
        if src.adapter != "namuwiki":
            log.error(json.dumps({"event": "fill_glosses_unsupported", "source": code}))
            return {"source": code, "stopped_by": "unsupported"}
        src = dataclasses.replace(src, config={**src.config, "fill_glosses": True})
        state_key = f"{code}:fill"
    st = get_settings()
    missing = [k for k in src.requires if not getattr(st, k, "")]
    if missing:
        log.error(json.dumps({"event": "skip_missing_settings", "source": code, "missing": missing}))
        return {"source": code, "stopped_by": "missing_settings"}
    os.makedirs(LOCK_DIR, exist_ok=True)
    lock = open(os.path.join(LOCK_DIR, f"{state_key}.lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        log.error(json.dumps({"event": "already_running", "source": code}))
        return {"source": code, "stopped_by": "already_running"}
    try:
        row = engine.connect().execute(select(CorpusSource.id).where(CorpusSource.code == code)).scalar()
        cursor, _stats = load_state(engine, state_key)
        if a.reset_cursor or state_key != code:  # fill 모드는 매번 처음부터(대상 목록이 바뀐다)
            cursor = {}
        if a.reset_cursor:
            cursor = {}
        if a.since_id:
            if src.config.get("site") == "clien":
                cursor["next_id"] = int(a.since_id)
            elif src.kind == "crawl":
                cursor["page"] = int(a.since_id)
            else:
                cursor["shard"] = int(a.since_id)
        if cursor.get("done") and not a.reset_cursor and src.kind in ("dataset", "dump"):
            log.info(json.dumps({"event": "already_done", "source": code, "hint": "--reset-cursor 로 다시"}))
            return {"source": code, "stopped_by": "already_done"}
        cursor.pop("done", None)
        log.info(json.dumps({"event": "start", "source": code, "cursor": cursor}, ensure_ascii=False))
        collector = adapters.make(src, cursor)
        sink = Sink(engine, int(row), state_key, cursor=cursor)
        t0 = time.monotonic()
        res = run_collector(collector, sink, RunLimits(max_docs=a.max_docs, max_minutes=a.max_minutes))
        el = time.monotonic() - t0
        out = {"source": code, "stopped_by": res.stopped_by, "minutes": round(el / 60, 1), **res.stats}
        out["docs_per_min"] = round(res.stats.get("docs_inserted", 0) / max(el, 1) * 60, 1)
        log.info(json.dumps({"event": "end", **out}, ensure_ascii=False))
        return out
    finally:
        fcntl.flock(lock, fcntl.LOCK_UN)
        lock.close()


def cmd_run(engine: Engine, a: argparse.Namespace) -> None:
    upsert_sources(engine)
    codes = _resolve_codes(engine, a.source)
    if not codes:
        print("실행할 출처가 없습니다 (enabled 확인: collect.py sources)")
        return
    results = [run_one(engine, c, a) for c in codes]
    for r in results:
        print(json.dumps(r, ensure_ascii=False))
    if any(r["stopped_by"] == "size_cap" for r in results):
        sys.exit(3)


def cmd_purge(engine: Engine, a: argparse.Namespace) -> None:
    if not a.yes:
        print(f"'{a.source}' 출처의 문서·문장·후보 gloss를 지웁니다. 확인하려면 --yes")
        sys.exit(2)
    gsrc = _gloss_source(a.source)
    with engine.begin() as c:
        sid = c.execute(select(CorpusSource.id).where(CorpusSource.code == a.source)).scalar()
        n_docs = n_sents = 0
        if sid is not None:
            n_sents = c.execute(delete(CorpusSent).where(CorpusSent.source_id == sid)).rowcount
            n_docs = c.execute(delete(CorpusDoc).where(CorpusDoc.source_id == sid)).rowcount
        # 후보: 이 출처 gloss 제거, gloss가 비고 아직 사람·채굴이 손대지 않은(new) 후보는 삭제
        c.execute(
            text(
                "UPDATE term_candidates SET glosses = COALESCE((SELECT jsonb_agg(g) "
                "FROM jsonb_array_elements(glosses) g WHERE g->>'source' <> CAST(:s AS text)), '[]'::jsonb) "
                "WHERE glosses @> jsonb_build_array(jsonb_build_object('source', CAST(:s AS text)))"
            ),
            {"s": gsrc},
        )
        n_cands = c.execute(
            delete(TermCandidate).where(
                func.jsonb_array_length(TermCandidate.glosses) == 0,
                TermCandidate.status == "new",
                TermCandidate.freq == 0,
            )
        ).rowcount
        c.execute(delete(CollectState).where(CollectState.source_code == a.source))
    print(json.dumps({"purged": a.source, "docs": n_docs, "sents": n_sents, "candidates_removed": n_cands}))


def cmd_toggle(engine: Engine, a: argparse.Namespace, on: bool) -> None:
    upsert_sources(engine)
    with engine.begin() as c:
        n = c.execute(update(CorpusSource).where(CorpusSource.code == a.source).values(enabled=on)).rowcount
    print(json.dumps({"source": a.source, "enabled": on, "updated": n}))


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("sources")
    sub.add_parser("status")
    sub.add_parser("size")
    r = sub.add_parser("run")
    r.add_argument("source", help="출처 code, 쉼표 목록, 또는 all")
    r.add_argument("--max-docs", type=int, default=None)
    r.add_argument("--max-minutes", type=float, default=None)
    r.add_argument("--since-id", default=None, help="clien: 이 글 id부터 내려감 / 목록형: 페이지 / 데이터셋: 샤드")
    r.add_argument("--reset-cursor", action="store_true")
    r.add_argument(
        "--fill-glosses",
        action="store_true",
        help="namuwiki*: 필터 없이 제목이 기존 후보·사전 표면형과 같은 문서로 glosses 채움 (상태 키 <code>:fill)",
    )
    pu = sub.add_parser("purge")
    pu.add_argument("source")
    pu.add_argument("--yes", action="store_true")
    for name in ("enable", "disable"):
        sub.add_parser(name).add_argument("source")
    a = p.parse_args(argv)
    setup_logging()
    engine = get_sync_engine()
    try:
        if a.cmd == "sources":
            cmd_sources(engine, a)
        elif a.cmd == "status":
            cmd_status(engine, a)
        elif a.cmd == "size":
            cmd_size(engine, a)
        elif a.cmd == "run":
            cmd_run(engine, a)
        elif a.cmd == "purge":
            cmd_purge(engine, a)
        elif a.cmd in ("enable", "disable"):
            cmd_toggle(engine, a, a.cmd == "enable")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
    _ = SOURCES
