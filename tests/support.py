"""Test setup: temporary data folder, a fake OpenAI-compatible server and a fake Whisper. No models needed.

Import this before `server`; it sets the environment the app reads on import.
"""

import json
import os
import sys
import tempfile
import threading
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import keyring
from keyring.backend import KeyringBackend
from keyring.errors import PasswordDeleteError

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


class FakeLLM(BaseHTTPRequestHandler):
    requests: list[dict] = []  # every body the app sent: {"path", "body"}
    deltas: list[dict] = [{"content": "Hallo!"}]  # what the next chat request streams back
    status = 200
    no_thinking = False  # refuse requests with reasoning_effort
    breaks_off = False  # drop the connection in the middle of the answer

    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeLLM.requests.append({"path": self.path, "body": body, "key": self.headers.get("Authorization")})
        if FakeLLM.no_thinking and "reasoning_effort" in body:
            return self._send(400, "application/json", b'{"error": {"message": "unknown field reasoning_effort"}}')
        if FakeLLM.status != 200:
            return self._send(FakeLLM.status, "application/json", b'{"error": "no such model"}')
        if self.path.endswith("/audio/speech"):
            return self._send(200, "audio/wav", b"RIFFfake")
        lines = [f"data: {json.dumps({'choices': [{'delta': d}]})}\n\n" for d in FakeLLM.deltas]
        if FakeLLM.breaks_off:
            self.close_connection = True
            return self._send(200, "text/event-stream", "".join(lines).encode(), extra_length=100)
        self._send(200, "text/event-stream", ("".join(lines) + "data: [DONE]\n\n").encode())

    def do_GET(self):
        FakeLLM.requests.append({"path": self.path, "body": None, "key": self.headers.get("Authorization")})
        data = {"models": [{"name": "b", "capabilities": ["completion"]}, {"name": "voice", "capabilities": ["speech"]}],
                "data": [{"id": "z"}, {"id": "a"}]}
        self._send(200, "application/json", json.dumps(data).encode())

    def _send(self, status, content_type, data, extra_length=0):
        self.send_response(status)
        if status == 429:
            self.send_header("Retry-After", "110")
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data) + extra_length))
        self.end_headers()
        self.wfile.write(data)

    @classmethod
    def reset(cls):
        cls.requests, cls.deltas, cls.status, cls.breaks_off = [], [{"content": "Hallo!"}], 200, False
        cls.no_thinking = False


class FakeKeychain(KeyringBackend):
    priority = 1
    saved: dict = {}

    def get_password(self, service, username):
        return self.saved.get((service, username))

    def set_password(self, service, username, password):
        self.saved[service, username] = password

    def delete_password(self, service, username):
        if self.saved.pop((service, username), None) is None:
            raise PasswordDeleteError()


keyring.set_keyring(FakeKeychain())  # never touch the real one


class FakeWhisper:
    segments: list[dict] = []
    calls: list[dict] = []

    @staticmethod
    def transcribe(audio, **options):
        FakeWhisper.calls.append(options)
        return {"text": "".join(s["text"] for s in FakeWhisper.segments), "segments": FakeWhisper.segments}


def segment(text, avg_logprob=-0.4, compression_ratio=1.2):
    return {"text": text, "avg_logprob": avg_logprob, "compression_ratio": compression_ratio}


_llm = ThreadingHTTPServer(("127.0.0.1", 0), FakeLLM)
threading.Thread(target=_llm.serve_forever, daemon=True).start()

DATA = Path(tempfile.mkdtemp(prefix="sprechstunde-test-"))
for name in ("CHAT_MODEL", "CHAT_REASONING_EFFORT", "TTS_MODEL", "TTS_VOICE", "STT_MODEL", "STT_LANGUAGE",
             "HISTORY_CHAR_BUDGET"):
    os.environ.pop(name, None)
os.environ["DB_PATH"] = str(DATA / "chat.db")
os.environ["DICT_PATH"] = str(DATA / "missing.db")
LLM_URL = os.environ["OLLAMA_URL"] = f"http://127.0.0.1:{_llm.server_port}"
sys.modules["mlx_whisper"] = types.SimpleNamespace(transcribe=FakeWhisper.transcribe)


def events(response) -> list[dict]:
    """The server-sent events of a streaming answer."""
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
