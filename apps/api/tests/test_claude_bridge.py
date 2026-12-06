"""호스트 Claude CLI 브리지(data/scripts/claude_bridge.py)와 llm.py claude_cli 공급자.

실제 claude 호출 없음 (ADR-009).
"""

import asyncio
import io
import json
import subprocess
import sys
import threading
import time
from contextlib import redirect_stdout
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "data" / "scripts"))

import claude_bridge as cb  # noqa: E402

from app.ai.llm import LLM, LLMError  # noqa: E402
from app.settings import Settings  # noqa: E402

TOKEN = "t" * 32


def _result(text: str, *, is_error: bool = False) -> str:
    return json.dumps(
        {
            "type": "result",
            "subtype": "success",
            "is_error": is_error,
            "result": text,
            "usage": {
                "input_tokens": 2,
                "cache_creation_input_tokens": 600,
                "cache_read_input_tokens": 10,
                "output_tokens": 30,
            },
        },
        ensure_ascii=False,
    )


def _stream_lines(pieces: list[str]) -> list[str]:
    lines = [json.dumps({"type": "system", "subtype": "init"})]
    for p in pieces:
        ev = {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": p}}
        lines.append(json.dumps({"type": "stream_event", "event": ev}, ensure_ascii=False))
    lines.append(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "".join(pieces)}]}}))
    lines.append(_result("".join(pieces)))
    return [ln + "\n" for ln in lines]


class FakeRunner:
    def __init__(self, stdout: str = "", returncode: int = 0, exc: Exception | None = None):
        self.stdout, self.returncode, self.exc = stdout, returncode, exc
        self.calls: list[tuple[list[str], str, dict]] = []

    def __call__(self, cmd, *, input, **kw):  # noqa: A002 — subprocess.run 시그니처
        self.calls.append((cmd, input, kw))
        if self.exc:
            raise self.exc
        return subprocess.CompletedProcess(cmd, self.returncode, self.stdout, "")


class FakeProc:
    def __init__(self, lines: list[str]):
        self.stdin = io.StringIO()
        self.stdin.close = lambda: None  # 내용을 테스트에서 읽을 수 있게
        self.stdout = iter(lines)
        self.killed = False

    def poll(self):
        return 0

    def kill(self):
        self.killed = True

    def wait(self):
        return 0


class LiveProc(FakeProc):
    """미리 띄운 프로세스 흉내: kill 전까지 살아 있다 (poll None)."""

    def poll(self):
        return 0 if self.killed else None


class FakePopen:
    def __init__(self, lines: list[str], live: bool = False):
        self.lines = lines
        self.live = live
        self.procs: list[tuple[list[str], FakeProc]] = []

    def __call__(self, cmd, **kw):
        p = (LiveProc if self.live else FakeProc)(self.lines)
        self.procs.append((cmd, p))
        return p


# ---------- 순수 함수 ----------


def test_split_messages_single_multi_and_default_system():
    sys_, prompt = cb.split_messages([{"role": "user", "content": "안녕"}])
    assert sys_ == cb.DEFAULT_SYSTEM and prompt == "안녕"
    sys_, prompt = cb.split_messages(
        [
            {"role": "system", "content": "S"},
            {"role": "user", "content": [{"type": "text", "text": "A"}]},
            {"role": "assistant", "content": "B"},
            {"role": "user", "content": "C"},
        ]
    )
    assert sys_ == "S" and prompt == "[user]\nA\n\n[assistant]\nB\n\n[user]\nC"
    for bad in ([], [{"role": "assistant", "content": "x"}], [{"role": "user", "content": "  "}]):
        with pytest.raises(cb.BridgeError) as e:
            cb.split_messages(bad)
        assert e.value.status == 400


def test_build_cmd_is_lean_and_validates_model():
    cmd = cb.build_cmd("sonnet", "SYS", stream=False)
    assert cmd[:2] == ["claude", "-p"] and cmd[cmd.index("--model") + 1] == "sonnet"
    # 원문 미저장·MCP/설정/도구 미적재가 빠지면 안 된다
    for flag in ("--no-session-persistence", "--strict-mcp-config", "--disable-slash-commands"):
        assert flag in cmd
    assert cmd[cmd.index("--tools") + 1] == "" and cmd[cmd.index("--setting-sources") + 1] == ""
    assert cmd[cmd.index("--mcp-config") + 1] == '{"mcpServers":{}}'
    assert "--effort" not in cmd
    s = cb.build_cmd("haiku", "SYS", stream=True, effort="low")
    assert "stream-json" in s and "--include-partial-messages" in s and s[s.index("--effort") + 1] == "low"
    with pytest.raises(cb.BridgeError):
        cb.build_cmd("sonnet; rm -rf /", "SYS", stream=False)


