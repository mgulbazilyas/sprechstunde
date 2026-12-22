"""Where files live."""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"
CONTENT = ROOT / "data"  # lessons.json and exercises.json, part of the repository
DB_PATH = Path(os.environ.get("DB_PATH", ROOT / "data" / "chat.db"))
SETTINGS_PATH = DB_PATH.parent / "settings.json"  # provider and model, never the API key
UPLOAD_DIR = DB_PATH.parent / "uploads"  # pictures sent in chats
DICT_PATH = Path(os.environ.get("DICT_PATH", ROOT / "data" / "dictionary.db"))
