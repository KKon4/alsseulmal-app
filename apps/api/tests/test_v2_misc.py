"""설정·집단·알림, 검증 관리(7.3), 녹음 업로드 검사, 맥락 해설 칩."""

import io
import subprocess
import tempfile

from app.db import get_sessionmaker
from app.models import Sense, SlangTerm
from tests.helpers import gid, set_groups, signup


async def test_groups_and_settings(client):
    u = await signup(client)
    await set_groups(client, u["headers"], my=("gen20", ["org_new"]), target=("gen50", ["org_dev"], "lang_en_genz"))
    me = (await client.get("/api/me", headers=u["headers"])).json()["data"]
    assert me["my"] == {"gen": "gen20", "orgs": ["org_new"], "lang": None}
    assert me["target"]["lang"] == "lang_en_genz" and me["save_original"] is False
    r = await client.put(
        "/api/me/groups", json={"my": {"gen": "gen20", "orgs": []}, "target": {"gen": "gen50"}}, headers=u["headers"]
    )
    assert r.status_code == 400
    r = await client.patch(
        "/api/me/settings", json={"save_original": True, "notify": {"learn_time": "08:30"}}, headers=u["headers"]
    )
    d = r.json()["data"]
    assert d["save_original"] is True and d["notify"]["learn_time"] == "08:30" and d["notify"]["answer"] is True
    assert (
        await client.patch("/api/me/settings", json={"notify": {"spam": True}}, headers=u["headers"])
    ).status_code == 422


async def test_notifications_read(client, fake_llm):
    fake_llm.enabled = False
    asker, ans = await signup(client), await signup(client)
    from tests.test_v2_community import _certify

    await _certify(client, ans)
    q = (
        await client.post(
            "/api/community/questions",
            json={"text": "'알잘딱'이 뭐예요?", "target_group_id": await gid(client, "gen20")},
            headers=asker["headers"],
        )
    ).json()["data"]
    await client.post(
        f"/api/community/questions/{q['id']}/answers", json={"text": "알아서 잘 딱 깔끔하게"}, headers=ans["headers"]
    )
    n = (await client.get("/api/notifications", headers=asker["headers"])).json()["data"][0]
    assert n["read"] is False
    assert (await client.post(f"/api/notifications/{n['id']}/read", headers=asker["headers"])).status_code == 200
    assert (await client.get("/api/notifications", headers=asker["headers"])).json()["data"][0]["read"] is True
    assert (await client.post(f"/api/notifications/{n['id']}/read", headers=ans["headers"])).status_code == 404


async def _candidate(group_code: str) -> int:
    async with get_sessionmaker()() as db:
        from sqlalchemy import select

        from app.models import Group

        g = (await db.execute(select(Group).where(Group.code == group_code))).scalar_one()
        t = SlangTerm(surface="테스트후보말", variants=[], status="ai_candidate", source="ai")
        t.senses.append(Sense(group_id=g.id, meaning="시험용 후보", register="중립", polarity=0, confidence=0.3))
        db.add(t)
        await db.commit()
        return t.senses[0].id


async def test_admin_verify_two_votes(client):
    sid = await _candidate("org_dev")
    from tests.test_v2_community import _certify

    v1, v2, outsider, claimer = await signup(client), await signup(client), await signup(client), await signup(client)
    for v in (v1, v2):
        assert (await _certify(client, v, "org_dev"))["passed"]  # 검증은 그 집단 인증 회원만
    assert (await _certify(client, outsider, "org_sales"))["passed"]
    await set_groups(client, claimer["headers"], my=("gen30", ["org_dev"]))  # 자기 신고 소속만으로는 안 됨
    r = await client.post(f"/api/admin/candidates/{sid}/vote", json={"vote": "use"}, headers=claimer["headers"])
    assert r.status_code == 403
    lst = (await client.get("/api/admin/candidates", headers=v1["headers"])).json()["data"]
    assert any(c["sense_id"] == sid for c in lst)
    assert (await client.get("/api/admin/candidates", headers=outsider["headers"])).json()["data"] == [] or all(
        c["group"] != "org_dev"
        for c in (await client.get("/api/admin/candidates", headers=outsider["headers"])).json()["data"]
    )
    r = await client.post(f"/api/admin/candidates/{sid}/vote", json={"vote": "use"}, headers=outsider["headers"])
    assert r.status_code == 403
    c = (await client.post(f"/api/admin/candidates/{sid}/vote", json={"vote": "use"}, headers=v1["headers"])).json()[
        "data"
    ]
    assert c["votes"]["use"] == 1 and c["my_vote"] == "use"
    await client.post(f"/api/admin/candidates/{sid}/vote", json={"vote": "use"}, headers=v2["headers"])
    async with get_sessionmaker()() as db:
        s = await db.get(Sense, sid)
        t = await db.get(SlangTerm, s.term_id)
        assert t.status == "verified" and s.verified_by is not None
    r = await client.post(f"/api/admin/candidates/{sid}/vote", json={"vote": "use"}, headers=v1["headers"])
    assert r.status_code == 409


def _wav(seconds: float) -> bytes:
    with tempfile.NamedTemporaryFile(suffix=".wav") as f:
        subprocess.run(
            [
                "ffmpeg",
                "-loglevel",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "anullsrc=r=8000:cl=mono",
                "-t",
                str(seconds),
                f.name,
            ],
            check=True,
        )
        return open(f.name, "rb").read()


