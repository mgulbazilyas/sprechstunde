import { LiveSession, MIC_GATES } from "/static/live.js";
import { marked } from "/static/vendor/marked.esm.js";
import DOMPurify from "/static/vendor/purify.js";
import { initSettings } from "/static/settings.js";

marked.setOptions({ gfm: true, breaks: true });

const $ = (s) => document.querySelector(s);
const el = (tag, cls, text) => {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
};
const prefs = JSON.parse(localStorage.getItem("prefs") || "{}");
const savePrefs = () => localStorage.setItem("prefs", JSON.stringify(prefs));
prefs.voice ??= { chat: false, conversation: true };
prefs.autoSend ??= false;
prefs.autoDelay ??= "3";
prefs.micGate ??= "normal";

/** Phones and tablets: no auto-focus (it pops up the keyboard), selection buttons at the bottom edge, away from the native menu. */
const isTouch = matchMedia("(pointer: coarse)").matches;
const autoFocus = (node) => { if (!isTouch) node?.focus(); };

const state = { pendingImages: [], config: null, sessions: [], current: null, busy: false, live: null, lastCommitAt: 0, lastKeyAt: 0 };

// ------------------------------------------------------------------ api
const api = async (path, opts = {}) => {
  const r = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
  return r.json();
};

// ------------------------------------------------------------------ rendering
/** Render a reply as Markdown (sanitized), then mark [English notes] and the ✏️ correction line. */
function renderReply(node, text) {
  node.innerHTML = DOMPurify.sanitize(marked.parse(text));
  const walker = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
  const texts = [];
  while (walker.nextNode()) texts.push(walker.currentNode);
  for (const t of texts) {
    const v = t.nodeValue;
    if (!/\[[^\]]+\]/.test(v) || t.parentElement.closest("code, pre")) continue;
    const frag = document.createDocumentFragment();
    let last = 0;
    v.replace(/\[[^\]]+\]/g, (m, off) => {
      frag.append(v.slice(last, off), el("span", "note", m));
      last = off + m.length;
    });
    frag.append(v.slice(last));
    t.replaceWith(frag);
  }
  node.querySelectorAll("p, li").forEach((p) => /^\s*✏️/.test(p.textContent) && p.classList.add("fix"));
}

function renderMessage(m) {
  if (m.kind === "mode") {
    const label = m.meta?.mode === "conversation" ? "🎙️ Gesprächsmodus: kurze Antworten"
      : m.meta?.mode === "chat" ? "💬 Chatmodus: ausführliche Antworten"
      : m.meta?.level ? `Niveau: ${m.meta.level}` : m.content;
    return el("div", "divider", label);
  }
  if (m.kind === "lesson") {
    const c = el("div", "lesson-card");
    const min = m.meta?.minutes ?? 5;
    const sub = { 5: "Kurze Erklärung, dann Rollenspiel", 15: "Erklärung, Übung, Rollenspiel, Feedback",
      30: "Schritt für Schritt: Erklärung, zwei Übungen, Rollenspiel, Wortliste" }[min];
    c.append(el("strong", null, `📘 Lektion (${min} Min): ${m.meta?.title ?? ""}`), el("span", null, sub));
    return c;
  }
  if (m.kind === "task") {
    const c = el("div", "lesson-card");
    c.append(el("strong", null, m.meta?.title ?? "Übung"));
    return c;
  }
  const d = el("div", `msg ${m.kind}`);
  if (m.kind === "assistant") {
    if (m.meta?.thinking) d.append(thinkingBox(m.meta.thinking, false));
    const answer = el("div", "answer");
    d.append(answer);
    renderReply(answer, m.content);
    if (m.meta?.check) d.append(checkNote(m.meta.check));
    addSayButton(d);
  } else {
    const imgs = m.meta?.images || m.localImages || [];
    if (imgs.length) {
      const row = el("div", "msg-images");
      for (const src of imgs) {
        const url = src.startsWith("data:") ? src : `/uploads/${src}`;
        const a = el("a");
        a.href = url; a.target = "_blank"; a.rel = "noopener";
        const img = el("img"); img.src = url; img.alt = "Bild";
        a.append(img); row.append(a);
      }
      d.append(row);
    }
    if (m.content) d.append(el("div", null, m.content));
  }
  return d;
}

function checkNote(stats) {
  const parts = [];
  if (stats.fixed) parts.push(`${stats.fixed} korrigiert (✔︎)`);
  if (stats.unknown) parts.push(`${stats.unknown} nicht im Wörterbuch (❔)`);
  return el("div", "check-note", `🔤 Wörterbuch-Check: ${parts.join(", ")}`);
}

/** Collapsible box with the model's thinking. */
function thinkingBox(text, open) {
  const det = el("details", "thinking");
  det.open = open;
  det.append(el("summary", null, "🤔 Denkprozess"), el("div", "think-text", text));
  return det;
}

/** Visible text of a reply, without [English notes], tables, code, thinking or buttons: what should be read aloud. */
function readableText(node) {
  const c = node.cloneNode(true);
  c.querySelectorAll(".note, table, pre, code, button, .thinking").forEach((x) => x.remove());
  c.querySelectorAll("p, li, h1, h2, h3, h4, blockquote, br").forEach((x) => x.after("\n"));
  return c.textContent;
}

