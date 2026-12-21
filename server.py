"""Sprechstunde: a small German practice chat with a chat mode and a spoken conversation mode.

LLM and German TTS come from Ollama; live speech-to-text runs locally with mlx-whisper.
"""

import asyncio
import base64
import json
import os
import re
import sqlite3
import threading
import time
import uuid
from pathlib import Path

import httpx
import numpy as np
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

import dictionary as wb  # Wörterbuch
import prompts

ROOT = Path(__file__).parent
DB_PATH = Path(os.environ.get("DB_PATH", ROOT / "data" / "chat.db"))
OLLAMA = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
CHAT_MODEL = os.environ.get("CHAT_MODEL", "qwen4:35b-dflash2-100k")
REASONING = os.environ.get("CHAT_REASONING_EFFORT", "none")
TTS_MODEL = os.environ.get("TTS_MODEL", "phonon:de")
TTS_VOICE = os.environ.get("TTS_VOICE", "default")
STT_MODEL = os.environ.get("STT_MODEL", "mlx-community/whisper-large-v3-turbo")
# Fixed, not detected: Whisper takes accented German for English about as confidently as real English
STT_LANGUAGE = os.environ.get("STT_LANGUAGE", "de")
HISTORY_CHAR_BUDGET = int(os.environ.get("HISTORY_CHAR_BUDGET", "60000"))
UPLOAD_DIR = DB_PATH.parent / "uploads"  # pictures sent in chats
MAX_IMAGES_PER_MESSAGE = 4
MAX_IMAGE_BYTES = 8 * 1024 * 1024
IMAGE_HISTORY = 3  # only the last 3 picture messages are sent to the model again
IMAGE_TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/gif": "gif"}

app = FastAPI(title="Sprechstunde")

# ---------------------------------------------------------------- database

_db_lock = threading.Lock()


def db() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


CONN = db()
CONN.executescript(
    """
    CREATE TABLE IF NOT EXISTS sessions (
        id TEXT PRIMARY KEY, title TEXT NOT NULL DEFAULT '', mode TEXT NOT NULL,
        level TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL,
        kind TEXT NOT NULL, content TEXT NOT NULL, meta TEXT, created REAL NOT NULL
    );
    CREATE INDEX IF NOT EXISTS messages_session ON messages(session_id, id);
    """
)


def q(sql: str, args: tuple = (), one: bool = False):
    with _db_lock:
        cur = CONN.execute(sql, args)
        CONN.commit()
        rows = cur.fetchall()
    rows = [dict(r) for r in rows]
    return (rows[0] if rows else None) if one else rows


def add_message(session_id: str, kind: str, content: str, meta: dict | None = None) -> dict:
    now = time.time()
    with _db_lock:
        cur = CONN.execute(
            "INSERT INTO messages(session_id, kind, content, meta, created) VALUES (?,?,?,?,?)",
            (session_id, kind, content, json.dumps(meta) if meta else None, now),
        )
        CONN.execute("UPDATE sessions SET updated=? WHERE id=?", (now, session_id))
        CONN.commit()
        mid = cur.lastrowid
    return {"id": mid, "kind": kind, "content": content, "meta": meta, "created": now}


def get_session(session_id: str) -> dict:
    s = q("SELECT * FROM sessions WHERE id=?", (session_id,), one=True)
    if not s:
        raise HTTPException(404, "session not found")
    return s


def active_lesson(history: list[dict]) -> dict | None:
    """Meta of the lesson still running in this chat: the last lesson card, unless its Ergebnis was given."""
    for m in reversed(history):
        if m["kind"] == "assistant" and "Ergebnis" in m["content"] and ("Gesamt" in m["content"]
                                                                   or "Punkte" in m["content"]):
            return None
        if m["kind"] == "lesson":
            return m["meta"] or {}
    return None


def session_messages(session_id: str) -> list[dict]:
    rows = q("SELECT * FROM messages WHERE session_id=? ORDER BY id", (session_id,))
    for r in rows:
        r["meta"] = json.loads(r["meta"]) if r["meta"] else None
    return rows


