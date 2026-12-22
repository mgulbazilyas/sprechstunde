"""Microphone audio in, German speech out."""

import asyncio
import time

import numpy as np
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response

from .. import speech

router = APIRouter()


@router.post("/api/stt")
async def stt(request: Request):
    """Body: raw little-endian float32 samples, 16 kHz mono."""
    data = await request.body()
    if not data or len(data) % 4:
        raise HTTPException(400, "expected float32 PCM")
    audio = np.frombuffer(data, dtype="<f4").astype(np.float32)
    if audio.size > 16000 * 30:
        audio = audio[-16000 * 30:]
    t = time.perf_counter()
    text = await asyncio.to_thread(speech.transcribe, audio)
    return {"text": text, "seconds": time.perf_counter() - t}


@router.post("/api/tts")
async def tts(request: Request):
    body = await request.json()
    text = str(body.get("text", "")).strip()[:1000]
    if not text:
        raise HTTPException(400, "empty text")
    return Response(await speech.speak(text), media_type="audio/wav")
