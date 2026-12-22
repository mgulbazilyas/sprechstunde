"""One turn of a chat: a message, a lesson start or an exercise, and the streamed answer."""

import asyncio
from contextlib import aclosing

import httpx
from fastapi import APIRouter, HTTPException, Request

from .. import dictionary as wb
from .. import llm, prompts
from ..history import active_lesson, corrections, lesson_progress, llm_messages
from ..pictures import save_images
from ..settings import REASONING
from ..sse import event_stream
from ..storage import add_message, get_session, q, session_messages
from ..wishes import standing_wishes

router = APIRouter()


@router.post("/api/sessions/{sid}/chat")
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
    if exercise_id == "mistakes" and (made := corrections(history)):  # from the whole chat, not only its end
        msgs[-1]["content"] += f"\n\n[Corrections you gave me in this chat:\n{made}]"
    if not exercise_id and not lesson_id and not body.get("lesson_topic") and msgs[-1]["role"] == "user":
        note = ""
        facts = wb.facts(str(body.get("text", "")), max_words=12)
        if facts:  # reliable articles / plurals / verb forms for the correction; not stored in the chat
            note += f"\n\n[Dictionary facts for my words (Wiktionary), use them when correcting:\n{facts}]"
        lesson_meta = active_lesson(history)
        if lesson_meta:  # keep the class on track: without this the model drifts back to plain chat
            effort = lesson_meta.get("thinking") or effort
            note += "\n\n" + prompts.lesson_reminder(lesson_meta, lesson_progress(history))
        elif wishes := await standing_wishes(history):  # without this the model forgets them after a few turns
            note += "\n\n" + prompts.wishes_note(wishes)
        if note:
            last = msgs[-1]
            if isinstance(last["content"], str):
                msgs[-1] = {**last, "content": last["content"] + note}
            else:
                msgs[-1] = {**last, "content": [*last["content"], {"type": "text", "text": note}]}

    return event_stream(_answer(sid, msgs, effort))


async def _answer(sid: str, msgs: list[dict], effort: str):
    parts: list[str] = []
    thinking: list[str] = []
    try:
        async with aclosing(llm.stream(msgs, temperature=0.7, effort=effort, timeout=300)) as events:
            async for event in events:
                if "reasoning" in event:  # the model's thinking, shown in a collapsible box
                    thinking.append(event["reasoning"])
                else:
                    parts.append(event["delta"])
                yield event
    except llm.LLMError as exc:
        yield {"error": str(exc)}
        return
    except (httpx.HTTPError, asyncio.CancelledError) as exc:
        if parts:  # keep what arrived
            add_message(sid, "assistant", "".join(parts).strip(),
                        {"thinking": "".join(thinking).strip()} if thinking else None)
        if isinstance(exc, asyncio.CancelledError):
            raise
        yield {"error": f"LLM unreachable: {exc}"}
        return
    reply = "".join(parts).strip()
    meta = {"thinking": "".join(thinking).strip()} if thinking else {}
    checked, stats = wb.check_tables(reply)  # fix der/die/das, plurals and Perfekt in tables
    if stats["fixed"] or stats["unknown"]:
        reply = checked
        meta["check"] = stats
        yield {"replace": reply, "check": stats}
    saved = add_message(sid, "assistant", reply, meta or None) if reply else None
    yield {"done": True, "id": saved and saved["id"]}