function addSayButton(d) {
  const b = el("button", "say", "▶ Vorlesen");
  b.title = "Diese Nachricht vorlesen";
  const reset = () => { b.textContent = "▶ Vorlesen"; b.classList.remove("on"); };
  b.onclick = () => {
    if (b.classList.contains("on")) return stopSpeaking();
    speakAll(readableText(d), reset);
    b.textContent = "⏹ Stopp";
    b.classList.add("on");
  };
  d.append(b);
}

const scrollDown = () => { const m = $("#messages"); m.scrollTop = m.scrollHeight; };

function renderSessions() {
  const nav = $("#sessions");
  nav.replaceChildren();
  for (const s of state.sessions) {
    const row = el("div", "session" + (state.current?.id === s.id ? " active" : ""));
    row.append(el("span", null, s.mode === "conversation" ? "🎙️" : "💬"), el("span", "name", s.title || "Neuer Chat"));
    const del = el("button", "del", "🗑");
    del.title = "Chat löschen";
    del.onclick = async (e) => {
      e.stopPropagation();
      if (!confirm(`Chat "${s.title || "Neuer Chat"}" löschen?`)) return;
      await api(`/api/sessions/${s.id}`, { method: "DELETE" });
      state.sessions = state.sessions.filter((x) => x.id !== s.id);
      if (state.current?.id === s.id) state.sessions.length ? openSession(state.sessions[0].id) : newSession();
      renderSessions();
    };
    row.append(del);
    row.onclick = () => openSession(s.id);
    nav.append(row);
  }
}

function renderHeader() {
  const s = state.current;
  $("#title").textContent = s.title || "Neuer Chat";
  document.querySelectorAll(".modes button").forEach((b) => b.classList.toggle("on", b.dataset.mode === s.mode));
  $("#voiceToggle").classList.toggle("on", voiceOn());
  $("#level").value = s.level;
  renderScore();
}

// Running lesson score: the "Punkte: X/Y" lines Lena writes since the last lesson started.
function renderScore() {
  const msgs = state.current?.messages ?? [];
  let start = -1;
  msgs.forEach((m, i) => { if (m.kind === "lesson") start = i; });
  const badge = $("#score");
  if (start < 0) { badge.hidden = true; return; }
  let got = 0, max = 0, parts = 0;
  for (const m of msgs.slice(start + 1)) {
    if (m.kind !== "assistant") continue;
    const cut = m.content.indexOf("Ergebnis");  // the final summary repeats the points: don't count twice
    const text = cut >= 0 ? m.content.slice(0, cut) : m.content;
    for (const x of text.matchAll(/Punkte:\s*(\d+(?:[.,]5)?)\s*\/\s*(\d+)/g)) {
      got += parseFloat(x[1].replace(",", ".")); max += Number(x[2]); parts++;
    }
  }
  badge.hidden = false;
  badge.textContent = max ? `📊 ${String(got).replace(".", ",")}/${max} (${Math.round((got / max) * 100)} %)` : "📊 –";
  badge.title = max ? `${parts} bewertete Teile in dieser Lektion` : "Noch keine bewertete Übung in dieser Lektion";
}

// ------------------------------------------------------------------ sessions
async function refreshSessions() {
  state.sessions = await api("/api/sessions");
  renderSessions();
}

async function openSession(id) {
  stopSpeaking();
  state.current = await api(`/api/sessions/${id}`);
  const box = $("#messages");
  box.replaceChildren(...state.current.messages.map(renderMessage));
  renderHeader();
  renderSessions();
  scrollDown();
  await syncMicToMode();
  autoFocus($("#input"));
}

async function newSession() {
  const mode = state.current?.mode ?? "chat";
  const level = state.current?.level ?? state.config.default_level;
  const s = await api("/api/sessions", { method: "POST", body: JSON.stringify({ mode, level }) });
  await refreshSessions();
  await openSession(s.id);
}

async function setMode(mode) {
  const s = state.current;
  if (s.mode === mode) return;
  const r = await api(`/api/sessions/${s.id}`, { method: "PATCH", body: JSON.stringify({ mode }) });
  s.mode = mode;
  for (const m of r.added) { s.messages.push(m); $("#messages").append(renderMessage(m)); }
  scrollDown();
  renderHeader();
  refreshSessions();
  if (mode === "chat") stopSpeaking();
  await syncMicToMode();
}

async function setLevel(level) {
  const s = state.current;
  const r = await api(`/api/sessions/${s.id}`, { method: "PATCH", body: JSON.stringify({ level }) });
  s.level = level;
  for (const m of r.added) { s.messages.push(m); $("#messages").append(renderMessage(m)); }
  scrollDown();
}

// ------------------------------------------------------------------ message box
/** Height the text of `t` needs (incl. padding), whatever the box's current height is. */
function contentHeight(t) {
  const msgs = $("#messages"), msgsTop = msgs.scrollTop, top = t.scrollTop, height = t.style.height;
  t.style.overflowY = "hidden"; // a scrollbar would narrow the box and change the wrapping
  t.style.height = "0";
  const h = t.scrollHeight;
  t.style.height = height;
  t.style.overflowY = "";
  t.scrollTop = top;
  msgs.scrollTop = msgsTop;
  return h;
}

