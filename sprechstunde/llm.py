"""Talks to the chat model (Ollama, Groq or any other OpenAI-compatible server, see providers.py)."""

import asyncio
import json
import math
from collections.abc import AsyncIterator

import httpx

from . import providers
from .providers import Provider


class LLMError(Exception):
    """No answer, with a text for the learner."""


async def stream(messages: list[dict], *, temperature: float, effort: str, timeout: float,
                 provider: Provider | None = None) -> AsyncIterator[dict]:
    """Yields {"reasoning": ...} (the model's thinking) and {"delta": ...} (the answer) as they arrive."""
    try:
        p = provider or await asyncio.to_thread(providers.current)
    except ValueError as exc:
        raise LLMError(f"{exc} (⚙️ Einstellungen)") from None
    payload = {"model": p.model, "messages": messages, "stream": True, "temperature": temperature}
    thinking = p.thinking(effort)
    async with httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=10)) as client:
        for extra in ([thinking, {}] if thinking else [{}]):
            try:
                async with client.stream("POST", f"{p.url}/chat/completions", json=payload | extra,
                                         headers=p.headers) as r:
                    if r.status_code != 200:
                        body = (await r.aread()).decode(errors="replace")
                        if extra and r.status_code in (400, 422) and "reasoning" in body.lower():
                            continue  # this server does not know the thinking setting: ask without it
                        raise LLMError(error_text(p, r.status_code, body, r.headers.get("retry-after")))
                    async for line in r.aiter_lines():
                        if not line.startswith("data:") or line[5:].strip() == "[DONE]":
                            continue
                        event = json.loads(line[5:])
                        if event.get("error"):
                            raise LLMError(error_text(p, 500, json.dumps(event), None))
                        choices = event.get("choices") or []
                        d = (choices[0].get("delta") or {}) if choices else {}
                        thought = d.get("reasoning") or d.get("reasoning_content")
                        if thought:
                            yield {"reasoning": thought}
                        if d.get("content"):
                            yield {"delta": d["content"]}
                    return
            except (httpx.ConnectError, httpx.ConnectTimeout):
                raise LLMError("Ollama antwortet nicht. Ist Ollama gestartet? (Is Ollama running?)" if p.id == "ollama"
                               else f"Keine Verbindung zu {providers.NAMES[p.id]}. Prüfe das Internet und die Adresse. "
                               "(No connection.)") from None


def error_text(p: Provider, status: int, body: str, retry_after: str | None) -> str:
    """One plain sentence for the learner. The server's own text is added where it helps, but never for a wrong key."""
    try:
        data = json.loads(body)
        error = data.get("error", data) if isinstance(data, dict) else data
        detail = str(error.get("message", error) if isinstance(error, dict) else error)
    except json.JSONDecodeError:
        detail = body
    if p.key:
        detail = detail.replace(p.key, "***")
    detail = f" [{status}: {detail.strip()[:200]}]"
    if status in (401, 403):
        return f"Der API-Schlüssel fehlt oder ist falsch. Prüfe ihn in ⚙️ Einstellungen. (Wrong API key, {status}.)"
    if status == 404:
        return f"Das Modell „{p.model}“ gibt es hier nicht. Wähle ein anderes in ⚙️ Einstellungen. (Model not found.)" + detail
    if status == 413:
        return "Diese Nachricht ist zu lang für das Limit dieses Modells. (Message too long.)" + detail
    if status == 429:
        return f"Das Limit ist erreicht. {_wait(retry_after)} (Rate limit reached.)"
    return "Der Anbieter meldet einen Fehler. (The provider reports an error.)" + detail


def _wait(retry_after: str | None) -> str:
    try:
        seconds = math.ceil(float(retry_after))
    except (TypeError, ValueError):
        return "Warte kurz und versuch es noch einmal."
    if seconds <= 90:
        return f"Weiter geht es in etwa {seconds} Sekunden."
    if seconds <= 5400:
        return f"Weiter geht es in etwa {math.ceil(seconds / 60)} Minuten."
    return f"Weiter geht es in etwa {math.ceil(seconds / 3600)} Stunden."


async def models(p: Provider) -> list[str]:
    """The chat models this provider offers."""
    ollama = p.id == "ollama"
    url = p.url.removesuffix("/v1") + "/api/tags" if ollama else p.url + "/models"
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.get(url, headers=p.headers)
        if r.status_code != 200:
            raise LLMError(error_text(p, r.status_code, r.text, r.headers.get("retry-after")))
        data = r.json()
        if ollama:
            names = [m["name"] for m in data["models"] if "completion" in m.get("capabilities", ["completion"])]
        else:
            names = [m["id"] for m in data["data"]]
            if p.id == "groq":  # speech and safety models cannot chat
                names = [n for n in names if not any(w in n for w in ("whisper", "guard", "tts", "orpheus", "safeguard"))]
        return sorted(names)
    except httpx.HTTPError:
        raise LLMError("Ollama antwortet nicht. Ist Ollama gestartet? (Is Ollama running?)" if ollama else
                       "Keine Verbindung. Prüfe das Internet und die Adresse. (No connection.)") from None
    except (KeyError, TypeError, ValueError, AttributeError):
        raise LLMError("Unter dieser Adresse gibt es keine Modell-Liste. Tippe den Namen ein.") from None
