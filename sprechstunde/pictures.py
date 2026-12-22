"""Pictures the learner sends in a chat."""

import base64
import uuid

from fastapi import HTTPException

from .paths import UPLOAD_DIR

MAX_IMAGES_PER_MESSAGE = 4
MAX_IMAGE_BYTES = 8 * 1024 * 1024
IMAGE_TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/gif": "gif"}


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
