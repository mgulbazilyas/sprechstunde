"""Chats: list, create, change, delete."""

import time
import uuid

from fastapi import APIRouter, HTTPException, Request

from .. import dictionary as wb
from .. import prompts
from ..paths import UPLOAD_DIR
from ..settings import CHAT_MODEL
from ..storage import add_message, get_session, q, session_messages

router = APIRouter()


@router.get("/api/config")
def config():
    return {
        "levels": prompts.SELECTABLE_LEVELS,
        "default_level": prompts.DEFAULT_LEVEL,
        "lessons": prompts.lesson_index(),
        "exercises": prompts.exercises(),
        "model": CHAT_MODEL,
        "dictionary": wb.available(),
    }


@router.get("/api/sessions")
def list_sessions():
    return q("SELECT id, title, mode, level, updated FROM sessions ORDER BY updated DESC")


@router.post("/api/sessions")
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


@router.get("/api/sessions/{sid}")
def read_session(sid: str):
    return {**get_session(sid), "messages": session_messages(sid)}


@router.patch("/api/sessions/{sid}")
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


@router.delete("/api/sessions/{sid}")
def delete_session(sid: str):
    get_session(sid)
    for m in session_messages(sid):
        for name in (m["meta"] or {}).get("images", []):
            (UPLOAD_DIR / name).unlink(missing_ok=True)
    q("DELETE FROM messages WHERE session_id=?", (sid,))
    q("DELETE FROM sessions WHERE id=?", (sid,))
    return {"ok": True}