/** A newline, or text that wraps onto a second line (dictated text has no newlines). */
function isMultiLine(t) {
  if (t.value.includes("\n")) return true;
  if (!t.value) return false;
  const cs = getComputedStyle(t);
  return contentHeight(t) - parseFloat(cs.paddingTop) - parseFloat(cs.paddingBottom) > 1.5 * parseFloat(cs.lineHeight);
}

/** Grow the box with its text (CSS caps it). Call after every change of its value. */
function fitInput() {
  const t = $("#input"), msgs = $("#messages");
  const atBottom = msgs.scrollHeight - msgs.scrollTop - msgs.clientHeight < 40;
  t.style.height = "";
  if (t.value) {
    const need = contentHeight(t) + t.offsetHeight - t.clientHeight; // + border
    if (need > t.offsetHeight) t.style.height = need + "px";
  }
  if (atBottom) scrollDown();
}

// ------------------------------------------------------------------ sending
async function send({ text, lessonId, lesson, task } = {}) {
  if (lesson) lessonId = lesson.id || "__topic";
  if (state.busy) return;
  let images = [];
  const s = state.current;
  if (task) {
    $("#messages").append(renderMessage({ kind: "task", content: "", meta: { title: task.title } }));
  } else if (!lessonId) {
    text = (text ?? $("#input").value).trim();
    images = state.pendingImages.slice();
    if (!text && !images.length) return;
    $("#input").value = "";
    fitInput();
    clearAttachments();
    const m = { kind: "user", content: text, localImages: images };
    s.messages.push(m);
    $("#messages").append(renderMessage(m));
  } else {
    const l = state.config.lessons.find((x) => x.id === lesson.id);
    $("#messages").append(renderMessage({ kind: "lesson", content: "",
      meta: { title: l?.title ?? lesson.topic, minutes: lesson.minutes } }));
  }
  stopSpeaking();
  setBusy(true);
  const bubble = el("div", "msg assistant typing");
  const answer = el("div", "answer");
  bubble.append(answer);
  let box = null, thinkingSince = null;
  const clock = () => {
    const sec = Math.round((performance.now() - thinkingSince) / 1000);
    return `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, "0")}`;
  };
  $("#messages").append(bubble);
  scrollDown();

  let full = "", spoken = 0;
  const speak = voiceOn();
  try {
    const r = await fetch(`/api/sessions/${s.id}/chat`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(
        task ? { exercise_id: task.exercise_id, topic_id: task.topic_id, topic_text: task.topic_text }
          : lesson ? { lesson_id: lesson.id || null, lesson_topic: lesson.topic, minutes: lesson.minutes,
            thinking: lesson.thinking } : { text, images },
      ),
    });
    if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
    const reader = r.body.getReader();
    const dec = new TextDecoder();
    let buf = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let i;
      while ((i = buf.indexOf("\n\n")) >= 0) {
        const line = buf.slice(0, i).replace(/^data: /, "");
        buf = buf.slice(i + 2);
        if (!line) continue;
        const ev = JSON.parse(line);
        if (ev.error) throw new Error(ev.error);
        if (ev.reasoning) {
          if (!box) {
            thinkingSince = performance.now();
            box = thinkingBox("", true);
            bubble.prepend(box);
          }
          const t = box.querySelector(".think-text");
          t.textContent += ev.reasoning;
          t.scrollTop = t.scrollHeight;
          if (!full) box.querySelector("summary").textContent = `🤔 Lena denkt nach… ${clock()}`;
          scrollDown();
        }
        if (ev.replace) {
          full = ev.replace;
          renderReply(answer, full);
          answer.after(checkNote(ev.check));
        }
        if (ev.delta) {
          if (box && !full) {
            box.open = false;
            box.querySelector("summary").textContent = `🤔 Denkprozess (${clock()})`;
          }
          full += ev.delta;
          renderReply(answer, full);
          scrollDown();
          if (speak) spoken = queueSentences(full, spoken, false);
        }
      }
    }
    if (speak) queueSentences(full, spoken, true);
    bubble.classList.remove("typing");
    const m = { kind: "assistant", content: full };
    s.messages.push(m);
    addSayButton(bubble);
    renderScore();
  } catch (e) {
    bubble.remove();
    $("#messages").append(el("div", "msg error", "Fehler: " + e.message));
  } finally {
    setBusy(false);
    if (lessonId || task) { s.messages = (await api(`/api/sessions/${s.id}`)).messages; renderScore(); }
    if (!s.title) { const fresh = await api(`/api/sessions/${s.id}`); s.title = fresh.title; renderHeader(); }
    refreshSessions();
  }
}

function setBusy(b) {
  state.busy = b;
  $("#send").disabled = b;
  $("#status").textContent = b ? "Lena schreibt…" : "";
}

// ------------------------------------------------------------------ pictures
const MAX_SIDE = 1600; // phone photos are huge; this keeps text readable and uploads small

