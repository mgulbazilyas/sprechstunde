# Sprechstunde

A local German speaking tutor for A2–B1 learners. You chat or talk with **Lena**, who corrects every sentence, keeps the conversation going and never uses German more than one level above yours. Everything runs on your own Mac: the language model, speech recognition and the German voice. No cloud account and no API key are needed.


![Conversation mode: Lena corrects the sentence, then keeps the conversation going. Live speech-to-text appears above the input.](docs/screenshots/conversation.png)

## Features

- **Two modes in one chat.**
  - 💬 **Chat** gives full answers with grammar explanations.
  - 🎙️ **Gespräch** keeps the mic on, shows live text while you speak, and Lena answers in 1–3 short spoken sentences. You can still type.
  - Switching modes in the middle of a chat adds a note to the history, and Lena follows the latest one.
  - Lena keeps your wishes about her answers ("vocabulary above the sentences", "sentences in English") for the whole chat.
- **Corrections that teach.** Every German message gets a "✏️ Besser:" line plus up to three short fixes in English: ❗ marks a serious mistake, · a small one.
- **Live speech-to-text** with Whisper large-v3-turbo on the Apple GPU (MLX). Grey text appears while you speak, and each phrase is committed when you pause.
- **Mic sensitivity:** keyboard taps are ignored, and you choose how loud your voice must be (⚙️ Einstellungen), so murmuring is not written down.
- **Auto-send** after a pause you choose (2–8 s), so stopping to think doesn't send half a sentence. Or turn it off and press Enter (a single line only; several lines are sent with **Senden**).
- **German voice** (Ollama `phonon:de`):
  - Every reply has a ▶ button, and any selected text gets a floating ▶ button.
  - Speed goes from 1× down to 0.6×, with the pitch kept the same.
- **📷 Pictures:** attach a photo with 📷, paste it or drag it in. Lena reads German text in it (signs, letters, forms, homework) and explains it, or names what she sees with der/die/das and asks you about it. Your chat model needs vision.
- **🔤 Wörterbuch:** a local German dictionary (92,000 words from Wiktionary) with article, plural, verb forms and meanings. It also finds inflected forms (*ging* → *gehen*, *Häusern* → *Haus*). Select a word and tap 🔤, or open it from the sidebar. The dictionary also:
  - checks every table Lena writes: wrong articles, plurals and Perfekt forms are fixed (✔︎), and words it can't find are marked ❔. Compounds take their gender from the last part (*Zitronengras* → das).
  - gives the model reliable facts for corrections and for 🔍 Satz erklären.
- **🔍 Satz erklären** opens a window that explains any sentence: the correction, an English translation, a mistakes table, a word-by-word table (base form, case and why, tense), sentence structure and tips.
- **🧩 Übungen:** ten exercise types, each with an optional topic:
  - the types: dialog, role-play, Redemittel, vocabulary, complete vocabulary list, reading text, mini quiz, translation drill, writing task, practise my mistakes
  - 32 topics ranked by how much a foreign student in Germany needs them: Supermarkt, WG, Wohnungssuche, Bürgeramt, Arzt, Sprechstunde beim Professor, Referat…
- **📘 Lektionen:** 15 A2 and 16 B1 lessons, or your own topic, run like a class: 5, 15 or 30 minutes, taught one step at a time with graded checks in the middle, a role-play, a final test and a result with points, percentage and German school grade (a score badge in the header keeps the running total). Thinking can be set to off, low or high per lesson. Sentence connectors (weil, dass, obwohl, damit, nachdem…) are covered across both levels.
- **Level limit.** Lena uses your level and at most one level above. A grammar inventory per level from A1 to B2 is included.
- **The model's thinking** is shown in a collapsible box for exercises that use it.
- **Chats are saved** in a local SQLite database.
- **Works on phones** too: a slide-in menu and full-screen windows.

## Screenshots

