"""렉시콘 잡음 정리 스크립트(data/scripts/audit_lexicon_claude.py) — 실제 claude 호출 없음 (ADR-009)."""

import json
import sys
from pathlib import Path

import psycopg
import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "data" / "scripts"))

import audit_lexicon_claude as al  # noqa: E402

from tests.conftest import TEST_URL  # noqa: E402


def test_clean_verdict_normalizes_and_keeps_only_real_variants():
    v = al.clean_verdict(
        {"verdict": "Deprecate", "category": "brand", "bad_variants": ["뒤 지다", "없는말"], "reason": "브랜드"},
        ["뒤지다", "뒈졌다"],
    )
    assert v == {"verdict": "deprecate", "category": "brand", "bad_variants": ["뒤지다"], "reason": "브랜드"}
    # 범주와 판정이 어긋나면 범주를 믿는다
    assert al.clean_verdict({"verdict": "keep", "category": "junk"}, [])["verdict"] == "deprecate"
    assert al.clean_verdict({"verdict": "deprecate", "category": "slang"}, [])["verdict"] == "keep"
    assert al.clean_verdict({"verdict": "maybe"}, []) is None and al.clean_verdict("x", []) is None


def test_parse_stream_reads_result_and_five_hour_utilization():
    lines = [
        {"type": "system", "subtype": "init"},
        {"type": "rate_limit_event", "rate_limit_info": {"unifiedWindows": {"five_hour": {"utilization": 0.42}}}},
        {"type": "result", "subtype": "success", "is_error": False, "result": '```json\n{"items": []}\n```'},
    ]
    data, util, err = al.parse_stream("\n".join(json.dumps(x) for x in lines))
    assert data == {"items": []} and util == 0.42 and err == ""
    data, util, err = al.parse_stream(json.dumps({"type": "result", "is_error": True, "result": "session limit"}))
    assert data is None and "limit" in err