def test_parse_result_and_errors():
    text, usage = cb.parse_result(_result('{"phrase": "물이 올랐네"}'))
    assert text == '{"phrase": "물이 올랐네"}'
    assert usage == {"prompt_tokens": 612, "completion_tokens": 30, "total_tokens": 642}
    limit = json.dumps(
        {"type": "result", "subtype": "success", "is_error": True, "result": "You've hit your session limit"}
    )
    with pytest.raises(cb.BridgeError) as e:
        cb.parse_result(limit)
    assert e.value.status == 429
    with pytest.raises(cb.BridgeError) as e:
        cb.parse_result("not json")
    assert e.value.status == 502


def test_iter_stream_yields_deltas_then_usage():
    out = list(cb.iter_stream(_stream_lines(['{"phrase":', ' "물이 올랐네"}'])))
    assert out[:2] == [("delta", '{"phrase":'), ("delta", ' "물이 올랐네"}')]
    assert out[-1][0] == "usage" and out[-1][1]["completion_tokens"] == 30
    bad = [json.dumps({"type": "result", "subtype": "error_during_execution", "is_error": True, "result": "boom"})]
    with pytest.raises(cb.BridgeError):
        list(cb.iter_stream(bad))


def test_bridge_complete_timeout_and_exit_code():
    b = cb.Bridge(TOKEN, runner=FakeRunner(exc=subprocess.TimeoutExpired("claude", 1)))
    with pytest.raises(cb.BridgeError) as e:
        b.complete("sonnet", "S", "P")
    assert e.value.status == 504
    b = cb.Bridge(TOKEN, runner=FakeRunner(stdout="", returncode=1))
    with pytest.raises(cb.BridgeError) as e:
        b.complete("sonnet", "S", "P")
    assert e.value.status == 502
    r = FakeRunner(stdout=_result("{}"))
    b = cb.Bridge(TOKEN, runner=r)
    b.complete("sonnet", "S", "P")
    cmd, stdin, kw = r.calls[0]
    assert stdin == "P" and kw["cwd"] == b.workdir and "P" not in cmd  # 프롬프트는 stdin으로만 (ps에 안 보이게)


def test_authorized_constant_time_bearer():
    b = cb.Bridge(TOKEN)
    assert b.authorized(f"Bearer {TOKEN}")
    assert not b.authorized(None) and not b.authorized(TOKEN) and not b.authorized("Bearer wrong")


def test_main_refuses_lan_bind_and_short_token(monkeypatch):
    monkeypatch.setenv("CLAUDE_BRIDGE_TOKEN", "short")
    assert cb.main(["--host", "127.0.0.1", "--port", "0"]) == 2
    monkeypatch.setenv("CLAUDE_BRIDGE_TOKEN", TOKEN)
    assert cb.main(["--host", "0.0.0.0", "--port", "0"]) == 2


# ---------- HTTP + llm.py claude_cli 공급자 (끝에서 끝) ----------


@pytest.fixture
def serve():
    servers = []

    def _start(bridge: cb.Bridge) -> str:
        srv = cb.ThreadingHTTPServer(("127.0.0.1", 0), cb.make_handler(bridge))
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        servers.append(srv)
        return f"http://127.0.0.1:{srv.server_address[1]}/v1"

    yield _start
    for s in servers:
        s.shutdown()
        s.server_close()


def _llm(base: str, key: str = TOKEN) -> LLM:
    return LLM(Settings(LLM_PROVIDER="claude_cli", LLM_BASE_URL=base, LLM_MODEL="sonnet", LLM_API_KEY=key))


async def test_llm_claude_cli_complete_json_via_bridge(serve):
    r = FakeRunner(stdout=_result('```json\n{"phrase": "오늘 물이 제대로 올랐네"}\n```'))
    base = serve(cb.Bridge(TOKEN, runner=r))
    llm = _llm(base)
    assert llm.enabled
    usage: dict[str, int] = {}
    buf = io.StringIO()
    with redirect_stdout(buf):
        out = await llm.complete_json("폼 미쳤다 비밀문장", name="translate", timeout=5, usage=usage)
        for _ in range(100):  # 접근 로그는 응답을 보낸 뒤 서버 스레드가 쓴다
            if '"event": "chat"' in buf.getvalue():
                break
            await asyncio.sleep(0.01)
    assert out == {"phrase": "오늘 물이 제대로 올랐네"}
    assert usage == {"in": 612, "out": 30}
    cmd, stdin, _ = r.calls[0]
    assert stdin == "폼 미쳤다 비밀문장" and cmd[cmd.index("--model") + 1] == "sonnet"
    log = buf.getvalue()
    assert '"status": 200' in log and "비밀문장" not in log  # 본문은 로그에 남기지 않는다


