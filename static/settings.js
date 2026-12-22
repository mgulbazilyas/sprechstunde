/** The "Wer antwortet?" part of the ⚙️ window: provider, API key and model. The other options are wired in app.js. */
const $ = (s) => document.querySelector(s);

const ABOUT = {
  ollama: "Läuft auf diesem Computer: kostenlos, ohne Limit, und nichts verlässt den Computer. (Runs on this computer.)",
  groq: "Läuft im Internet, mit kostenlosem Limit pro Minute und Tag. Deine Nachrichten und Bilder gehen an Groq. (Your messages and pictures are sent to Groq.)",
  custom: "Jeder Dienst, der wie OpenAI funktioniert. Deine Nachrichten und Bilder gehen an diese Adresse. (Any OpenAI-compatible address.)",
};
const OTHER = "\u0000other";
let saved = null, chosen = "ollama", listRun = 0;

const call = async (path, body, method = "POST") => {
  const r = await fetch(`/api/settings${path}`, body
    ? { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {});
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof data.detail === "string" ? data.detail : `Fehler ${r.status}`);
  return data;
};
const status = (text = "", cls = "") => { $("#aiStatus").textContent = text; $("#aiStatus").className = cls; };
const values = () => ({ provider: chosen, url: $("#aiUrl").value, key: $("#aiKey").value, model: $("#aiModel").value });

function show(provider) {
  chosen = provider;
  const s = saved[provider];
  document.querySelectorAll("#aiProvider button").forEach((b) => {
    b.classList.toggle("on", b.dataset.v === provider);
    b.setAttribute("role", "radio");
    b.setAttribute("aria-checked", String(b.dataset.v === provider));
  });
  const fixed = provider === "ollama" ? saved.ollama_fixed : [];
  $("#aiAbout").textContent = ABOUT[provider]
    + (fixed.length ? " Adresse oder Modell wurden beim Start festgelegt (OLLAMA_URL, CHAT_MODEL)." : "");
  $("#aiUrlRow").hidden = provider === "groq";
  $("#aiKeyRow").hidden = provider === "ollama";
  $("#aiKeyLink").hidden = provider !== "groq";
  $("#aiForget").hidden = !s.has_key;
  $("#aiUrl").value = s.url;
  $("#aiUrl").disabled = fixed.includes("url");
  $("#aiKey").value = "";
  $("#aiKey").placeholder = s.has_key ? "gespeichert" : "hier einfügen";
  $("#aiModel").value = s.model;
  $("#aiModel").disabled = $("#aiModelPick").disabled = fixed.includes("model");
  $("#aiModelPick").hidden = true;
  $("#aiModel").hidden = false;
  status();
  if (provider === "ollama" || s.has_key) loadModels();
}

/** Fill the model menu from the provider. If that fails, the name can still be typed. */
async function loadModels() {
  const run = ++listRun, pick = $("#aiModelPick"), input = $("#aiModel");
  try {
    const { models } = await call("/models", values());
    if (run !== listRun || !models.length) return;
    if (input.value && !models.includes(input.value)) {
      status(`„${input.value}“ ist nicht in der Liste. Wähle ein Modell.`, "bad");
      models.unshift(input.value);
    }
    pick.replaceChildren(...(input.value ? [] : [new Option("Modell wählen…", "")]),
      ...models.map((m) => new Option(m, m)), new Option("Anderes Modell eintippen…", OTHER));
    pick.value = input.value;
    pick.hidden = false;
    input.hidden = true;
  } catch (e) {
    if (run === listRun) status(e.message, "bad");
  }
}

async function open() {
  document.body.classList.remove("nav-open");
  $("#settings").showModal();
  status();
  try {
    saved = await call("");
  } catch (e) {
    $("#aiRemote").hidden = false;
    $("#aiRemote").textContent = `Das konnte nicht geladen werden. Starte Sprechstunde neu. (${e.message})`;
    return;
  }
  $("#aiForm").hidden = !saved.local;
  $("#aiRemote").hidden = saved.local;
  if (saved.local) return show(saved.provider);
  $("#aiRemote").textContent = `Jetzt antwortet: ${saved.model}. Das kannst du nur auf dem Computer ändern, auf dem `
    + `Sprechstunde läuft. Öffne dort http://127.0.0.1:${saved.port}, nicht den geteilten Link. `
    + "(Change this on the computer that runs the app.)";
}

async function busy(text, work) {
  const buttons = document.querySelectorAll("#aiForm button");
  buttons.forEach((b) => (b.disabled = true));
  status(text);
  try { await work(); } catch (e) { status(e.message, "bad"); } finally { buttons.forEach((b) => (b.disabled = false)); }
}

export function initSettings() {
  $("#openSettings").onclick = open;
  document.querySelectorAll("#aiProvider button").forEach((b) => (b.onclick = () => show(b.dataset.v)));
  $("#aiModelPick").onchange = (e) => {
    const other = e.target.value === OTHER;
    $("#aiModel").value = other ? "" : e.target.value;
    if (other) { e.target.hidden = true; $("#aiModel").hidden = false; $("#aiModel").focus(); }
    status();
  };
  // a new address or key brings a new list
  $("#aiUrl").onchange = $("#aiKey").onchange = () => {
    status();
    if (chosen === "groq" ? $("#aiKey").value : $("#aiUrl").value) loadModels();
  };
  $("#aiTest").onclick = () => busy("Teste… beim ersten Mal kann das eine Minute dauern.", async () => {
    await call("/test", values());
    status("✓ Funktioniert", "ok");
  });
  $("#aiForm").onsubmit = (e) => {
    e.preventDefault();
    busy("Speichere…", async () => {
      await call("", values(), "PUT");
      saved = await call("");
      show(saved.provider);
      status("✓ Gespeichert", "ok");
    });
  };
  $("#aiForget").onclick = () => busy("Lösche…", async () => {
    await call("/forget-key", values());
    saved = await call("");
    show(chosen);
    status("Schlüssel gelöscht", "ok");
  });
}
