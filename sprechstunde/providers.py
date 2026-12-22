"""Where Lena's answers come from: Ollama, Groq or any other OpenAI-compatible address.

The choice is saved in data/settings.json. API keys are not in that file: they are in the system keychain (keys.py).
"""

import ipaddress
import json
import os
from dataclasses import dataclass
from urllib.parse import urlsplit

from . import keys, settings
from .paths import SETTINGS_PATH

GROQ_URL = "https://api.groq.com/openai/v1"
GROQ_MODEL = "qwen/qwen3.8-27b"  # can turn thinking off and accepts pictures
NAMES = {"ollama": "Ollama", "groq": "Groq", "custom": "Eigene Adresse"}


@dataclass(frozen=True)
class Provider:
    id: str
    url: str  # with /v1, without a slash at the end
    model: str
    key: str = ""

    @property
    def headers(self) -> dict:
        return {"Authorization": f"Bearer {self.key}"} if self.key else {}

    def thinking(self, effort: str) -> dict:
        """The request fields for `effort` (none, low, high) that this provider understands."""
        if not effort:
            return {}
        if self.id == "groq":
            if "gpt-oss" in self.model:  # always thinks
                return {"reasoning_effort": "low" if effort == "none" else effort}
            if not self.model.startswith("qwen/"):
                return {}
            # without "parsed" the thoughts would be part of the answer
            return {"reasoning_effort": effort, **({} if effort == "none" else {"reasoning_format": "parsed"})}
        return {"reasoning_effort": effort}


def load() -> dict:
    """The saved choice, filled up with defaults. Environment variables win."""
    try:
        saved = json.loads(SETTINGS_PATH.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        saved = {}
    ollama = {"url": settings.OLLAMA, "model": settings.CHAT_MODEL, **saved.get("ollama", {})}
    if "OLLAMA_URL" in os.environ:
        ollama["url"] = settings.OLLAMA
    if "CHAT_MODEL" in os.environ:
        ollama["model"] = settings.CHAT_MODEL
    return {
        "provider": saved.get("provider") if saved.get("provider") in NAMES else "ollama",
        "ollama": ollama,
        "groq": {"model": GROQ_MODEL, **saved.get("groq", {}), "url": GROQ_URL},
        "custom": {"url": "", "model": "", **saved.get("custom", {})},
    }


def save(provider: Provider) -> None:
    data = load()
    data["provider"] = provider.id
    data[provider.id] = {"url": provider.url.removesuffix("/v1") if provider.id == "ollama" else provider.url,
                         "model": provider.model}
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    part = SETTINGS_PATH.with_suffix(".part")
    part.write_text(json.dumps(data, indent=2, ensure_ascii=False))
    part.replace(SETTINGS_PATH)


def current() -> Provider:
    data = load()
    return build(data["provider"], data[data["provider"]]["url"], data[data["provider"]]["model"])


def ollama_url() -> str:
    """Ollama's address without /v1. The German voice uses it with every provider."""
    return load()["ollama"]["url"]


def build(provider: str, url: str, model: str, key: str = "") -> Provider:
    """Checks the values (ValueError with a text for the page). Without `key`, the saved key of this address is used."""
    if provider not in NAMES:
        raise ValueError("Unbekannter Anbieter.")
    if provider == "groq":
        url = GROQ_URL
    url = url.strip().rstrip("/")
    if provider == "ollama":
        url = (url or settings.OLLAMA).removesuffix("/v1") + "/v1"
    url = url.removesuffix("/chat/completions")
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        parts.port  # noqa: B018 - raises ValueError for a bad port
    except ValueError:
        host = ""
    if not host or parts.scheme not in ("http", "https") or parts.username or parts.query or parts.fragment:
        raise ValueError("Die Adresse muss so aussehen: https://api.example.com/v1")
    if parts.scheme == "http" and not _at_home(host):
        raise ValueError("Diese Adresse braucht https://, sonst kann jeder im Netz mitlesen.")
    key = "" if provider == "ollama" else key.strip() or keys.get(url)
    if any(c.isspace() or ord(c) > 126 for c in key):
        raise ValueError("Der API-Schlüssel enthält ungültige Zeichen. Kopiere ihn noch einmal.")
    return Provider(provider, url, model.strip(), key)


def _at_home(host: str) -> bool:
    """This computer or the home network."""
    if host == "localhost" or host.endswith((".localhost", ".local")):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback
