"""Dictionary lookups and the "Satz erklären" window."""

from contextlib import aclosing

import httpx
from fastapi import APIRouter, HTTPException, Request

from .. import dictionary as wb
from .. import llm, prompts
from ..settings import REASONING
from ..sse import event_stream

router = APIRouter()


@router.get("/api/dict")
def dict_lookup(q: str):
    """Look a word up in the local dictionary (also inflected forms: ging -> gehen)."""
    if not wb.available():
        raise HTTPException(503, "Dictionary not built. Run: python scripts/build_dictionary.py")
    return {"query": q, "entries": wb.lookup(q[:60])}


@router.post("/api/explain")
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
    messages = [
        {"role": "system", "content": prompts.explain_prompt(level)},
        {"role": "user", "content": text + (
            f"\n\n[Dictionary facts (Wiktionary). Trust these for articles, plurals, base forms and Perfekt; "
            f"where a word has two readings, use the one that fits the sentence:\n{facts}]" if facts else "")},
    ]

    async def answer():
        try:
            async with aclosing(llm.stream(messages, temperature=0.2, effort=effort, timeout=600)) as events:
                async for event in events:
                    yield event
        except llm.LLMError as exc:
            yield {"error": str(exc)}
            return
        except httpx.HTTPError as exc:
            yield {"error": f"LLM unreachable: {exc}"}
            return
        yield {"done": True}

    return event_stream(answer())