# ---------------------------------------------------------------- sessions API


@app.get("/api/config")
def config():
    return {
        "levels": prompts.SELECTABLE_LEVELS,
        "default_level": prompts.DEFAULT_LEVEL,
        "lessons": prompts.lesson_index(),
        "exercises": prompts.exercises(),
        "model": CHAT_MODEL,
        "dictionary": wb.available(),
    }


@app.get("/api/sessions")
def list_sessions():
    return q("SELECT id, title, mode, level, updated FROM sessions ORDER BY updated DESC")


@app.post("/api/sessions")
async def create_session(request: Request):
    body = await request.json()
    mode = body.get("mode", "chat")
    level = body.get("level", prompts.DEFAULT_LEVEL)
    if mode not in prompts.MODES or level not in prompts.SELECTABLE_LEVELS:
        raise HTTPException(400, "bad mode or level")
    sid = uuid.uuid4().hex[:12]
    now = time.time()
    q("INSERT INTO sessions VALUES (?,?,?,?,?,?)", (sid, "", mode, level, now, now))
    add_message(sid, "mode", prompts.mode_note(mode), {"mode": mode})
    return {**get_session(sid), "messages": session_messages(sid)}


@app.get("/api/sessions/{sid}")
def read_session(sid: str):
    return {**get_session(sid), "messages": session_messages(sid)}


@app.patch("/api/sessions/{sid}")
async def update_session(sid: str, request: Request):
    s = get_session(sid)
    body = await request.json()
    added = []
    if "title" in body:
        q("UPDATE sessions SET title=? WHERE id=?", (str(body["title"])[:80], sid))
    if "mode" in body and body["mode"] != s["mode"]:
        if body["mode"] not in prompts.MODES:
            raise HTTPException(400, "bad mode")
        q("UPDATE sessions SET mode=? WHERE id=?", (body["mode"], sid))
        added.append(add_message(sid, "mode", prompts.mode_note(body["mode"]), {"mode": body["mode"]}))
    if "level" in body and body["level"] != s["level"]:
        if body["level"] not in prompts.SELECTABLE_LEVELS:
            raise HTTPException(400, "bad level")
        q("UPDATE sessions SET level=? WHERE id=?", (body["level"], sid))
        added.append(add_message(sid, "mode", prompts.level_note(body["level"]), {"level": body["level"]}))
    return {**get_session(sid), "added": added}


@app.delete("/api/sessions/{sid}")
def delete_session(sid: str):
    get_session(sid)
    for m in session_messages(sid):
        for name in (m["meta"] or {}).get("images", []):
            (UPLOAD_DIR / name).unlink(missing_ok=True)
    q("DELETE FROM messages WHERE session_id=?", (sid,))
    q("DELETE FROM sessions WHERE id=?", (sid,))
    return {"ok": True}


# ---------------------------------------------------------------- chat


def save_images(data_urls: list) -> list[str]:
    """Store data-URL pictures from the page; returns their file names."""
    names = []
    for url in data_urls[:MAX_IMAGES_PER_MESSAGE]:
        head, _, b64 = str(url).partition(",")
        mime = head.removeprefix("data:").removesuffix(";base64")
        if mime not in IMAGE_TYPES or not head.endswith(";base64"):
            raise HTTPException(400, "unsupported image")
        try:
            raw = base64.b64decode(b64, validate=True)
        except ValueError as exc:
            raise HTTPException(400, "bad image data") from exc
        if len(raw) > MAX_IMAGE_BYTES:
            raise HTTPException(413, "image too large")
        UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        name = f"{uuid.uuid4().hex}.{IMAGE_TYPES[mime]}"
        (UPLOAD_DIR / name).write_bytes(raw)
        names.append(name)
    return names


def image_part(name: str) -> dict | None:
    path = UPLOAD_DIR / name
    if not path.exists():
        return None
    mime = next((m for m, ext in IMAGE_TYPES.items() if name.endswith("." + ext)), "image/jpeg")
    data = base64.b64encode(path.read_bytes()).decode()
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{data}"}}


def _text_len(content) -> int:
    if isinstance(content, str):
        return len(content)
    return sum(len(p.get("text", "")) for p in content)


def llm_messages(session: dict, messages: list[dict]) -> list[dict]:
    """History for the model. Mode/level notes are folded into the next learner message.
    Pictures are sent again only for the newest IMAGE_HISTORY picture messages."""
    with_images = [m["id"] for m in messages if (m.get("meta") or {}).get("images")][-IMAGE_HISTORY:]
    out: list[dict] = []
    pending: list[str] = []
    for m in messages:
        if m["kind"] == "mode":
            pending.append(m["content"])
        elif m["kind"] in ("user", "lesson", "task"):
            text = m["content"]
            if pending:
                text = "\n".join(f"[{n}]" for n in pending) + "\n" + text
                pending = []
            images = (m.get("meta") or {}).get("images") or []
            if images and m["id"] in with_images:
                parts = [{"type": "text", "text": text or "(The learner sent this picture.)"}]
                parts += [p for p in (image_part(n) for n in images) if p]
                out.append({"role": "user", "content": parts})
            else:
                if images:
                    text = f"[The learner sent {len(images)} picture(s) earlier.] {text}".strip()
                out.append({"role": "user", "content": text})
        elif m["kind"] == "assistant":
            out.append({"role": "assistant", "content": m["content"]})
    # keep the newest messages within the budget (drop from the start, keep pairs aligned)
    while sum(_text_len(m["content"]) for m in out) > HISTORY_CHAR_BUDGET and len(out) > 2:
        out = out[2:] if out[0]["role"] == "user" else out[1:]
    return [{"role": "system", "content": prompts.system_prompt(session["level"])}] + out


@app.post("/api/sessions/{sid}/chat")
async def chat(sid: str, request: Request):
    session = get_session(sid)
    body = await request.json()
    lesson_id = body.get("lesson_id")
    exercise_id = body.get("exercise_id")
    effort = REASONING
    if exercise_id:
        ex = next((e for e in prompts.exercises()["exercises"] if e["id"] == exercise_id), {})
        effort = ex.get("reasoning_effort", REASONING)  # e.g. long word lists think a little for accuracy
        built = prompts.exercise_request(exercise_id, body.get("topic_id"), str(body.get("topic_text") or ""),
                                         session["level"])
        if not built:
            raise HTTPException(404, "exercise not found")
        text, title = built
        add_message(sid, "task", text, {"exercise_id": exercise_id, "title": title})
        if not session["title"]:
            q("UPDATE sessions SET title=? WHERE id=?", (title[:80], sid))
    elif lesson_id or body.get("lesson_topic"):
        lesson = prompts.get_lesson(lesson_id) if lesson_id else None
        if lesson_id and not lesson:
            raise HTTPException(404, "lesson not found")
        minutes = int(body.get("minutes") or 5)
        topic = str(body.get("lesson_topic") or "").strip()[:200]
        if body.get("thinking") in ("low", "high"):  # the lesson start may think; role-play turns stay fast
            effort = body["thinking"]
        title = lesson["title"] if lesson else topic
        add_message(sid, "lesson", prompts.lesson_request(lesson, session["level"], minutes, topic),
                    {"lesson_id": lesson_id, "title": title, "level": lesson["level"] if lesson else
                     session["level"], "minutes": minutes, "thinking": effort})
        if not session["title"]:
            q("UPDATE sessions SET title=? WHERE id=?", (f"Lektion: {title}"[:80], sid))
    else:
        text = str(body.get("text", "")).strip()
        images = body.get("images") or []
        if not text and not images:
            raise HTTPException(400, "empty message")
        names = save_images(images) if images else []
        add_message(sid, "user", text, {"images": names} if names else None)
        if not session["title"]:
            q("UPDATE sessions SET title=? WHERE id=?", ((text or "📷 Bild")[:60], sid))

    history = session_messages(sid)
    msgs = llm_messages(session, history)
    if not exercise_id and not lesson_id and not body.get("lesson_topic") and msgs[-1]["role"] == "user":
        note = ""
        facts = wb.facts(str(body.get("text", "")), max_words=12)
        if facts:  # reliable articles / plurals / verb forms for the correction; not stored in the chat
            note += f"\n\n[Dictionary facts for my words (Wiktionary), use them when correcting:\n{facts}]"
        lesson_meta = active_lesson(history)
        if lesson_meta:  # keep the class on track: without this the model drifts back to plain chat
            effort = lesson_meta.get("thinking") or effort
            note += "\n\n" + prompts.lesson_reminder(lesson_meta)
        if note:
            last = msgs[-1]
            if isinstance(last["content"], str):
                msgs[-1] = {**last, "content": last["content"] + note}
            else:
                msgs[-1] = {**last, "content": [*last["content"], {"type": "text", "text": note}]}

    async def stream():
        parts: list[str] = []
        thinking: list[str] = []
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(300, connect=10)) as client:
                payload = {"model": CHAT_MODEL, "messages": msgs, "stream": True, "temperature": 0.7}
                if effort:
                    payload["reasoning_effort"] = effort
                async with client.stream("POST", f"{OLLAMA}/v1/chat/completions", json=payload) as r:
                    if r.status_code != 200:
                        err = (await r.aread()).decode(errors="replace")[:300]
                        yield f"data: {json.dumps({'error': f'LLM HTTP {r.status_code}: {err}'})}\n\n"
                        return
                    async for line in r.aiter_lines():
                        if not line.startswith("data: ") or line == "data: [DONE]":
                            continue
                        chunk = json.loads(line[6:])
                        choices = chunk.get("choices") or []
                        d = (choices[0].get("delta") or {}) if choices else {}
                        delta = d.get("content")
                        thought = d.get("reasoning") or d.get("reasoning_content")
                        if thought:  # the model's thinking, shown in a collapsible box
                            thinking.append(thought)
                            yield f"data: {json.dumps({'reasoning': thought})}\n\n"
                        if delta:
                            parts.append(delta)
                            yield f"data: {json.dumps({'delta': delta})}\n\n"
        except (httpx.HTTPError, asyncio.CancelledError) as exc:
            if parts:  # keep what arrived
                add_message(sid, "assistant", "".join(parts).strip(),
                            {"thinking": "".join(thinking).strip()} if thinking else None)
            if isinstance(exc, asyncio.CancelledError):
                raise
            yield f"data: {json.dumps({'error': f'LLM unreachable: {exc}'})}\n\n"
            return
        reply = "".join(parts).strip()
        meta = {"thinking": "".join(thinking).strip()} if thinking else {}
        checked, stats = wb.check_tables(reply)  # fix der/die/das, plurals and Perfekt in tables
        if stats["fixed"] or stats["unknown"]:
            reply = checked
            meta["check"] = stats
            yield f"data: {json.dumps({'replace': reply, 'check': stats})}\n\n"
        saved = add_message(sid, "assistant", reply, meta or None) if reply else None
        yield f"data: {json.dumps({'done': True, 'id': saved and saved['id']})}\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ---------------------------------------------------------------- speech

_stt_lock = threading.Lock()


def _transcribe(audio: np.ndarray) -> str:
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


@app.post("/api/stt")
async def stt(request: Request):
    """Body: raw little-endian float32 samples, 16 kHz mono."""
    data = await request.body()
    if not data or len(data) % 4:
        raise HTTPException(400, "expected float32 PCM")
    audio = np.frombuffer(data, dtype="<f4").astype(np.float32)
    if audio.size > 16000 * 30:
        audio = audio[-16000 * 30:]
    t = time.perf_counter()
    text = await asyncio.to_thread(_transcribe, audio)
    return {"text": text, "seconds": time.perf_counter() - t}


