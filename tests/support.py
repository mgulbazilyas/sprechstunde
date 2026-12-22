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

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


class FakeLLM(BaseHTTPRequestHandler):
    requests: list[dict] = []  # every body the app sent: {"path", "body"}
    deltas: list[dict] = [{"content": "Hallo!"}]  # what the next chat request streams back
    status = 200
    breaks_off = False  # drop the connection in the middle of the answer

    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeLLM.requests.append({"path": self.path, "body": body})
        if FakeLLM.status != 200:
            return self._send(FakeLLM.status, "application/json", b'{"error": "no such model"}')
        if self.path.endswith("/audio/speech"):
            return self._send(200, "audio/wav", b"RIFFfake")
        lines = [f"data: {json.dumps({'choices': [{'delta': d}]})}\n\n" for d in FakeLLM.deltas]
        if FakeLLM.breaks_off:
            self.close_connection = True
            return self._send(200, "text/event-stream", "".join(lines).encode(), extra_length=100)
        self._send(200, "text/event-stream", ("".join(lines) + "data: [DONE]\n\n").encode())

    def _send(self, status, content_type, data, extra_length=0):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data) + extra_length))
        self.end_headers()
        self.wfile.write(data)

    @classmethod
    def reset(cls):
        cls.requests, cls.deltas, cls.status, cls.breaks_off = [], [{"content": "Hallo!"}], 200, False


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
os.environ["OLLAMA_URL"] = f"http://127.0.0.1:{_llm.server_port}"
sys.modules["mlx_whisper"] = types.SimpleNamespace(transcribe=FakeWhisper.transcribe)


def events(response) -> list[dict]:
    """The server-sent events of a streaming answer."""
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
