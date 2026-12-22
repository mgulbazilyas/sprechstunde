"""Turns a saved chat into the messages the model gets."""

import re

from . import prompts
from .pictures import image_part
from .settings import HISTORY_CHAR_BUDGET, HISTORY_MESSAGES

IMAGE_HISTORY = 3  # only the last 3 picture messages are sent to the model again
LESSON_MESSAGES = 10  # lesson turns are short, and the role-play needs its thread
SHORT_TALK = 2000  # quick back and forth (role-play, conversation): up to LESSON_MESSAGES while under this size
LONG_MESSAGE = 4000  # an older message (e.g. a word list) is cut to this many characters
CORRECTIONS = 3000  # characters of earlier corrections for the "my mistakes" exercise
_STEP_OR_POINTS = re.compile(r"(Schritt \d+ von \d+[^\n*]*)|Punkte:\W*(\d+(?:[.,]\d+)?\s*/\s*\d+)")


def active_lesson(history: list[dict]) -> dict | None:
    """Meta of the lesson still running in this chat: the last lesson card, unless its Ergebnis was given."""
    for m in reversed(history):
        if m["kind"] == "assistant" and "Ergebnis" in m["content"] and ("Gesamt" in m["content"]
                                                                   or "Punkte" in m["content"]):
            return None
        if m["kind"] == "lesson":
            return m["meta"] or {}
    return None


def lesson_progress(history: list[dict]) -> str:
    """Steps and scores of the running lesson so far; its older messages are not sent to the model any more."""
    start = max((i for i, m in enumerate(history) if m["kind"] == "lesson"), default=len(history))
    step, scores = "", []
    for m in history[start:]:
        if m["kind"] != "assistant":
            continue
        for label, points in _STEP_OR_POINTS.findall(m["content"]):
            if label:
                step = label.strip(" :*")
            else:
                scores.append(f"{step or 'Schritt ?'}: {points}")
    return "; ".join(([f"last step started: {step}"] if step else []) + scores)


def corrections(history: list[dict]) -> str:
    """The newest corrections in this chat, for the exercise about my own mistakes."""
    lines = [line.strip()[:200] for m in history if m["kind"] == "assistant" for line in m["content"].splitlines()
             if "✏️" in line or "❗" in line or line.strip(" -*").startswith("[·")]
    picked: list[str] = []
    for line in reversed(lines):
        if sum(map(len, picked)) + len(line) > CORRECTIONS:
            break
        picked.insert(0, line)
    return "\n".join(picked)


def _shorten(text: str) -> str:
    if len(text) <= LONG_MESSAGE:
        return text
    return text[:LONG_MESSAGE].rsplit("\n", 1)[0] + "\n[... rest left out]"


def _recent(messages: list[dict]) -> tuple[list[dict], list[str]]:
    """The messages the model gets (the newest one last) and notes about what was left out."""
    talk = [m for m in messages if m["kind"] != "mode"]
    if not talk:
        return [], []
    lesson = next((m for m in reversed(talk) if m["kind"] == "lesson"), None) if active_lesson(talk) is not None else None
    before = talk[:-1]
    count = LESSON_MESSAGES if lesson else HISTORY_MESSAGES
    while count < min(LESSON_MESSAGES, len(before)) and sum(len(m["content"]) for m in before[-count - 2:]) <= SHORT_TALK:
        count += 2  # a message and its answer
    earlier = [{**m, "content": _shorten(m["content"])} for m in before[-count:]] if count else []
    pinned = [lesson] if lesson and lesson is not talk[-1] else []  # the plan stays for the whole lesson
    earlier = [m for m in earlier if not pinned or m["id"] > lesson["id"]]
    while earlier and sum(len(m["content"]) for m in pinned + earlier) > HISTORY_CHAR_BUDGET:
        earlier.pop(0)
    sent = pinned + earlier + talk[-1:]
    first = sent[0]["id"]
    notes = [m["content"] for m in messages if m["kind"] == "mode" and m["id"] < first][-1:]
    task = next((m for m in reversed(talk) if m["kind"] == "task" and m["id"] < first), None)
    if task and not lesson:
        notes.append(f"Earlier in this chat I started this exercise: {(task['meta'] or {}).get('title', '')}")
    return sent, notes


def llm_messages(session: dict, messages: list[dict]) -> list[dict]:
    """What the model gets: the last few messages, not the whole chat. Mode/level notes are folded into the next
    learner message. Pictures are sent again only for the newest IMAGE_HISTORY picture messages."""
    sent, pending = _recent(messages)
    with_images = [m["id"] for m in sent if (m.get("meta") or {}).get("images")][-IMAGE_HISTORY:]
    out: list[dict] = []
    if sent and sent[0]["kind"] == "assistant":  # a chat has to start with the learner
        out.append({"role": "user", "content": "\n".join(f"[{n}]" for n in [*pending, "Older messages left out."])})
        pending = []
    keep = {m["id"]: m for m in sent}
    for m in messages:
        if sent and m["id"] < sent[0]["id"]:
            continue
        if m["kind"] == "mode":
            pending.append(m["content"])
            continue
        m = keep.get(m["id"])
        if not m:
            continue
        if m["kind"] in ("user", "lesson", "task"):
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
    return [{"role": "system", "content": prompts.system_prompt(session["level"])}] + out
