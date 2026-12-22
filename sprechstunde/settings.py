"""Settings, read from environment variables on start (see the README)."""

import os

OLLAMA = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
CHAT_MODEL = os.environ.get("CHAT_MODEL", "qwen4:35b-dflash2-100k")
REASONING = os.environ.get("CHAT_REASONING_EFFORT", "none")
TTS_MODEL = os.environ.get("TTS_MODEL", "phonon:de")
TTS_VOICE = os.environ.get("TTS_VOICE", "default")
STT_MODEL = os.environ.get("STT_MODEL", "mlx-community/whisper-large-v3-turbo")
# Fixed, not detected: Whisper takes accented German for English about as confidently as real English
STT_LANGUAGE = os.environ.get("STT_LANGUAGE", "de")
# How much of the chat goes to the model with each new message. Small, so free services with a token limit work.
HISTORY_MESSAGES = int(os.environ.get("HISTORY_MESSAGES", "4"))
HISTORY_CHAR_BUDGET = int(os.environ.get("HISTORY_CHAR_BUDGET", "9000"))
