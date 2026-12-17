#!/bin/sh
# Start Deutsch Chat on http://127.0.0.1:3002 (needs Ollama running).
cd "$(dirname "$0")" || exit 1
exec .venv/bin/uvicorn server:app --host 127.0.0.1 --port "${PORT:-3002}"