def test_gold_terms_from_hand_labeled_set(tmp_path):
    p = tmp_path / "set.jsonl"
    p.write_text(
        json.dumps({"gold_terms": ["폼 미쳤다", ["알잘딱깔센", "알잘딱"]]}, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    assert al.gold_terms(p) == {"폼미쳤다", "알잘딱깔센", "알잘딱"}


@pytest.fixture
def db_conn(database, monkeypatch, tmp_path):
    monkeypatch.setattr(al, "LEDGER", tmp_path / "ledger.jsonl")
    dsn = TEST_URL.replace("postgresql+psycopg://", "postgresql://")
    with psycopg.connect(dsn, autocommit=False) as conn:
        ids = {}
        for surface, status, source, variants in [
            ("스파오테스트", "ai_candidate", "gloss", []),
            ("뒈지다테스트", "verified", "wiktionary", ["뒤지다", "뒈졌다"]),
            ("시드테스트", "seed", "seed", ["시드변이"]),
            ("골드테스트", "verified", "namuwiki", []),
        ]:
            ids[surface] = conn.execute(
                "INSERT INTO slang_terms (surface, status, source, variants, lang) "
                "VALUES (%s,%s,%s,%s,'ko') RETURNING id",
                (surface, status, source, variants),
            ).fetchone()[0]
        conn.execute(
            "INSERT INTO term_candidates (surface, lang, status, freq) VALUES ('스파오테스트', 'ko', 'promoted', 3)"
        )
        conn.commit()
        yield conn, ids
        conn.execute("DELETE FROM term_candidates WHERE surface LIKE '%%테스트'")
        conn.execute("DELETE FROM slang_terms WHERE surface LIKE '%%테스트'")
        conn.commit()


def test_apply_and_restore_round_trip(db_conn):
    conn, ids = db_conn
    dep = {"verdict": "deprecate", "category": "brand", "bad_variants": [], "reason": ""}
    verdicts = [
        {"id": ids["스파오테스트"], **dep},
        {"id": ids["뒈지다테스트"], "verdict": "keep", "category": "slang", "bad_variants": ["뒤지다"], "reason": ""},
        {"id": ids["시드테스트"], **dep, "bad_variants": ["시드변이"]},  # 시드는 지우지도, 변이형을 고치지도 않는다
        {"id": ids["골드테스트"], **dep},  # 손 라벨 gold 도 지우지 않는다
    ]
    stats = al.apply(conn, verdicts, gold={"골드테스트"})
    assert stats["deprecated"] == 1 and stats["variants_cleaned"] == 1
    assert stats["protected_seed"] == 1 and stats["protected_gold"] == 1

    def term(s):
        return conn.execute("SELECT status, variants FROM slang_terms WHERE surface = %s", (s,)).fetchone()

    assert term("스파오테스트")[0] == "deprecated" and term("뒈지다테스트") == ("verified", ["뒈졌다"])
    assert term("시드테스트") == ("seed", ["시드변이"]) and term("골드테스트")[0] == "verified"
    cand = conn.execute("SELECT status, reason FROM term_candidates WHERE surface = '스파오테스트'").fetchone()
    assert cand == ("rejected", "audit:brand")  # 채굴 승격이 되살리지 않게
    assert al.apply(conn, verdicts, gold={"골드테스트"})["skipped"] == 2  # 이미 원장에 있는 것은 다시 안 함

    assert al.restore(conn) == 2
    assert term("스파오테스트")[0] == "ai_candidate" and term("뒈지다테스트") == ("verified", ["뒤지다", "뒈졌다"])
    assert conn.execute("SELECT status FROM term_candidates WHERE surface = '스파오테스트'").fetchone()[0] == "promoted"


def test_should_hold_needs_usage_signal_and_respects_not_slang_veto():
    strong = {"freq": 4114, "draft_conf": 0.35, "is_slang": None}  # '쩔수': 초안은 낮게 봤지만 말뭉치에 많다
    assert al.should_hold("fragment", strong)
    assert al.should_hold("standard_word", {"freq": 2, "draft_conf": 0.85, "is_slang": True})
    assert not al.should_hold("standard_word", {"freq": 19, "draft_conf": 0.69, "is_slang": True})
    assert not al.should_hold("brand", strong)  # 보류는 fragment·standard_word 만
    # 초안이 은어가 아니라고 한 일반어('쇠고기')는 흔해서 빈도가 높다 → 보류하지 않음 (끌 수 있다)
    plain = {"freq": 82, "draft_conf": None, "is_slang": False}
    assert not al.should_hold("standard_word", plain) and al.should_hold("standard_word", plain, veto=False)


@pytest.fixture
def hold_conn(database, monkeypatch, tmp_path):
    monkeypatch.setattr(al, "LEDGER", tmp_path / "ledger.jsonl")
    monkeypatch.setattr(al, "VERDICTS", tmp_path / "verdicts.jsonl")
    dsn = TEST_URL.replace("postgresql+psycopg://", "postgresql://")
    with psycopg.connect(dsn, autocommit=False) as conn:
        ids = {}
        for surface, freq, draft in [
            ("쩔수테스트", 4114, {"confidence": 0.35, "meaning": "어쩔 수 없다"}),
            ("확신테스트", 3, {"confidence": 0.85, "meaning": "x"}),
            ("일반어테스트", 82, {"raw": {"is_slang": False, "reject_reason": "표준어"}}),
            ("약한테스트", 1, {"confidence": 0.3, "meaning": "x"}),
        ]:
            ids[surface] = conn.execute(
                "INSERT INTO slang_terms (surface, status, source, variants, lang, freq) "
                "VALUES (%s,'ai_candidate','corpus','{}','ko',%s) RETURNING id",
                (surface, freq),
            ).fetchone()[0]
            conn.execute(
                "INSERT INTO term_candidates (surface, lang, status, freq, draft) VALUES (%s, 'ko', 'promoted', 2, %s)",
                (surface, json.dumps(draft, ensure_ascii=False)),
            )
        conn.commit()
        yield conn, ids
        conn.execute("DELETE FROM term_candidates WHERE surface LIKE '%%테스트'")
        conn.execute("DELETE FROM slang_terms WHERE surface LIKE '%%테스트'")
        conn.commit()


def _status(conn, surface):
    t = conn.execute("SELECT status FROM slang_terms WHERE surface = %s", (surface,)).fetchone()[0]
    c = conn.execute("SELECT status, reason FROM term_candidates WHERE surface = %s", (surface,)).fetchone()
    return t, *c


def test_term_signals_reads_corpus_freq_and_draft(hold_conn):
    conn, ids = hold_conn
    sig = al.term_signals(conn, ids.values())
    assert sig[ids["쩔수테스트"]] == {"freq": 4114, "draft_conf": 0.35, "is_slang": True}
    assert sig[ids["일반어테스트"]] == {"freq": 82, "draft_conf": None, "is_slang": False}


def test_apply_holds_fragment_and_standard_word_with_usage_signal(hold_conn):
    conn, ids = hold_conn

    def dep(s, cat):
        return {"id": ids[s], "verdict": "deprecate", "category": cat, "bad_variants": [], "reason": ""}

    verdicts = [
        dep("쩔수테스트", "fragment"),
        dep("확신테스트", "standard_word"),
        dep("일반어테스트", "standard_word"),
        dep("약한테스트", "fragment"),
    ]
    stats = al.apply(conn, verdicts, gold=set())
    assert stats["held"] == 2 and stats["deprecated"] == 2
    # 보류: 상태·후보 그대로, 원장에 범주와 근거만
    assert _status(conn, "쩔수테스트") == ("ai_candidate", "promoted", "")
    assert _status(conn, "확신테스트")[0] == "ai_candidate"
    assert _status(conn, "일반어테스트") == ("deprecated", "rejected", "audit:standard_word")
    assert _status(conn, "약한테스트")[0] == "deprecated"
    held = {r["surface"]: r for r in al.read_jsonl(al.LEDGER) if r.get("held")}
    assert set(held) == {"쩔수테스트", "확신테스트"} and held["쩔수테스트"]["category"] == "fragment"
    assert held["쩔수테스트"]["signals"]["freq"] == 4114
    assert al.apply(conn, verdicts, gold=set())["skipped"] == 4  # 보류한 것도 매시간 다시 보지 않는다


def test_restore_keeps_candidates_a_person_already_revived(hold_conn):
    conn, ids = hold_conn
    v = {"id": ids["약한테스트"], "verdict": "deprecate", "category": "fragment", "bad_variants": [], "reason": ""}
    al.apply(conn, [v], gold=set())
    conn.execute(
        "UPDATE term_candidates SET status = 'promoted', reason = 'restored:lead-review' WHERE surface = '약한테스트'"
    )
    conn.commit()
    assert al.restore(conn) == 1
    assert _status(conn, "약한테스트") == ("ai_candidate", "promoted", "restored:lead-review")


def test_rehold_revives_already_deprecated_terms_that_meet_hold_rule(hold_conn, monkeypatch):
    conn, ids = hold_conn
    verdicts = [
        {"id": ids[s], "verdict": "deprecate", "category": "fragment", "bad_variants": [], "reason": ""}
        for s in ("쩔수테스트", "약한테스트")
    ]
    al.append_jsonl(al.VERDICTS, verdicts)
    with monkeypatch.context() as m:
        m.setattr(al, "should_hold", lambda *a, **k: False)  # 기준이 생기기 전의 폐기를 흉내
        al.apply(conn, verdicts, gold=set())
    assert _status(conn, "쩔수테스트")[0] == "deprecated"

    targets = al.rehold_targets(conn)
    assert [t["surface"] for t in targets] == ["쩔수테스트"] and targets[0]["status_now"] == "deprecated"
    stats = al.rehold(conn, gold=set())
    assert stats["restored"] == 1 and stats["held"] == 1
    assert _status(conn, "쩔수테스트") == ("ai_candidate", "promoted", "audit:held")
    assert _status(conn, "약한테스트")[0] == "deprecated"  # 근거 없는 것은 그대로
    assert al.rehold_targets(conn) == [] and al.apply(conn, verdicts, gold=set())["skipped"] == 2


def test_deprecate_by_hand_rejects_candidates_and_survives_rehold(hold_conn):
    conn, ids = hold_conn
    v = {"id": ids["쩔수테스트"], "verdict": "deprecate", "category": "fragment", "bad_variants": [], "reason": ""}
    assert al.apply(conn, [v], gold=set())["held"] == 1
    done = al.deprecate_by_hand(conn, ["쩔수테스트", "없는말테스트"], reason="팀장")
    assert [d["surface"] for d in done] == ["쩔수테스트"] and done[0]["category"] == al.MANUAL_CATEGORY
    assert _status(conn, "쩔수테스트") == ("deprecated", "rejected", "audit:manual")
    assert al.rehold_targets(conn) == []  # 보류 기준에 들어도 사람이 폐기한 것은 되살리지 않는다
    assert al.apply(conn, [v], gold=set())["skipped"] == 1  # 매시간 감사도 다시 보지 않는다
    assert al.deprecate_by_hand(conn, ["쩔수테스트"]) == []  # 이미 폐기
    assert al.restore(conn, lambda r: r["category"] == al.MANUAL_CATEGORY) == 1
    assert _status(conn, "쩔수테스트") == ("ai_candidate", "promoted", "audit:restored")
