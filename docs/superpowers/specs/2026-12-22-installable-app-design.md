# Sprechstunde as an installable app: design

Status: approved by the owner on 2026-12-22, on the condition that the existing HTML changes very little. Nothing here is built yet.

## Why

Sprechstunde helps beginners practise German, but today it needs an Apple Silicon Mac, a terminal, Ollama and a large local model. Students who are not technical should be able to download it, paste a free API key and start.

## Goals

- A Windows installer and a Mac `.dmg` on the GitHub releases page.
- Everything is configured inside the app: provider, API key, base URL, model. No terminal, no environment variables.
- Two built-in providers, **Groq** and **Ollama**, plus **Custom** (any OpenAI-compatible base URL).
- The same look and features as now: chat, conversation, lessons, exercises, dictionary, explain, pictures.
- Smaller code files with clear jobs on the server side.
- **Very few changes to the existing page (owner's condition).** `index.html` only gets additions: one ⚙️ button and one dialog, used for both the first-start setup and the settings. Layout, styles and existing elements stay as they are.

## Not goals

- No accounts, no hosting, no shared API key inside the app.
- No Gemini or OpenRouter presets. They can still be entered under Custom, under the provider's own terms.
- No Linux package (the source version keeps working), no phone app, no automatic updates, no Intel Mac build in the first release.

It would be a failure if a student has to open a terminal, if existing chats are lost, or if an API key can leak.

## Approaches considered

1. **Own app window (chosen).** Python server inside a native window (pywebview), packaged with PyInstaller. Feels like a normal program. Main risk: microphone access in the embedded browser.
2. **Installed app that opens the normal browser.** Safest for the microphone, more confusing for beginners. This is the fallback if step 1 below fails.
3. **Hosted website.** Nothing to install, but it needs paid hosting and makes the owner responsible for students' data.

## What the student sees

First start:

    Willkommen bei Sprechstunde
    1. Wie soll Lena antworten?   (•) Groq, kostenlos   ( ) Ollama   ( ) Eigene Adresse
       API-Schlüssel [______________]   [Schlüssel holen ↗]   [Verbindung testen]  ✓ funktioniert
    2. Sprache herunterladen      [Herunterladen]  Spracherkennung, Stimme, Wörterbuch
    3. Dein Niveau                A2 / B1
                                                                    [Loslegen]

Each step has a short English line under the German one. Step 2 can be skipped: typing works without it, and the mic, voice and dictionary buttons offer the download later. A ⚙️ Einstellungen button in the sidebar opens the same options again.

Errors are plain sentences: wrong key, no internet, Ollama not running, model not found, limit reached ("Dein kostenloses Limit ist erreicht. Weiter geht es in etwa 2 Minuten.", using Groq's `retry-after`).

## Providers

| | Groq | Ollama | Custom |
|---|---|---|---|
| Base URL | `https://api.groq.com/openai/v1` (fixed) | `http://127.0.0.1:11434/v1` (editable) | typed by the user |
| Key | required | none | optional |
| Model | suggested, changeable | list of installed models | list from `/models`, or typed |

- Proposed Groq model: `qwen/qwen3.8-27b`. It accepts pictures and can turn thinking off (`reasoning_effort: none`). `openai/gpt-oss-120b` is the second suggestion; it always thinks and has no picture input. The German quality of both must be compared before the default is fixed.
- The thinking choice in lessons is mapped per provider and left out where a server rejects it.
- "Verbindung testen" sends one tiny chat request, so it proves that the key, address and model work together.

### Groq's free limits

Groq's page lists, per model: 10 requests and 8,000 tokens a minute, 100 requests and 200,000 tokens a day. It notes that exact limits are shown in each account.

Our system prompt alone is about 3,100 tokens (estimated), and history may currently grow to 60,000 characters (roughly 17,000 tokens). So as it is, long chats would be refused, and a day would end after roughly 40 messages. Therefore:

- History budget per provider: small for Groq (whole request about 6,000 tokens, leaving room for the answer), unchanged for Ollama. Older messages stay visible but are no longer sent. A running lesson always keeps its lesson instructions.
- A shorter system prompt for Groq, target about 1,500 tokens, checked against the same example chats as the full one.
- Groq caches repeated prompt beginnings, and cached tokens do not count towards the limits, but only for the `gpt-oss` models. This is a real advantage of `gpt-oss-120b` over Qwen and part of the comparison. The fixed part of the prompt therefore comes first.
- Long tasks (30-minute lessons, full vocabulary lists) are tested on Groq. If one does not fit, it is split into steps.

## Speech on the computer

Speech stays local with every provider, so it costs no API requests and the recordings never leave the computer. One library, `sherpa-onnx` (Apache 2.0, Windows and Mac), does both jobs.

| | Default | For slow computers |
|---|---|---|
| Recognition | Whisper large-v3-turbo, 564 MB download, the same model as now | Whisper base, 208 MB download, clearly less accurate |
| Voice | Piper `de_DE-thorsten`, 21-116 MB | same |

- German stays fixed, as decided.
- Live grey text needs a fast computer. The app times one short clip after the download; if it is too slow, it transcribes only when the student pauses.
- The mic sensitivity menu, the tap filter and the filters against invented text are kept.
- When run from source on an Apple Silicon Mac, MLX Whisper and the Ollama voice remain available, so the current setup does not get worse.
- The dictionary is not in the repository. The ready-made database is attached to the release as a separate file with its CC BY-SA 4.0 attribution and downloaded by the app.
- Every download has a fixed SHA-256 checksum, shows progress and can be resumed.

## Structure

    sprechstunde/
      app.py          FastAPI app, wiring
      settings.py     load and save settings, defaults, environment overrides
      keys.py         API key in the system keychain
      paths.py        where data lives (source checkout or installed app)
      providers.py    Groq / Ollama / custom: URL, headers, thinking, history budget, error texts
      storage.py      SQLite chats and pictures
      speech/         recognition and voice engines
      downloads.py    speech models and dictionary
      routes/         chat, explain, speech, dictionary, settings
      prompts.py, dictionary.py   as now
      desktop.py      window, single instance, free port
    static/           as now; app.js stays one file, new code goes into settings.js
    packaging/        PyInstaller, Windows installer (Inno Setup), dmg

The two copies of the streaming code (chat and explain) become one. The page stays plain JavaScript without a build step. `./run.sh`, the current environment variables and the existing `data/` folder keep working; environment variables win over saved settings.

Installed app data goes to `%LOCALAPPDATA%\Sprechstunde` or `~/Library/Application Support/Sprechstunde`. Uninstalling leaves the chats there.

## Safety

- The key is stored in Windows Credential Manager or the Mac Keychain. It is never sent to the page, logged, or written to the settings file. The page only learns whether a key is set.
- The key belongs to one base URL. Changing the address asks for the key again, so it cannot be sent to a different server.
- Plain `http://` is accepted only for this computer or the home network, with a warning when a key is set.
- The server listens on `127.0.0.1` only, checks the Host and Origin headers, and the app window uses a random token per start, so other websites cannot use it. The source version keeps its phone access through a tunnel: extra host names are allowed with an environment variable, and the settings page is then read-only from outside.
- The setup says clearly that typed messages and pictures go to the chosen provider.

## Release

- GitHub Actions builds and tests on Windows and Mac runners when a version tag is pushed, and creates a **draft** release. Publishing it stays a manual click by the owner.
- The first release is an unsigned test version (`v0.1.0-beta.1`) with a picture guide in English and German for the Windows and Mac warnings, and checksums.
- Signing is decided after the test: Apple Developer Program for Mac; SignPath (free for accepted open-source projects) or the Microsoft Store for Windows.
- Licences of all bundled parts are listed in the app. The speech library contains espeak-ng (GPL), so its licence and source link must ship with the installers; this is checked before the first release.

## Order of work

1. **Throwaway test:** microphone, audio playback and speed inside a packaged window on Mac and Windows. Decides between approach 1 and 2.
2. Split the code, no change in behaviour. Automated tests for chat, lessons and speech filters come first.
3. Settings, providers, keychain, first-start setup, Groq limits.
4. Local speech and downloads for both systems.
5. Installers, picture guide, draft release.

Each step leaves a working app.

## How we know it works

- Automated tests with a fake OpenAI-compatible server: streaming, wrong key, limit reached, missing model, history budget, key never in responses or logs.
- A real Groq key (entered by the owner in the app) for a chat, a 5- and a 30-minute lesson, one exercise and one picture.
- Speech compared with the current version on the same test clips.
- One person who is not technical installs it on a Windows PC and on a Mac, without help, and reaches the first reply in under 10 minutes plus download time.

## Needed from the owner

- A free Groq key for testing, typed into the app, not into chat.
- Someone with a real Windows PC.
- Later: a decision on the Apple account.