| | |
|---|---|
| ![Satz erklären: correction, translation, mistakes and a word-by-word table](docs/screenshots/explain.png) | ![A lesson on weil and denn with a role-play at the doctor's](docs/screenshots/lesson.png) |
| **🔍 Satz erklären:** correction, translation, mistakes and a word-by-word table | **📘 Lektion:** a short explanation, then a role-play |
| ![Ten exercise types](docs/screenshots/exercises.png) | ![Ranked topics for student life](docs/screenshots/topics.png) |
| **🧩 Übungen:** ten exercise types | **Topics,** ranked by how much a student needs them |
| ![A model dialog: returning bottles for Pfand](docs/screenshots/dialog.png) | ![Phone layout](docs/screenshots/phone-chat.png) |
| **🗣️ Dialog erstellen:** key phrases with English notes | **On a phone** |

## Requirements

- A Mac with Apple Silicon. Speech recognition uses [mlx-whisper](https://github.com/ml-explore/mlx-examples/tree/main/whisper); everything else runs anywhere.
- [Ollama](https://ollama.com) with:
  - a chat model. Developed with a 35B Qwen model, but any good multilingual model works; choose it in ⚙️ Einstellungen.
  - the German voice: `ollama pull phonon:de`
- Python 3.11+ and `ffmpeg`.

## Setup

```bash
git clone https://github.com/mgulbazilyas/sprechstunde.git
cd sprechstunde
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python scripts/build_dictionary.py   # downloads ~100 MB of Wiktionary data, builds data/dictionary.db (~140 MB, about 30 s)
./run.sh
```

Open http://127.0.0.1:3002 and allow the microphone. The first start downloads the Whisper model (about 1.6 GB) and takes a minute. Then open ⚙️ Einstellungen and choose who answers.

### Settings

**⚙️ Einstellungen** in the sidebar holds your level, the speaking speed, the mic options and who answers:

- **Ollama:** runs on your computer, pick any installed model.
- **Groq:** free with limits. Get a key at [console.groq.com/keys](https://console.groq.com/keys).
- **Eigene Adresse:** any OpenAI-compatible base URL.

With Groq or your own address, your messages and pictures are sent to that service. The API key is saved in the system keychain (Mac Keychain, Windows Credential Manager), only for the address you entered it for, and is never sent back to the page. Who answers can be changed only on the computer that runs the app (`http://127.0.0.1:3002`), not through a shared link. The German voice still comes from Ollama.

Advanced options are environment variables. They win over the saved settings:


| Variable | Default | |
|---|---|---|
| `CHAT_MODEL` | `qwen4:35b-dflash2-100k` | fixes the Ollama model |
| `CHAT_REASONING_EFFORT` | `none` | thinking for normal replies (`none` keeps them fast) |
| `HISTORY_MESSAGES` | `4` | earlier messages sent with each new one (short ones: up to 10); the chat itself is always saved in full |
| `HISTORY_CHAR_BUDGET` | `9000` | most characters of earlier messages sent; raise both for a local model with a big context |
| `TTS_MODEL` | `phonon:de` | German text-to-speech in Ollama |
| `STT_MODEL` | `mlx-community/whisper-large-v3-turbo` | MLX Whisper model |
| `OLLAMA_URL` | `http://127.0.0.1:11434` | fixes the Ollama address |
| `PORT` | `3002` | |
| `DB_PATH` | `data/chat.db` | where chats are saved (pictures go in `uploads/` next to it) |
| `DICT_PATH` | `data/dictionary.db` | the built dictionary (the app works without it) |

### Share it with a friend

With [cloudflared](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/) installed:

```bash
cloudflared tunnel --url http://localhost:3002
```

Send them the `https://…trycloudflare.com` link it prints. The app has no login: everyone with the link shares the same chats and uses your Mac's model.

## Customising

| File | What it holds |
|---|---|
| `sprechstunde/prompts.py` | Tutor rules, modes, level limits, the explain-a-sentence prompt |
| `data/lessons.json` | Lessons and the per-level grammar inventory (sources listed inside) |
| `data/exercises.json` | Exercise types and ranked topics; add `"reasoning_effort": "low"` to make one think first |
| `static/live.js` | Live transcription (voice detection, phrase cutting) |

To support B2/C1, add lessons for those levels and extend `SELECTABLE_LEVELS` in `sprechstunde/prompts.py`.

The server code is in `sprechstunde/` (`server.py` only starts it). Test it without any models: `.venv/bin/python -m unittest discover -s tests`

## Credits

- **Lesson plan:** built from the Goethe-Zertifikat A2 exam description, the DVV (Volkshochschule) A2/B1 grammar lists, and the tables of contents of *Menschen* and *Schritte international*. The lessons are summaries, not copies.
- **Bundled libraries:** [marked](https://github.com/markedjs/marked) (MIT) and [DOMPurify](https://github.com/cure53/DOMPurify) (Apache-2.0 / MPL-2.0) in `static/vendor/`.
- **Speech recognition:** [Whisper](https://github.com/openai/whisper) via MLX.
- **Voice:** phonon via Ollama.
- **Dictionary:** [Wiktionary](https://en.wiktionary.org) data extracted by [kaikki.org / wiktextract](https://kaikki.org/dictionary/German/) (CC BY-SA 4.0). It is downloaded and built locally by `scripts/build_dictionary.py` and is not part of this repository.

The language model can make mistakes. Check anything important against a dictionary or a teacher.

## License

[MIT](LICENSE)
