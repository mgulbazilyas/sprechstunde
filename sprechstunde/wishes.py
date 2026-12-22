"""Keeps the learner's wishes about the answers ("words above the sentences, no translations") alive in a long chat.

The model gets the whole chat, but it forgets such wishes after a few turns, and a general reminder does not help.
So the wishes are collected in one short extra request and repeated next to the newest message. That request is
made only after a message that sounds like a wish; its result is saved with that message.
"""

import json
import logging
import re

import httpx

from . import llm, prompts
from .storage import q

log = logging.getLogger("uvicorn.error")

# talks about sentences, words, language, format or length; longer messages are exercise answers
_WISH = re.compile(r"\b(s[aä]tze?n?|sentences?|vo[ck]ab\w*|w[oö]rte?r?n?|words?|translat\w*|übersetz\w*|english|englisch\w*|"
                   r"formats?|lists?|listen?|tabellen?|tables?|kürzer\w*|shorter|länger\w*|longer|examples?|beispiele?n?|"
                   r"explain|erklär\w*|explanations?|correct\w*|korr\w*|answers?|antworte\w*)\b", re.I)
_MAX_WISH = 300


def _sounds_like_wish(m: dict) -> bool:
    return m["kind"] == "user" and len(m["content"]) <= _MAX_WISH and bool(_WISH.search(m["content"]))


async def standing_wishes(history: list[dict]) -> str:
    """The wishes from the messages before the newest one, as short lines, or "" if there are none."""
    earlier = [m for m in history[:-1] if m["kind"] == "user"]
    asked = [i for i, m in enumerate(earlier) if _sounds_like_wish(m)]
    if not asked:
        return ""
    last = earlier[asked[-1]]
    meta = last["meta"] or {}
    if "wishes" in meta:
        return meta["wishes"]
    try:
        wishes = await _collect([earlier[i] for i in asked[-12:]])  # only these: the rest is exercise answers
    except (llm.LLMError, httpx.HTTPError) as exc:  # answer without them; the next message tries again
        log.warning("collecting the learner's wishes failed: %s", exc)
        return ""
    q("UPDATE messages SET meta=? WHERE id=?", (json.dumps({**meta, "wishes": wishes}), last["id"]))
    return wishes


async def _collect(messages: list[dict]) -> str:
    lines = [f"{i}. {' '.join(m['content'].split())}" for i, m in enumerate(messages, 1)]
    request = [{"role": "system", "content": prompts.WISHES_PROMPT}, {"role": "user", "content": "\n".join(lines)}]
    text = ""
    async for event in llm.stream(request, temperature=0, effort="none", timeout=30):
        text += event.get("delta", "")
    return "\n".join(line.strip() for line in text.splitlines() if line.strip().startswith("- "))[:800]