function loadImage(file) {
  return new Promise((res, rej) => {
    const img = new Image();
    img.onload = () => { URL.revokeObjectURL(img.src); res(img); };
    img.onerror = () => rej(new Error("Bild kann nicht gelesen werden"));
    img.src = URL.createObjectURL(file);
  });
}

async function shrink(file) {
  const img = await loadImage(file);
  const scale = Math.min(1, MAX_SIDE / Math.max(img.naturalWidth, img.naturalHeight));
  const c = document.createElement("canvas");
  c.width = Math.round(img.naturalWidth * scale);
  c.height = Math.round(img.naturalHeight * scale);
  const g = c.getContext("2d");
  g.fillStyle = "#fff"; g.fillRect(0, 0, c.width, c.height); // transparent PNGs get a white background
  g.drawImage(img, 0, 0, c.width, c.height);
  return c.toDataURL("image/jpeg", 0.88);
}

async function addFiles(files) {
  for (const f of files) {
    if (!f.type.startsWith("image/")) continue;
    if (state.pendingImages.length >= 4) { $("#status").textContent = "Höchstens 4 Bilder pro Nachricht."; break; }
    try { state.pendingImages.push(await shrink(f)); }
    catch (e) { $("#status").textContent = e.message; }
  }
  renderAttachments();
  autoFocus($("#input"));
}

function renderAttachments() {
  const box = $("#attachments");
  box.replaceChildren();
  state.pendingImages.forEach((src, i) => {
    const t = el("div", "thumb");
    const img = el("img"); img.src = src; img.alt = "Anhang";
    const x = el("button", null, "✕"); x.title = "Entfernen";
    x.onclick = () => { state.pendingImages.splice(i, 1); renderAttachments(); };
    t.append(img, x);
    box.append(t);
  });
}

function clearAttachments() { state.pendingImages = []; renderAttachments(); }

// ------------------------------------------------------------------ text to speech
const voiceOn = () => !!prefs.voice[state.current?.mode ?? "chat"];

/** What is read aloud: no [English notes], no markers or markdown. */
const speakable = (t) => t.replace(/^\s*\|.*$/gm, " ").replace(/\[[^\]]*\]/g, " ").replace(/\p{Extended_Pictographic}|️|[·*#_`>|]/gu, " ").replace(/\s+/g, " ").trim();

/** Cut finished sentences (outside [brackets]) from `text` starting at `from`; returns the new offset. */
function queueSentences(text, from, final) {
  let depth = 0, start = from;
  for (let i = from; i < text.length; i++) {
    const c = text[i];
    if (c === "[") depth++;
    else if (c === "]") depth = Math.max(0, depth - 1);
    else if (depth === 0 && (c === "\n" || (/[.!?…]/.test(c) && (i + 1 < text.length ? /\s/.test(text[i + 1]) : final)))) {
      speakText(text.slice(start, i + 1));
      start = i + 1;
    }
  }
  if (final && start < text.length) { speakText(text.slice(start)); start = text.length; }
  return start;
}

const audioQueue = []; // promises of blob URLs, in speaking order
let playing = false, currentAudio = null, speakGen = 0, speakAbort = new AbortController(), onSpeakEnd = null;

/** phonon:de only speaks at speed 1, so slower speech = slower playback (pitch kept) + a pause between sentences. */
const rate = () => Number(prefs.rate || 1);

function speakText(text) {
  const t = speakable(text);
  if (!t || !/[a-zA-ZäöüÄÖÜß]/.test(t)) return;
  const gen = speakGen;
  audioQueue.push(
    fetch("/api/tts", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: t }), signal: speakAbort.signal,
    })
      .then((r) => (r.ok ? r.blob() : null))
      .then((b) => (b && gen === speakGen ? URL.createObjectURL(b) : null))
      .catch(() => null),
  );
  if (!playing) playQueue();
}

/** Read a whole text (a message or a selection) from the start; onEnd runs when it finishes or is stopped. */
function speakAll(text, onEnd) {
  stopSpeaking();
  onSpeakEnd = onEnd ?? null;
  queueSentences(text, 0, true);
  if (!playing && !audioQueue.length) finishSpeaking();
}

function finishSpeaking() {
  const cb = onSpeakEnd;
  onSpeakEnd = null;
  cb?.();
}

async function playQueue() {
  playing = true;
  state.live?.pause();
  updateMicUi();
  while (audioQueue.length) {
    const url = await audioQueue.shift();
    if (!url) continue;
    await new Promise((res) => {
      currentAudio = new Audio(url);
      currentAudio.preservesPitch = true;
      currentAudio.playbackRate = rate();
      currentAudio.onended = currentAudio.onerror = res;
      currentAudio.play().catch(res);
    });
    URL.revokeObjectURL(url);
    if (rate() < 1 && audioQueue.length) await new Promise((r) => setTimeout(r, Math.round(900 * (1 - rate()) + 150)));
  }
  currentAudio = null;
  playing = false;
  finishSpeaking();
  setTimeout(() => { if (!playing) { state.live?.resume(); updateMicUi(); } }, 300);
}

function stopSpeaking() {
  speakGen++;
  speakAbort.abort();
  speakAbort = new AbortController();
  audioQueue.length = 0;
  finishSpeaking();
  if (currentAudio) { currentAudio.pause(); currentAudio.dispatchEvent(new Event("ended")); }
}