async def test_llm_claude_cli_stream_json_via_bridge(serve):
    pop = FakePopen(_stream_lines(['{"phrase": "물이', ' 올랐네"}']))
    base = serve(cb.Bridge(TOKEN, popen=pop))
    chunks = [c async for c in _llm(base).stream_json("P", name="translate", timeout=5)]
    assert "".join(chunks) == '{"phrase": "물이 올랐네"}'
    cmd, proc = pop.procs[0]
    assert "stream-json" in cmd and proc.stdin.getvalue() == "P"


async def test_llm_claude_cli_errors_become_llmerror(serve):
    limit = json.dumps(
        {"type": "result", "subtype": "success", "is_error": True, "result": "You've hit your session limit"}
    )
    base = serve(cb.Bridge(TOKEN, runner=FakeRunner(stdout=limit)))
    with redirect_stdout(io.StringIO()):
        with pytest.raises(LLMError):
            await _llm(base).complete_json("P", name="translate", timeout=5)
        with pytest.raises(LLMError):  # 토큰이 틀리면 401 → LLMError (앱은 사전·템플릿으로 폴백)
            await _llm(base, key="x" * 32).complete_json("P", name="translate", timeout=5)


async def test_bridge_busy_returns_503(serve):
    b = cb.Bridge(TOKEN, concurrency=1, queue_wait_s=0.05, runner=FakeRunner(stdout=_result("{}")))
    base = serve(b)
    b.sem.acquire()  # 다른 요청이 자리를 잡고 있는 상태
    try:
        with redirect_stdout(io.StringIO()), pytest.raises(LLMError, match="busy"):
            await _llm(base).complete_json("P", name="translate", timeout=5)
    finally:
        b.sem.release()


def test_llm_claude_cli_disabled_without_key():
    assert not LLM(Settings(LLM_PROVIDER="claude_cli", LLM_BASE_URL="http://x/v1", LLM_API_KEY="")).enabled


def test_pooled_mode_uses_prespawned_process_once_and_refills():
    """미리 띄운 프로세스(--input-format stream-json)에 메시지 한 줄을 쓰고, 결과 뒤 닫는다. 풀은 다시 채운다."""
    pop = FakePopen(_stream_lines(['{"phrase": "물이 올랐네"}']), live=True)
    b = cb.Bridge(TOKEN, popen=pop, prespawn=1)
    b.warm("sonnet", "S", wait=True)
    assert len(pop.procs) == 1 and "--input-format" in pop.procs[0][0] and "--no-session-persistence" in pop.procs[0][0]
    text, usage = b.complete("sonnet", "S", "폼 미쳤다")
    assert text == '{"phrase": "물이 올랐네"}' and usage["completion_tokens"] == 30
    first = pop.procs[0][1]
    assert json.loads(first.stdin.getvalue()) == {"type": "user", "message": {"role": "user", "content": "폼 미쳤다"}}
    assert first.killed  # 한 요청만 쓰고 끝낸다 (대화 맥락이 쌓이지 않게)
    for _ in range(200):
        if len(pop.procs) >= 2:
            break
        time.sleep(0.01)
    assert len(pop.procs) == 2  # 다음 요청용으로 다시 띄움
    b.close()
    assert pop.procs[1][1].killed


async def test_llm_stream_via_pooled_bridge(serve):
    pop = FakePopen(_stream_lines(['{"phrase": "물이', ' 올랐네"}']), live=True)
    base = serve(cb.Bridge(TOKEN, popen=pop, prespawn=1))
    chunks = [c async for c in _llm(base).stream_json("P", name="translate", timeout=5)]
    assert "".join(chunks) == '{"phrase": "물이 올랐네"}'  # final 이벤트는 조각을 다시 보내지 않는다


def test_quota_guard_blocks_at_80_percent_until_window_resets():
    """stream-json rate_limit_event의 5시간 사용률이 max_util 이상이면 새 호출을 받지 않는다(429 → 앱은 폴백)."""
    ev = {
        "type": "rate_limit_event",
        "rate_limit_info": {"unifiedWindows": {"five_hour": {"utilization": 0.83, "resetsAt": time.time() + 3600}}},
    }
    lines = [json.dumps(ev) + "\n"] + _stream_lines(['{"phrase": "ok"}'])
    b = cb.Bridge(TOKEN, popen=FakePopen(lines, live=True), prespawn=1, max_util=0.8)
    text, _ = b.complete("sonnet", "S", "P")  # 이 호출은 이미 받은 것 — 결과는 돌려준다
    assert text == '{"phrase": "ok"}' and b.util == 0.83 and b.quota_blocked()
    with pytest.raises(cb.BridgeError) as e:
        b.acquire()
    assert e.value.status == 429 and "quota guard" in e.value.message
    b.util_resets_at = time.time() - 1  # 5시간 창이 넘어가면 다시 받는다
    assert not b.quota_blocked()
    b.acquire()
    b.sem.release()
    b.close()
