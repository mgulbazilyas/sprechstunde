"""The ⚙️ window: choose the provider, key and model. Can be changed only on the computer the app runs on."""

import asyncio
import os
from contextlib import aclosing
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from keyring.errors import KeyringError

from .. import keys, llm, providers

router = APIRouter()
LOCAL_NAMES = {"127.0.0.1", "localhost", "::1"}
PROXY_HEADERS = ("cf-connecting-ip", "cf-ray", "x-forwarded-for", "x-forwarded-host", "forwarded")


def is_local(request: Request) -> bool:
    """False through a tunnel (everyone with the link shares the app) and for other websites open in the browser."""
    host = request.headers.get("host", "")
    if urlsplit(f"//{host}").hostname not in LOCAL_NAMES or any(h in request.headers for h in PROXY_HEADERS):
        return False
    origin = request.headers.get("origin")
    return origin is None or urlsplit(origin).netloc == host


def only_local(request: Request) -> None:
    if not is_local(request):
        raise HTTPException(403, "Einstellungen kannst du nur auf dem Computer ändern, auf dem Sprechstunde läuft.")
    if request.headers.get("content-type", "").split(";")[0] != "application/json":
        raise HTTPException(415, "JSON expected")


async def _provider(request: Request) -> providers.Provider:
    b = await request.json()
    try:
        return await asyncio.to_thread(providers.build, *(str(b.get(k) or "") for k in ("provider", "url", "model", "key")))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@router.get("/api/settings")
def read(request: Request):
    """What is chosen. The key itself is never sent, only whether there is one."""
    data = providers.load()
    chosen = data[data["provider"]]
    if not is_local(request):
        return {"local": False, "port": request.scope["server"][1], "provider": data["provider"], "model": chosen["model"]}
    for name in ("groq", "custom"):
        data[name]["has_key"] = bool(data[name]["url"] and keys.get(data[name]["url"]))
    fixed = [field for field, env in (("url", "OLLAMA_URL"), ("model", "CHAT_MODEL")) if env in os.environ]
    return {"local": True, **data, "ollama_fixed": fixed}


@router.put("/api/settings", dependencies=[Depends(only_local)])
async def write(request: Request):
    p = await _provider(request)
    if not p.model:
        raise HTTPException(400, "Wähle ein Modell.")
    if p.id == "groq" and not p.key:
        raise HTTPException(400, "Für Groq brauchst du einen API-Schlüssel.")
    try:
        if p.key:
            await asyncio.to_thread(keys.put, p.url, p.key)
    except KeyringError:
        raise HTTPException(500, "Der Schlüssel konnte nicht im Schlüsselbund gespeichert werden.") from None
    providers.save(p)
    return {"ok": True}


@router.post("/api/settings/forget-key", dependencies=[Depends(only_local)])
async def forget_key(request: Request):
    p = await _provider(request)
    await asyncio.to_thread(keys.delete, p.url)
    return {"ok": True}


@router.post("/api/settings/models", dependencies=[Depends(only_local)])
async def models(request: Request):
    p = await _provider(request)
    try:
        return {"models": await llm.models(p)}
    except llm.LLMError as exc:
        raise HTTPException(502, str(exc)) from None


@router.post("/api/settings/test", dependencies=[Depends(only_local)])
async def test(request: Request):
    """One tiny question: proves that address, key and model work together."""
    p = await _provider(request)
    if not p.model:
        raise HTTPException(400, "Wähle ein Modell.")
    question = [{"role": "user", "content": "Antworte nur mit einem Wort: Hallo"}]
    try:
        async with aclosing(llm.stream(question, temperature=0, effort="none", timeout=120, provider=p)) as events:
            async for _ in events:
                return {"ok": True}
    except llm.LLMError as exc:
        raise HTTPException(502, str(exc)) from None
    except httpx.HTTPError:
        raise HTTPException(502, "Die Verbindung ist abgebrochen. Versuch es noch einmal.") from None
    raise HTTPException(502, "Das Modell hat nichts geantwortet.")
