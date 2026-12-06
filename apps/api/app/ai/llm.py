"""LLM 어댑터 — 공급사 교체는 여기 한 곳에서 (명세 7장, ER-4).

LLM_PROVIDER
  openai_compatible : OpenAI 호환 API (키 없으면 비활성 → 사전 결과만)
  ollama            : 로컬 Ollama (/v1 OpenAI 호환 엔드포인트)
  claude_cli        : 호스트 Claude CLI 브리지 (data/scripts/claude_bridge.py, OpenAI 호환,
                      LLM_API_KEY = 브리지 토큰, ADR-009)
  none              : 항상 비활성 (사전만)
  fake              : 테스트 전용 (get_llm 의존성을 FakeLLM으로 바꿔 끼움)
"""

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator, Callable
from typing import Any

from app.settings import Settings, get_settings

log = logging.getLogger("alss.llm")

# 작은 로컬 모델은 앞부분 지시를 더 잘 따른다 (명세 7장 프롬프트 (2))
OLLAMA_PREAMBLE = "반드시 JSON 한 덩어리만 출력하세요. 설명 금지.\n\n"


class LLMError(Exception):
    """LLM 호출 실패(네트워크·파싱·스키마). 호출부는 사전 결과로 폴백한다."""


class LLMTimeout(LLMError):
    pass


class LLMUnavailable(LLMError):
    pass


class LLM:
    def __init__(self, s: Settings):
        self.provider = s.LLM_PROVIDER
        self.model = s.LLM_MODEL
        self.enabled = self.provider == "ollama" or (
            self.provider in ("openai_compatible", "claude_cli") and bool(s.LLM_API_KEY)
        )
        self.client = None
        if self.enabled:
            from openai import AsyncOpenAI

            self.client = AsyncOpenAI(base_url=s.LLM_BASE_URL, api_key=s.LLM_API_KEY or "ollama", max_retries=0)
        self.calls = 0  # 프로세스 누적 호출 수 (사전 정확 일치 시 LLM 미호출 확인용)

    async def complete_json(
        self,
        prompt: str,
        *,
        name: str,
        timeout: float,
        temperature: float = 0.4,
        max_tokens: int = 300,
        usage: dict[str, int] | None = None,
        model: str | None = None,
    ) -> dict[str, Any]:
        """JSON 한 덩어리를 받아 dict로. 파싱 실패 시 1회 재시도, 그래도 실패하면 LLMError.

        usage를 넘기면 토큰 사용량을 누적한다 ({"in": n, "out": m}) — 비용 상한(LOS-6) 계산용.
        model: 이 호출만 다른 모델로 (예 claude_cli 브리지의 'sonnet-web' = 웹 검색 허용 조사 호출).
        """
        if not self.enabled or self.client is None:
            raise LLMUnavailable("LLM 비활성 (키 없음 또는 LLM_PROVIDER=none)")
        if self.provider == "ollama":
            prompt = OLLAMA_PREAMBLE + prompt
        deadline = time.monotonic() + timeout
        last: Exception | None = None
        for attempt in range(2):
            remaining = deadline - time.monotonic()
            if remaining <= 0.2:
                break
            self.calls += 1
            t0 = time.monotonic()
            try:
                r = await asyncio.wait_for(
                    self.client.chat.completions.create(
                        model=model or self.model,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        response_format={"type": "json_object"},
                        messages=[{"role": "user", "content": prompt}],
                    ),
                    remaining,
                )
            except TimeoutError as e:
                log.info(json.dumps({"event": "llm", "name": name, "ok": False, "reason": "timeout"}))
                raise LLMTimeout(f"{name}: {timeout}s 초과") from e
            except Exception as e:  # 네트워크·인증 오류 등
                log.warning(json.dumps({"event": "llm", "name": name, "ok": False, "reason": type(e).__name__}))
                raise LLMError(str(e)) from e
            content = (r.choices[0].message.content or "").strip()
            u = getattr(r, "usage", None)
            if usage is not None:
                usage["in"] = usage.get("in", 0) + int(getattr(u, "prompt_tokens", 0) or 0)
                usage["out"] = usage.get("out", 0) + int(getattr(u, "completion_tokens", 0) or 0)
            log.info(
                json.dumps(
                    {
                        "event": "llm",
                        "name": name,
                        "attempt": attempt,
                        "ms": int((time.monotonic() - t0) * 1000),
                        "tokens_in": getattr(u, "prompt_tokens", None),
                        "tokens_out": getattr(u, "completion_tokens", None),
                    }
                )
            )
            try:
                data = parse_json(content)
                if isinstance(data, dict):
                    return data
                last = LLMError("JSON 객체가 아님")
            except ValueError as e:
                last = e
        if time.monotonic() >= deadline:
            raise LLMTimeout(f"{name}: {timeout}s 초과")
        raise LLMError(f"{name}: JSON 파싱 실패 ({last})")

    async def stream_json(
        self, prompt: str, *, name: str, timeout: float, temperature: float = 0.4, max_tokens: int = 300
    ) -> AsyncIterator[str]:
        """JSON 응답을 조각 단위로 흘린다 (SSE용, ADR-005). 사용량은 호출부에서 글자 수로 추정."""
        if not self.enabled or self.client is None:
            raise LLMUnavailable("LLM 비활성 (키 없음 또는 LLM_PROVIDER=none)")
        if self.provider == "ollama":
            prompt = OLLAMA_PREAMBLE + prompt
        self.calls += 1
        try:
            async with asyncio.timeout(timeout):
                stream = await self.client.chat.completions.create(
                    model=self.model,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    response_format={"type": "json_object"},
                    messages=[{"role": "user", "content": prompt}],
                    stream=True,
                )
                async for chunk in stream:
                    if chunk.choices and chunk.choices[0].delta and chunk.choices[0].delta.content:
                        yield chunk.choices[0].delta.content
        except TimeoutError as e:
            raise LLMTimeout(f"{name}: {timeout}s 초과") from e
        except LLMError:
            raise
        except Exception as e:
            raise LLMError(str(e)) from e


