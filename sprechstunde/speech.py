"""Speech to text (mlx-whisper) and text to speech (Ollama)."""

import re
import threading

import httpx
import numpy as np
from fastapi import HTTPException

from .providers import ollama_url
from .settings import STT_LANGUAGE, STT_MODEL, TTS_MODEL, TTS_VOICE

_stt_lock = threading.Lock()


def transcribe(audio: np.ndarray) -> str:
    import mlx_whisper

    with _stt_lock:
        result = mlx_whisper.transcribe(
            audio,
            path_or_hf_repo=STT_MODEL,
            language=STT_LANGUAGE,
            condition_on_previous_text=False,
            temperature=0.0,
            verbose=None,
        )
    # Whisper invents text for noises: whole sentences it is very unsure of (real speech stays above -1.3) ...
    # or the same words over and over, which compress far better than speech does ...
    text = "".join(s["text"] for s in result["segments"] if s["avg_logprob"] > -1.4 and s["compression_ratio"] < 2.4).strip()
    # ... or a "Vielen Dank." for silence, hiss or a single click, all far shorter than saying it
    return "" if re.fullmatch(r"vielen dank\W*", text, re.I) and _loud_seconds(audio) < 0.3 else text


def _loud_seconds(audio: np.ndarray) -> float:
    """Seconds that stand out from the background; 0 for silence and steady noise."""
    n = len(audio) // 800  # 50 ms frames
    if n < 4:
        return 0.0
    rms = np.sqrt((audio[: n * 800].reshape(n, 800) ** 2).mean(axis=1))
    return 0.05 * int((rms > max(0.003, 3 * np.percentile(rms, 20))).sum())


async def speak(text: str) -> bytes:
    """German speech as WAV."""
    async with httpx.AsyncClient(timeout=60) as client:
        r = await client.post(
            f"{ollama_url()}/v1/audio/speech",
            json={"model": TTS_MODEL, "input": text, "voice": TTS_VOICE, "response_format": "wav"},
        )
    if r.status_code != 200:
        raise HTTPException(502, f"TTS failed: {r.text[:200]}")
    return r.content


def warm_up() -> None:
    """Load the Whisper weights once so the first live phrase is fast."""
    try:
        transcribe(np.zeros(16000, dtype=np.float32))
    except Exception as exc:  # pragma: no cover - only logs
        print("STT warm-up failed:", exc)