// ------------------------------------------------------------------ live mic
async function transcribe(audio) {
  const r = await fetch("/api/stt", { method: "POST", body: audio.buffer.slice(audio.byteOffset, audio.byteOffset + audio.byteLength) });
  if (!r.ok) throw new Error("HTTP " + r.status);
  return r.json();
}

async function startMic() {
  if (state.live) return;
  const live = new LiveSession(transcribe, {
    onUpdate: (u) => {
      $("#tentative").textContent = u.tentative ? "… " + u.tentative : "";
      const ring = $("#mic .ring");
      ring.style.opacity = u.speaking ? Math.min(1, u.level * 40) : 0;
      ring.style.transform = `scale(${1 + Math.min(0.3, u.level * 6)})`;
    },
    onCommit: (text) => {
      const inp = $("#input");
      inp.value = (inp.value.trim() ? inp.value.trimEnd() + " " : "") + text;
      fitInput();
      inp.scrollTop = inp.scrollHeight;
      state.lastCommitAt = performance.now();
    },
  });
  live.gate = MIC_GATES[prefs.micGate];
  state.live = live;
  try {
    await live.start();
    if (playing) live.pause();
  } catch (e) {
    state.live = null;
    $("#status").textContent = "Mikrofon nicht verfügbar: " + e.message;
  }
  updateMicUi();
}

async function stopMic() {
  const live = state.live;
  if (!live) return;
  state.live = null;
  updateMicUi();
  await live.stop();
  $("#tentative").textContent = "";
}

function updateMicUi() {
  const b = $("#mic");
  b.classList.toggle("on", !!state.live && !state.live.paused);
  b.classList.toggle("paused", !!state.live && state.live.paused);
  b.title = state.live ? (state.live.paused ? "Mikrofon pausiert, während Lena spricht" : "Mikrofon an (klicken = aus)") : "Mikrofon aus (klicken = an)";
}

async function syncMicToMode() {
  if (state.current?.mode === "conversation") await startMic();
  else await stopMic();
}

/** Auto-send: after a spoken phrase, send once there is `autoDelay` seconds of quiet (no speech, no typing). */
setInterval(() => {
  const cd = $("#countdown");
  cd.textContent = "";
  if (!prefs.autoSend || state.busy || !state.live || state.live.paused) return;
  const text = $("#input").value.trim();
  if (!text || state.lastCommitAt <= state.lastKeyAt || $("#tentative").textContent) return;
  const last = Math.max(state.lastCommitAt, state.lastKeyAt, state.live.lastSpeechAt);
  const left = Number(prefs.autoDelay) * 1000 - (performance.now() - last);
  if (left <= 0) send();
  else if (left < 2500) cd.textContent = `sende in ${Math.ceil(left / 1000)} s…`;
}, 200);

// ------------------------------------------------------------------ lessons
// ------------------------------------------------------------------ exercises
let chosenExercise = null;

function showExerciseStep(step) {
  $("#exStep1").hidden = step !== 1;
  $("#exStep2").hidden = step !== 2;
  $("#exBack").hidden = step !== 2;
  $("#exTitle").textContent = step === 1 ? "Übungen" : `${chosenExercise.icon} ${chosenExercise.title}`;
}

function startExercise(topic) {
  const ex = chosenExercise;
  const own = $("#topicText").value.trim();
  const label = topic && own ? `${topic.title}: ${own}` : topic ? topic.title : own;
  $("#exercises").close();
  send({ task: { exercise_id: ex.id, topic_id: topic?.id ?? null, topic_text: own, title: `${ex.icon} ${ex.title}` + (label ? ` · ${label}` : "") } });
}

function renderExercises() {
  const { exercises, topics } = state.config.exercises;
  const list = $("#exList");
  list.replaceChildren();
  for (const ex of exercises) {
    const b = el("button", "ex-card");
    b.append(el("b", null, `${ex.icon} ${ex.title}`), el("small", null, ex.summary));
    b.onclick = () => {
      chosenExercise = ex;
      if (ex.no_topic) return startExercise(null);
      $("#topicText").value = "";
      showExerciseStep(2);
      autoFocus($("#topicText"));
    };
    list.append(b);
  }
  const tl = $("#topicList");
  tl.replaceChildren();
  const groups = [["student", "Wichtig im Studentenleben"], ["other", "Auch wichtig, aber seltener"]];
  for (const [g, heading] of groups) {
    tl.append(el("h3", null, heading));
    for (const t of topics.filter((x) => x.group === g).sort((a, b) => a.rank - b.rank)) {
      const b = el("button", "topic");
      const text = el("span");
      text.append(el("span", null, t.title), el("small", null, t.summary));
      b.append(el("span", "rank", String(t.rank)), text);
      b.onclick = () => startExercise(t);
      tl.append(b);
    }
  }
  showExerciseStep(1);
}

// ------------------------------------------------------------------ dictionary
function openDict(word) {
  const dlg = $("#dict");
  if (!dlg.open) dlg.showModal();
  if (word) { $("#dictInput").value = word; runDict(); }
  else autoFocus($("#dictInput"));
}