async def test_stt_upload_validation(client, monkeypatch):
    from app.settings import get_settings

    u = await signup(client)
    files = {"audio": ("a.m4a", io.BytesIO(b"123"), "audio/mp4")}
    r = await client.post("/api/stt/upload", files=files, headers=u["headers"])
    assert r.status_code == 501 and r.json()["error"]["code"] == "STT_UNSUPPORTED"
    monkeypatch.setattr(get_settings(), "STT_PROVIDER", "local")
    monkeypatch.setattr(get_settings(), "AUDIO_MAX_SECONDS", 2)
    r = await client.post(
        "/api/stt/upload", files={"audio": ("a.txt", io.BytesIO(b"x"), "text/plain")}, headers=u["headers"]
    )
    assert r.status_code == 400
    r = await client.post(
        "/api/stt/upload", files={"audio": ("long.wav", io.BytesIO(_wav(3)), "audio/wav")}, headers=u["headers"]
    )
    assert r.status_code == 413 and r.json()["error"]["code"] == "AUDIO_TOO_LONG"


async def test_stt_job_success_with_fake_transcriber(client, monkeypatch):
    from app.services import stt_service
    from app.settings import get_settings

    monkeypatch.setattr(get_settings(), "STT_PROVIDER", "local")

    langs: list[str] = []

    async def fake_transcribe(data: bytes, name: str, lang: str = "ko") -> str:
        langs.append(lang)
        return "폼 미쳤다 오늘 완전 찢었음"

    monkeypatch.setattr(stt_service, "transcribe", fake_transcribe)
    u = await signup(client)
    r = await client.post(
        "/api/stt/upload", files={"audio": ("회의.wav", io.BytesIO(_wav(1)), "audio/wav")}, headers=u["headers"]
    )
    assert r.status_code == 202
    job = (await client.get(f"/api/jobs/{r.json()['data']['job_id']}", headers=u["headers"])).json()["data"]
    assert job["status"] == "done" and job["result"]["text"].startswith("폼 미쳤다")
    notes = (await client.get("/api/notifications", headers=u["headers"])).json()["data"]
    assert notes[0]["kind"] == "transcribed" and "회의.wav" in notes[0]["body"]
    # 다국어 음성 입력 (ADR-015): lang 폼 필드로 전사 언어를 고른다. 모르는 언어는 한국어로
    for lang in ("vi", "xx"):
        r2 = await client.post(
            "/api/stt/upload",
            files={"audio": ("q.wav", io.BytesIO(_wav(1)), "audio/wav")},
            data={"lang": lang},
            headers=u["headers"],
        )
        assert r2.status_code == 202
    assert langs == ["ko", "vi", "ko"]


async def test_context_chips_regenerate_only_recommendation(client, fake_llm):
    calls = []

    def responder(name, prompt):
        calls.append(name)
        if name == "context":
            return {
                "comparisons": [
                    {
                        "group": "org_dev",
                        "verdict": "사실상 거절",
                        "detail": "설득 필요",
                        "basis": "사전",
                        "polarity": -1,
                    },
                    {"group": "org_new", "verdict": "긍정 검토", "detail": "회신 대기", "basis": "추정", "polarity": 1},
                ],
                "recommendation": {"say": "언제쯤 결정되실까요?", "why": "결정 시점 확인"},
                "chips": {"relation": "팀장→팀원", "situation": "예산 요청", "mood": "신중"},
            }
        return {"recommendation": {"say": "대안 B안도 준비해 둘게요", "why": "급한 상황"}}

    fake_llm.responder = responder
    u = await signup(client)
    body = {
        "text": "검토해 보겠습니다.",
        "src_group_ids": [await gid(client, "gen20"), await gid(client, "org_new")],
        "tgt_group_ids": [await gid(client, "gen50"), await gid(client, "org_dev")],
    }
    d1 = (await client.post("/api/context", json=body, headers=u["headers"])).json()["data"]
    d2 = (await client.post("/api/context", json={**body, "situation": "마감 임박"}, headers=u["headers"])).json()[
        "data"
    ]
    assert d1["comparisons"] == d2["comparisons"]  # 비교 카드는 캐시
    assert d2["recommendation"]["say"] == "대안 B안도 준비해 둘게요" and "참고용" in d2["recommendation"]["why"]
    assert d2["chips"]["situation"] == "마감 임박"
    assert calls == ["context", "context_reco"]


async def test_learn_reminder_once_a_day_at_user_time(client):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from app.services.reminders import send_learn_reminders

    await client.patch("/api/me/settings", json={"notify": {"learn_time": "07:15"}})
    await client.get("/api/cards/today")  # 시드 카드 복사 → 오늘 볼 카드 있음
    at = datetime(2030, 1, 2, 7, 15, tzinfo=ZoneInfo("Asia/Seoul"))
    async with get_sessionmaker()() as db:
        assert await send_learn_reminders(db, at) >= 1
        assert await send_learn_reminders(db, at) == 0  # 같은 날 두 번 안 보냄
        assert await send_learn_reminders(db, at.replace(minute=16)) == 0  # 시간이 다르면 안 보냄
    notes = (await client.get("/api/notifications")).json()["data"]
    assert any(n["kind"] == "learn" and "학습 카드" in n["body"] for n in notes)
    # 끄면 안 보냄
    await client.patch("/api/me/settings", json={"notify": {"learn": False}})
    async with get_sessionmaker()() as db:
        assert await send_learn_reminders(db, at.replace(day=3)) == 0
