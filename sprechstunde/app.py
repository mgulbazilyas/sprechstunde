"""Puts the parts together. Start it with run.sh or `uvicorn server:app`."""

import asyncio

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from . import speech
from .paths import STATIC
from .routes import chat, explain, pages, sessions
from .routes import settings as settings_routes
from .routes import speech as speech_routes

app = FastAPI(title="Sprechstunde")
for part in (sessions, chat, speech_routes, explain, settings_routes, pages):
    app.include_router(part.router)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.on_event("startup")
async def warm_up():
    asyncio.get_running_loop().run_in_executor(None, speech.warm_up)
