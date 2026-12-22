"""Talks to the chat model (any OpenAI-compatible server; today that is Ollama)."""

import json
from collections.abc import AsyncIterator

import httpx

from . import settings


class LLMError(Exception):
    """The server answered, but with an error."""


async def stream(messages: list[dict], *, temperature: float, effort: str, timeout: float) -> AsyncIterator[dict]:
    """Yields {"reasoning": ...} (the model's thinking) and {"delta": ...} (the answer) as they arrive."""
    payload = {"model": settings.CHAT_MODEL, "messages": messages, "stream": True, "temperature": temperature}
    if effort:
        payload["reasoning_effort"] = effort
    async with httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=10)) as client:
        async with client.stream("POST", f"{settings.OLLAMA}/v1/chat/completions", json=payload) as r:
            if r.status_code != 200:
                err = (await r.aread()).decode(errors="replace")[:300]
                raise LLMError(f"LLM HTTP {r.status_code}: {err}")
            async for line in r.aiter_lines():
                if not line.startswith("data: ") or line == "data: [DONE]":
                    continue
                choices = json.loads(line[6:]).get("choices") or []
                d = (choices[0].get("delta") or {}) if choices else {}
                thought = d.get("reasoning") or d.get("reasoning_content")
                if thought:
                    yield {"reasoning": thought}
                if d.get("content"):
                    yield {"delta": d["content"]}