@app.get("/api/dict")
def dict_lookup(q: str):
    """Look a word up in the local dictionary (also inflected forms: ging -> gehen)."""
    if not wb.available():
        raise HTTPException(503, "Dictionary not built. Run: python scripts/build_dictionary.py")
    return {"query": q, "entries": wb.lookup(q[:60])}


@app.post("/api/explain")
async def explain(request: Request):
    """Explain a sentence in a separate window. Not stored in any chat."""
    body = await request.json()
    text = str(body.get("text", "")).strip()[:1500]
    level = body.get("level", prompts.DEFAULT_LEVEL)
    if not text:
        raise HTTPException(400, "empty text")
    if level not in prompts.LADDER:
        level = prompts.DEFAULT_LEVEL
    effort = "low" if body.get("thorough") else REASONING
    facts = wb.facts(text)
    payload = {
        "model": CHAT_MODEL,
        "stream": True,
        "temperature": 0.2,
        "messages": [
            {"role": "system", "content": prompts.explain_prompt(level)},
            {"role": "user", "content": text + (
                f"\n\n[Dictionary facts (Wiktionary). Trust these for articles, plurals, base forms and Perfekt; "
                f"where a word has two readings, use the one that fits the sentence:\n{facts}]" if facts else "")},
        ],
    }
    if effort:
        payload["reasoning_effort"] = effort

    async def stream():
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(600, connect=10)) as client:
                async with client.stream("POST", f"{OLLAMA}/v1/chat/completions", json=payload) as r:
                    if r.status_code != 200:
                        err = (await r.aread()).decode(errors="replace")[:300]
                        yield f"data: {json.dumps({'error': f'LLM HTTP {r.status_code}: {err}'})}\n\n"
                        return
                    async for line in r.aiter_lines():
                        if not line.startswith("data: ") or line == "data: [DONE]":
                            continue
                        choices = json.loads(line[6:]).get("choices") or []
                        d = (choices[0].get("delta") or {}) if choices else {}
                        thought = d.get("reasoning") or d.get("reasoning_content")
                        if thought:
                            yield f"data: {json.dumps({'reasoning': thought})}\n\n"
                        if d.get("content"):
                            yield f"data: {json.dumps({'delta': d['content']})}\n\n"
        except httpx.HTTPError as exc:
            yield f"data: {json.dumps({'error': f'LLM unreachable: {exc}'})}\n\n"
            return
        yield f"data: {json.dumps({'done': True})}\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/tts")
async def tts(request: Request):
    body = await request.json()
    text = str(body.get("text", "")).strip()[:1000]
    if not text:
        raise HTTPException(400, "empty text")
    async with httpx.AsyncClient(timeout=60) as client:
        r = await client.post(
            f"{OLLAMA}/v1/audio/speech",
            json={"model": TTS_MODEL, "input": text, "voice": TTS_VOICE, "response_format": "wav"},
        )
    if r.status_code != 200:
        raise HTTPException(502, f"TTS failed: {r.text[:200]}")
    return Response(r.content, media_type="audio/wav")


@app.on_event("startup")
async def warm_up():
    # load the Whisper weights once so the first live phrase is fast
    def _warm():
        try:
            _transcribe(np.zeros(16000, dtype=np.float32))
        except Exception as exc:  # pragma: no cover - only logs
            print("STT warm-up failed:", exc)

    asyncio.get_running_loop().run_in_executor(None, _warm)


# ---------------------------------------------------------------- static

app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


@app.get("/")
def index():
    return FileResponse(ROOT / "static" / "index.html")


@app.get("/uploads/{name}")
def upload(name: str):
    if not re.fullmatch(r"[0-9a-f]{32}\.(jpg|png|webp|gif)", name) or not (UPLOAD_DIR / name).exists():
        raise HTTPException(404, "not found")
    return FileResponse(UPLOAD_DIR / name)


@app.get("/live-capture-worklet.js")
def worklet():
    return FileResponse(ROOT / "static" / "live-capture-worklet.js", media_type="text/javascript")
