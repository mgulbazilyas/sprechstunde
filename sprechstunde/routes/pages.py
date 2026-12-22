"""The page itself and the pictures in chats."""

import re

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from ..paths import STATIC, UPLOAD_DIR

router = APIRouter()


@router.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@router.get("/uploads/{name}")
def upload(name: str):
    if not re.fullmatch(r"[0-9a-f]{32}\.(jpg|png|webp|gif)", name) or not (UPLOAD_DIR / name).exists():
        raise HTTPException(404, "not found")
    return FileResponse(UPLOAD_DIR / name)


@router.get("/live-capture-worklet.js")
def worklet():
    return FileResponse(STATIC / "live-capture-worklet.js", media_type="text/javascript")
