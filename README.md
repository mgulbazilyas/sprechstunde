# Deutsch Chat

A simple German practice chat for A2-B1 learners. Everything runs on this Mac.

- **💬 Chat mode:** written chat with fuller answers and grammar explanations.
- **🎙️ Conversation mode:** the mic stays on, live text appears while you speak, and Lena replies short and reads her answers aloud. You can still type.
- **Switching modes** in the middle of a chat adds a note to the history, such as "From now on we are in conversation mode…". The tutor follows the latest note.
- **Sending:** Enter sends. If you tick *Automatisch senden*, your spoken text is sent after the pause you choose (2-8 s), so a short stop to think does not send a half sentence.
- **Corrections:** each German message gets a "✏️ Besser:" line plus up to 3 short fixes in English. ❗ marks a serious mistake and · a small one.
- **📘 Lektionen:** 15 A2 and 16 B1 lessons. Each gives a short explanation, then a role-play in the chat. Type or say "stop" to end the role-play and get feedback.
- **Level limit:** the tutor uses your level and at most one level above. The grammar inventory per level is in `data/lessons.json`.

## Start and stop

Needs Ollama running with the chat model and `phonon:de`.

```bash
cd ~/Documents/github/deutsch-chat && ./run.sh
```

Then open http://127.0.0.1:3002 in Chrome or Safari and allow the microphone. Ctrl-C stops it. The first start takes about 45 s while Whisper loads.

## Settings (environment variables)

| Variable | Default |
|---|---|
| `CHAT_MODEL` | `qwen4:35b-dflash2-100k` |
| `CHAT_REASONING_EFFORT` | `none` (no thinking, fast) |
| `TTS_MODEL` | `phonon:de` (Ollama) |
| `STT_MODEL` | `mlx-community/whisper-large-v3-turbo` (local, Apple GPU) |
| `OLLAMA_URL` | `http://127.0.0.1:11434` |
| `PORT` | `3002` |

## Files

- `prompts.py`: tutor rules, modes, level limits and the lesson request text.
- `data/lessons.json`: lessons and the per-level grammar inventory. Sources are listed inside.
- `static/live.js`: live transcription, ported from STT-evaluation.
- `data/chat.db`: your chats (SQLite).

To move to B2/C1 later, add B2/C1 lessons to `data/lessons.json`, add the levels to `SELECTABLE_LEVELS` in `prompts.py`, and fill in a C1 inventory.