async function runDict() {
  const q = $("#dictInput").value.trim();
  const out = $("#dictOut");
  if (!q) return;
  out.textContent = "…";
  try {
    const r = await fetch(`/api/dict?q=${encodeURIComponent(q)}`);
    if (r.status === 503) { out.textContent = "Wörterbuch noch nicht gebaut: python scripts/build_dictionary.py"; return; }
    const { entries } = await r.json();
    out.replaceChildren();
    if (!entries.length) { out.append(el("p", "hint", `„${q}“ nicht gefunden.`)); return; }
    for (const e of entries) out.append(dictEntry(e));
  } catch (err) {
    out.textContent = "Fehler: " + err.message;
  }
}

function dictEntry(e) {
  const box = el("div", "dict-entry");
  const head = el("div", "dict-head");
  const art = e.articles.length ? e.articles.join("/") + " " : "";
  const w = el("span", "w");
  if (art) w.append(el("span", "art", art));
  w.append(e.word);
  const play = el("button", null, "▶");
  play.title = "Vorlesen";
  play.onclick = () => speakAll(`${e.articles[0] ? e.articles[0] + " " : ""}${e.word}.`);
  head.append(w, el("span", "pos", e.pos_de), play);
  box.append(head);
  if (e.via) box.append(el("div", "dict-via", e.via));
  const gram = [];
  if (e.pos === "noun") {
    gram.push(["Plural", e.plural ? `die ${e.plural}` : "–"]);
    if (e.genitive) gram.push(["Genitiv", e.genitive]);
  } else if (e.pos === "verb") {
    if (e.present3) gram.push(["er/sie", e.present3]);
    if (e.past) gram.push(["Präteritum", e.past]);
    if (e.participle) {
      const aux = (e.aux || "haben").split(",").map((a) => (a.trim() === "sein" ? "ist" : "hat"));
      gram.push(["Perfekt", `${[...new Set(aux)].join("/")} ${e.participle}`]);
    }
    if (e.separable) gram.push(["", "trennbar"]);
  } else if (e.comparative) {
    gram.push(["Komparativ", e.comparative], ["Superlativ", e.superlative || "–"]);
  }
  if (gram.length) {
    const g = el("div", "dict-gram");
    gram.forEach(([k, v], i) => {
      if (i) g.append(" · ");
      if (k) { g.append(el("b", null, k + ": ")); }
      g.append(v);
    });
    box.append(g);
  }
  if (e.glosses.length) {
    const ol = el("ol");
    e.glosses.forEach((t) => ol.append(el("li", null, t)));
    box.append(ol);
  }
  if (e.topics.length) {
    const t = el("div", "dict-topics");
    e.topics.forEach((x) => t.append(el("span", null, x)));
    box.append(t);
  }
  return box;
}

// ------------------------------------------------------------------ explain a sentence
let explainAbort = null;

function openExplain(text, run) {
  const dlg = $("#explain");
  if (!dlg.open) dlg.showModal();
  if (text) $("#explainInput").value = text;
  autoFocus($("#explainInput"));
  if (run && text) runExplain();
}

async function runExplain() {
  const text = $("#explainInput").value.trim();
  if (!text) return;
  explainAbort?.abort();
  explainAbort = new AbortController();
  const out = $("#explainOut");
  out.replaceChildren();
  out.classList.add("typing");
  const answer = el("div", "answer");
  out.append(answer);
  let box = null, full = "", since = performance.now();
  const clock = () => {
    const sec = Math.round((performance.now() - since) / 1000);
    return `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, "0")}`;
  };
  try {
    const r = await fetch("/api/explain", {
      method: "POST", headers: { "Content-Type": "application/json" }, signal: explainAbort.signal,
      body: JSON.stringify({ text, level: state.current?.level, thorough: $("#thorough").checked }),
    });
    if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
    const reader = r.body.getReader();
    const dec = new TextDecoder();
    let buf = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let i;
      while ((i = buf.indexOf("\n\n")) >= 0) {
        const line = buf.slice(0, i).replace(/^data: /, "");
        buf = buf.slice(i + 2);
        if (!line) continue;
        const ev = JSON.parse(line);
        if (ev.error) throw new Error(ev.error);
        if (ev.reasoning) {
          if (!box) { box = thinkingBox("", true); out.prepend(box); since = performance.now(); }
          const t = box.querySelector(".think-text");
          t.textContent += ev.reasoning;
          t.scrollTop = t.scrollHeight;
          if (!full) box.querySelector("summary").textContent = `🤔 Lena denkt nach… ${clock()}`;
        }
        if (ev.replace) {
          full = ev.replace;
          renderReply(answer, full);
          answer.after(checkNote(ev.check));
        }
        if (ev.delta) {
          if (box && !full) { box.open = false; box.querySelector("summary").textContent = `🤔 Denkprozess (${clock()})`; }
          full += ev.delta;
          renderReply(answer, full);
        }
      }
    }
    if (!out.querySelector(".say")) addSayButton(out);
  } catch (e) {
    if (e.name !== "AbortError") out.append(el("div", "msg error", "Fehler: " + e.message));
  } finally {
    out.classList.remove("typing");
  }
}

