"""Turns a saved chat into the messages the model gets."""

from . import prompts
from .pictures import image_part
from .settings import HISTORY_CHAR_BUDGET

IMAGE_HISTORY = 3  # only the last 3 picture messages are sent to the model again


def active_lesson(history: list[dict]) -> dict | None:
    """Meta of the lesson still running in this chat: the last lesson card, unless its Ergebnis was given."""
    for m in reversed(history):
        if m["kind"] == "assistant" and "Ergebnis" in m["content"] and ("Gesamt" in m["content"]
                                                                   or "Punkte" in m["content"]):
            return None
        if m["kind"] == "lesson":
            return m["meta"] or {}
    return None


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