def parse_json(content: str) -> Any:
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        # ```json ... ``` 이나 앞뒤 잡음이 섞인 경우 첫 { ~ 마지막 } 만
        a, b = content.find("{"), content.rfind("}")
        if a >= 0 and b > a:
            return json.loads(content[a : b + 1])
        raise ValueError("JSON 없음") from None


class FakeLLM(LLM):
    """테스트용. responder(name, prompt) -> dict | Exception. 실제 호출 없음."""

    def __init__(self, responder: Callable[[str, str], Any] | None = None, enabled: bool = True):
        self.provider = "fake"
        self.model = "fake"
        self.enabled = enabled
        self.client = None
        self.calls = 0
        self.prompts: list[tuple[str, str]] = []
        self.responder = responder or (lambda name, prompt: {})

    async def complete_json(self, prompt: str, *, name: str, timeout: float, **kw: Any) -> dict[str, Any]:
        if not self.enabled:
            raise LLMUnavailable("fake disabled")
        self.calls += 1
        self.prompts.append((name, prompt))
        out = self.responder(name, prompt)
        if isinstance(out, Exception):
            raise out
        usage = kw.get("usage")
        if usage is not None:
            usage["in"] = usage.get("in", 0) + len(prompt) // 2
            usage["out"] = usage.get("out", 0) + 30
        return out

    async def stream_json(self, prompt: str, *, name: str, timeout: float, **_: Any) -> AsyncIterator[str]:
        """응답 JSON을 몇 글자씩 흘린다 (SSE 테스트용)."""
        if not self.enabled:
            raise LLMUnavailable("fake disabled")
        self.calls += 1
        self.prompts.append((name, prompt))
        out = self.responder(name, prompt)
        if isinstance(out, Exception):
            raise out
        text = json.dumps(out, ensure_ascii=False)
        for i in range(0, len(text), 4):
            yield text[i : i + 4]


_llm: LLM | None = None


def get_llm() -> LLM:
    global _llm
    if _llm is None:
        _llm = LLM(get_settings())
    return _llm