const segValue = (id) => $(`#${id} button.on`)?.dataset.v;
function startLesson(id) {
  const topic = $("#lessonTopic").value.trim();
  if (!id && !topic) { $("#lessonTopic").focus(); return; }
  $("#lessons").close();
  $("#lessonTopic").value = "";
  send({ lesson: { id, topic, minutes: Number(segValue("lessonLen")), thinking: segValue("lessonThink") } });
}

function renderLessons() {
  const list = $("#lessonList");
  list.replaceChildren();
  const lessons = state.config.lessons;
  if (!lessons.length) { list.append(el("p", "hint", "Noch keine Lektionen (data/lessons.json fehlt).")); return; }
  for (const level of state.config.levels) {
    const ls = lessons.filter((l) => l.level === level);
    if (!ls.length) continue;
    list.append(el("h3", null, level));
    for (const l of ls) {
      const b = el("button", "lesson");
      b.append(el("span", null, l.title), el("small", null, (l.can_do || []).join(" · ")));
      b.onclick = () => startLesson(l.id);
      list.append(b);
    }
  }
}

// ------------------------------------------------------------------ wiring
async function init() {
  state.config = await api("/api/config");
  const lv = $("#level");
  for (const l of state.config.levels) lv.append(new Option(l, l));
  lv.onchange = () => setLevel(lv.value);

  $("#autoSend").checked = prefs.autoSend;
  $("#autoDelay").value = prefs.autoDelay;
  $("#autoSend").onchange = (e) => { prefs.autoSend = e.target.checked; savePrefs(); };
  $("#autoDelay").onchange = (e) => { prefs.autoDelay = e.target.value; savePrefs(); };

  $("#micGate").value = prefs.micGate;
  $("#micGate").onchange = (e) => {
    prefs.micGate = e.target.value;
    savePrefs();
    if (state.live) state.live.gate = MIC_GATES[prefs.micGate];
  };

  $("#newChat").onclick = newSession;
  initSettings();

  // pictures: button, paste and drag & drop
  $("#attach").onclick = () => $("#fileInput").click();
  $("#fileInput").onchange = (e) => { addFiles([...e.target.files]); e.target.value = ""; };
  $("#input").addEventListener("paste", (e) => {
    const files = [...(e.clipboardData?.files || [])].filter((f) => f.type.startsWith("image/"));
    if (files.length) { e.preventDefault(); addFiles(files); }
  });
  const main = document.querySelector("main");
  main.addEventListener("dragover", (e) => { if ([...e.dataTransfer.types].includes("Files")) { e.preventDefault(); main.classList.add("dropping"); } });
  main.addEventListener("dragleave", (e) => { if (!main.contains(e.relatedTarget)) main.classList.remove("dropping"); });
  main.addEventListener("drop", (e) => {
    main.classList.remove("dropping");
    if (!e.dataTransfer.files.length) return;
    e.preventDefault();
    addFiles([...e.dataTransfer.files]);
  });

  // phone: sidebar slides in from the left; any choice in it closes it again
  const closeNav = () => document.body.classList.remove("nav-open");
  $("#menuBtn").onclick = () => document.body.classList.toggle("nav-open");
  $("#backdrop").onclick = closeNav;
  $("#sidebar").addEventListener("click", (e) => {
    if (e.target.closest(".session, button") && !e.target.closest(".del")) closeNav();
  });
  $("#send").onclick = () => send();
  $("#mic").onclick = () => (state.live ? stopMic() : startMic());
  document.querySelectorAll(".modes button").forEach((b) => (b.onclick = () => setMode(b.dataset.mode)));
  $("#voiceToggle").onclick = () => {
    const mode = state.current.mode;
    prefs.voice[mode] = !prefs.voice[mode];
    savePrefs();
    if (!prefs.voice[mode]) stopSpeaking();
    renderHeader();
  };
  // speaking speed
  $("#rate").value = String(prefs.rate ?? "1");
  $("#rate").onchange = (e) => {
    prefs.rate = e.target.value;
    savePrefs();
    if (currentAudio) currentAudio.playbackRate = rate();
  };
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && playing) stopSpeaking(); });

  // ▶ Vorlesen / 🔍 Erklären over any selected text (also inside open dialogs)
  const tools = $("#selTools"), selBtn = $("#selPlay");
  const busyPlaying = () => selBtn.classList.contains("on");
  const resetSel = () => { selBtn.textContent = "▶ Vorlesen"; selBtn.classList.remove("on"); };
  const hideTools = () => { if (!busyPlaying()) tools.hidden = true; };
  const touch = isTouch;
  let selTimer = null;
  const showSelButton = () => {
    const sel = window.getSelection();
    const text = sel && !sel.isCollapsed ? sel.toString().trim() : "";
    if (!text || !/[a-zA-ZäöüÄÖÜß]/.test(text) || busyPlaying()) return hideTools();
    if (sel.anchorNode && sel.anchorNode.parentElement?.closest("textarea, input")) return hideTools();
    const host = document.querySelector("dialog[open]") || document.body; // a modal dialog covers the page
    if (tools.parentElement !== host) host.append(tools);
    // touch screens show their own Copy menu above or below the selection, and a page cannot know which:
    // there the buttons stay at the bottom edge of the screen (style.css, pointer: coarse)
    if (!touch) {
      const r = sel.getRangeAt(0).getBoundingClientRect();
      tools.style.left = `${Math.max(8, Math.min(window.innerWidth - 230, r.left + r.width / 2 - 110))}px`;
      let top = r.top <= 48 ? r.bottom + 8 : r.top - 40;
      if (top > window.innerHeight - 60) top = Math.max(8, r.top - 40);
      tools.style.top = `${top}px`;
    }
    tools.dataset.text = text;
    $("#selDict").hidden = text.split(/\s+/).length > 3 || !state.config?.dictionary;
    tools.hidden = false;
  };
  document.addEventListener("mouseup", () => setTimeout(showSelButton, 10));
  document.addEventListener("keyup", (e) => e.shiftKey && showSelButton());
  document.addEventListener("selectionchange", () => {
    const sel = window.getSelection();
    clearTimeout(selTimer);
    if (!sel || sel.isCollapsed) return hideTools();
    // tablets and phones send no mouseup for text selection: wait until the handles stop moving
    if (touch) selTimer = setTimeout(showSelButton, 450);
  });
  document.addEventListener("scroll", () => {
    if (touch) return; // the buttons do not move with the text there
    hideTools();
    // bring the buttons back when scrolling stops and text is still selected
    clearTimeout(selTimer);
    selTimer = setTimeout(showSelButton, 350);
  }, true);
  tools.addEventListener("pointerdown", (e) => e.preventDefault()); // keep the selection (mouse and touch)
  tools.addEventListener("mousedown", (e) => e.preventDefault());
  selBtn.onclick = () => {
    if (busyPlaying()) { stopSpeaking(); tools.hidden = true; return; }
    speakAll(tools.dataset.text, () => { resetSel(); tools.hidden = true; });
    selBtn.textContent = "⏹ Stopp";
    selBtn.classList.add("on");
  };
  $("#selExplain").onclick = () => {
    const text = tools.dataset.text;
    tools.hidden = true;
    window.getSelection()?.removeAllRanges();
    openExplain(text, true);
  };

  $("#selDict").onclick = () => {
    const text = tools.dataset.text;
    tools.hidden = true;
    window.getSelection()?.removeAllRanges();
    openDict(text.replace(/[.,;:!?"„“()]/g, "").trim());
  };
  $("#openDict").onclick = () => openDict("");
  $("#dictGo").onclick = runDict;
  $("#dictInput").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); runDict(); } });

  // 🔍 Satz erklären window
  $("#openExplain").onclick = () => openExplain($("#input").value.trim(), false);
  $("#explainGo").onclick = () => runExplain();
  $("#explainInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); runExplain(); }
  });
  $("#explainSpeak").onclick = () => speakAll($("#explainInput").value);
  $("#thorough").checked = !!prefs.thorough;
  $("#thorough").onchange = (e) => { prefs.thorough = e.target.checked; savePrefs(); };
  $("#explain").addEventListener("close", () => explainAbort?.abort());

  $("#openExercises").onclick = async () => {
    state.config = await api("/api/config");
    renderExercises();
    $("#exercises").showModal();
  };
  $("#exBack").onclick = () => showExerciseStep(1);
  $("#exStart").onclick = () => startExercise(null);
  $("#topicText").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); startExercise(null); } });

  for (const id of ["lessonLen", "lessonThink"]) {
    $(`#${id}`).addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      for (const x of $(`#${id}`).querySelectorAll("button")) x.classList.toggle("on", x === b);
      localStorage.setItem(id, b.dataset.v);
    });
    const saved = localStorage.getItem(id);
    if (saved) for (const x of $(`#${id}`).querySelectorAll("button")) x.classList.toggle("on", x.dataset.v === saved);
  }
  $("#lessonStart").onclick = () => startLesson(null);
  $("#lessonTopic").addEventListener("keydown", (e) => { if (e.key === "Enter") startLesson(null); });
  $("#openLessons").onclick = async () => {
    state.config = await api("/api/config");
    renderLessons();
    $("#lessons").showModal();
  };

  const input = $("#input");
  input.addEventListener("input", () => { state.lastKeyAt = performance.now(); fitInput(); });
  window.addEventListener("resize", fitInput);
  fitInput(); // the browser may restore text on reload
  // Enter sends a single line only; with several lines it stays a newline and "Senden" sends
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing && !isMultiLine(input)) { e.preventDefault(); send(); }
  });
  // Enter anywhere (outside other controls) sends what the mic wrote
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Enter" || e.shiftKey || e.target.closest("textarea, input, select, button, dialog")) return;
    e.preventDefault();
    if (!isMultiLine(input)) return send();
    input.focus();
    input.setSelectionRange(input.value.length, input.value.length);
    input.scrollTop = input.scrollHeight;
  });
  // browsers need a click before audio can start
  document.addEventListener("click", () => state.live?.ctx?.state === "suspended" && state.live.ctx.resume(), { capture: true });

  await refreshSessions();
  if (state.sessions.length) await openSession(state.sessions[0].id);
  else await newSession();
}

init().catch((e) => ($("#status").textContent = "Startfehler: " + e.message));
