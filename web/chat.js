// The browser sends messages to Python. Keep API keys on the server.

// Mascot art: false = built-in inline SVG (default, makes no image requests).
// Set to true after adding one PNG per mood at /web/assets/pawi-<expression>.png
// (for example /web/assets/pawi-happy.png). If any PNG is missing, the page
// switches back to the inline SVG automatically.
const USE_PNG_ASSETS = true;

// Keep identical to EXPRESSIONS in agent/prompt.py and the mood rules in web/style.css.
const EXPRESSIONS = new Set(["neutral", "happy", "curious", "encouraging", "proud", "concerned", "playful", "oops"]);
// Mascot state comes only from the fetch lifecycle (no live per-tool states).
const MASCOT_STATES = new Set(["idle", "thinking", "error"]);
const MOOD_PHRASES = {
  neutral: "ready to chat",
  happy: "happy",
  curious: "curious",
  encouraging: "cheering you on",
  proud: "proud of you",
  concerned: "concerned and caring",
  playful: "feeling playful",
  oops: "having a little oops",
};

const form = document.querySelector("#chat");
const input = document.querySelector("#message");
const messages = document.querySelector("#messages");
const status = document.querySelector("#status");
const memoryPill = document.querySelector("#memory-pill");
const emptyHint = document.querySelector("#empty-hint");
const charCount = document.querySelector("#char-count");
const reset = document.querySelector("#reset");
const send = document.querySelector("#send");
const chips = Array.from(document.querySelectorAll(".chip"));
const mascot = document.querySelector("#mascot");
const mascotCaption = document.querySelector("#mascot-caption");
const aboutDialog = document.querySelector("#about-dialog");
const aboutOpen = document.querySelector("#about-open");
const aboutClose = document.querySelector("#about-close");

const REDACTED_TEXT = "[private message removed]";
const maxLen = input.maxLength > 0 ? input.maxLength : 400;
let botName = "Pawi";
let mascotExpression = "neutral";
let mascotState = "idle";
let mascotImg = null;
let pngBroken = false;

function stopSpeech() {
  if ("speechSynthesis" in window) {
    speechSynthesis.cancel();
  }
}

/* ---------- Mascot ---------- */

function safeExpression(value) {
  return typeof value === "string" && EXPRESSIONS.has(value) ? value : "neutral";
}

function describeMascot() {
  if (mascotState === "thinking") return `${botName} is thinking…`;
  if (mascotState === "error") return `${botName} had a little trouble`;
  return `${botName} is ${MOOD_PHRASES[mascotExpression]}`;
}

function restoreSvgMascot() {
  // Any missing PNG switches back to the inline SVG for the rest of the visit.
  pngBroken = true;
  if (mascotImg) {
    mascotImg.remove();
    mascotImg = null;
  }
  mascot.dataset.render = "svg";
}

function syncMascotImage() {
  if (!USE_PNG_ASSETS || pngBroken) return;
  if (!mascotImg) {
    mascotImg = document.createElement("img");
    mascotImg.className = "mascot-img";
    mascotImg.alt = "";
    mascotImg.decoding = "async";
    mascotImg.onload = () => {
      mascot.dataset.render = "png";
    };
    mascotImg.onerror = restoreSvgMascot;
    mascot.querySelector(".mascot-stage").append(mascotImg);
  }
  const art = mascotState === "error" ? "oops" : mascotExpression;
  mascotImg.src = `/web/assets/pawi-${art}.png`;
}

function renderMascot() {
  mascot.dataset.expression = mascotExpression;
  mascot.dataset.state = mascotState;
  const text = describeMascot();
  mascotCaption.textContent = text;
  mascot.setAttribute("aria-label", `${botName} the baby sea turtle. ${text}.`);
  syncMascotImage();
}

function updateMascot({ expression = mascotExpression, state = mascotState } = {}) {
  mascotExpression = safeExpression(expression);
  mascotState = MASCOT_STATES.has(state) ? state : "idle";
  renderMascot();
}

/* ---------- Chat UI helpers ---------- */

function setBusy(busy) {
  reset.disabled = busy;
  send.disabled = busy;
  chips.forEach((chip) => {
    chip.disabled = busy;
  });
}

function setStatus(text, isError = false) {
  status.textContent = text;
  status.classList.toggle("error", isError);
}

function updateCharCount() {
  charCount.textContent = `${input.value.length} / ${maxLen}`;
}

function updateEmptyState() {
  emptyHint.hidden = messages.children.length > 0;
}

function scrollToBottom() {
  messages.scrollTop = messages.scrollHeight;
}

function renderProfile(profile) {
  if (!profile || typeof profile !== "object") {
    memoryPill.hidden = true;
    memoryPill.textContent = "";
    memoryPill.title = "";
    return;
  }
  const parts = [];
  if (profile.nickname) parts.push(profile.nickname);
  if (profile.grade) parts.push(`Grade ${profile.grade}`);
  if (profile.favorite_thing) parts.push(`likes ${profile.favorite_thing}`);
  const topics = Array.isArray(profile.topics_seen) ? profile.topics_seen.filter(Boolean) : [];
  if (topics.length) {
    parts.push(`${topics.length} topic${topics.length === 1 ? "" : "s"}`);
  }
  if (!parts.length) {
    memoryPill.hidden = true;
    memoryPill.textContent = "";
    memoryPill.title = "";
    return;
  }
  memoryPill.textContent = `${botName} remembers: ${parts.join(" · ")}`;
  memoryPill.title = topics.length ? `Topics explored: ${topics.join(", ")}` : "";
  memoryPill.hidden = false;
}

function makeSpan(className, text) {
  const el = document.createElement("span");
  el.className = className;
  el.textContent = text;
  return el;
}

function traceText(value, max) {
  return typeof value === "string" ? value.slice(0, max) : "";
}

// Shows the post-hoc trace from the server: step names, status, timing, and note filenames only.
// Everything is built with createElement + textContent, never innerHTML.
function renderTrace(trace) {
  if (!Array.isArray(trace) || trace.length === 0) return null;

  const list = document.createElement("ol");
  list.className = "trace-list";

  for (const step of trace) {
    if (!step || typeof step !== "object") continue;
    const item = document.createElement("li");
    item.className = "trace-step";

    const main = document.createElement("div");
    main.className = "trace-main";
    main.append(makeSpan("trace-kind", traceText(step.kind, 20)));
    main.append(makeSpan("trace-name", traceText(step.name, 60)));

    const statusText = traceText(step.status, 30);
    const badge = makeSpan("trace-status", statusText);
    const statusClass = statusText.toLowerCase().replace(/[^a-z0-9_-]/g, "");
    if (statusClass) badge.classList.add(`is-${statusClass}`);
    main.append(badge);

    if (typeof step.ms === "number" && Number.isFinite(step.ms)) {
      main.append(makeSpan("trace-ms", `${Math.round(step.ms)} ms`));
    }
    item.append(main);

    if (Array.isArray(step.sources)) {
      const files = step.sources
        .filter((name) => typeof name === "string" && name)
        .slice(0, 6)
        .map((name) => name.slice(0, 80));
      if (files.length) {
        const sources = document.createElement("div");
        sources.className = "trace-sources";
        sources.textContent = `Notes used: ${files.join(", ")}`;
        item.append(sources);
      }
    }
    list.append(item);
  }

  if (!list.children.length) return null;

  const details = document.createElement("details");
  details.className = "trace-details";
  const summary = document.createElement("summary");
  summary.textContent = "How Pawi figured it out";
  const note = document.createElement("p");
  note.className = "trace-note";
  note.textContent = "Steps for this answer (names, timing, and note files only).";
  details.append(summary, note, list);
  return details;
}

function addMessage(role, message, { redacted = false, scroll = true, failed = false, trace = null } = {}) {
  const row = document.createElement("article");
  row.className = role;
  if (redacted) {
    row.classList.add("redacted");
  }
  if (failed) {
    row.classList.add("failed");
  }

  const speaker = document.createElement("span");
  speaker.className = "speaker";
  speaker.textContent = role === "user" ? "You" : botName;

  // Plain text keeps user and model text from becoming executable HTML.
  const textEl = document.createElement("div");
  textEl.className = "message-text";
  textEl.textContent = message;

  row.append(speaker, textEl);

  if (role === "assistant" && "speechSynthesis" in window) {
    // Read-aloud helps younger children who are still learning to read.
    const speak = document.createElement("button");
    speak.type = "button";
    speak.className = "speak";
    speak.textContent = "🔊 Read to me";
    speak.addEventListener("click", () => {
      stopSpeech();
      speechSynthesis.speak(new SpeechSynthesisUtterance(message));
    });
    row.append(speak);
  }

  if (role === "assistant") {
    const traceEl = renderTrace(trace);
    if (traceEl) {
      row.append(traceEl);
    }
  }

  messages.append(row);
  updateEmptyState();
  if (scroll) {
    scrollToBottom();
  }
  return { row, textEl };
}

function statusForResult(result) {
  if (result.failed === true) {
    return `${botName} couldn't answer this time, so this turn wasn't saved. Please try again.`;
  }
  if (result.blocked === "private") {
    return "Private info removed to keep you safe.";
  }
  if (result.blocked === "emergency") {
    return "Emergency help message shown.";
  }
  if (result.blocked === "injection") {
    return "Safety rule triggered (guard).";
  }
  if (Array.isArray(result.tools) && result.tools.length) {
    return `${botName} used: ${result.tools.join(", ")}`;
  }
  return "Reply received.";
}

async function request(path, body) {
  const options = body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
  let response;
  try {
    response = await fetch(path, options);
  } catch {
    throw new Error(`Could not reach ${botName} right now. Check your connection and try again.`);
  }
  const raw = await response.text();
  let result = null;
  if (raw) {
    try {
      result = JSON.parse(raw);
    } catch {
      result = null;
    }
  }
  if (!response.ok) {
    if (result && typeof result.detail === "string") {
      throw new Error(result.detail);
    }
    if (result && Array.isArray(result.detail) && result.detail[0]?.msg) {
      throw new Error(result.detail[0].msg);
    }
    if (response.status === 502 || response.status === 503 || response.status === 504) {
      throw new Error(`${botName} is waking up on the server. Please wait a few seconds and try again.`);
    }
    throw new Error(`Request failed (HTTP ${response.status}). Please try again.`);
  }
  if (result === null) {
    throw new Error("Received an unexpected response from the server. Please try again.");
  }
  return result;
}

/* ---------- Events ---------- */

input.addEventListener("input", updateCharCount);

input.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    if (!send.disabled) {
      form.requestSubmit();
    }
  }
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const message = input.value.trim();
  if (!message || send.disabled) return;

  setBusy(true);
  setStatus("Waiting for a reply…");
  updateMascot({ state: "thinking" });
  // Show the message immediately while waiting for the server.
  const userEntry = addMessage("user", message);
  input.value = "";
  updateCharCount();

  try {
    const result = await request("/api/chat", { message });
    const failed = result.failed === true;
    if (result.redacted) {
      userEntry.row.classList.add("redacted");
      userEntry.textEl.textContent = REDACTED_TEXT;
    }
    addMessage("assistant", result.answer, { failed, trace: result.trace });
    renderProfile(result.profile);
    updateMascot({ expression: result.expression, state: failed ? "error" : "idle" });
    // Showing which tools ran (or which guard triggered) makes decisions visible in demos.
    setStatus(statusForResult(result), failed);
  } catch (error) {
    userEntry.row.remove();
    updateEmptyState();
    if (!input.value.trim()) {
      input.value = message;
      updateCharCount();
    }
    updateMascot({ state: "error" });
    setStatus(error.message, true);
  } finally {
    setBusy(false);
  }
});

reset.addEventListener("click", async () => {
  stopSpeech();
  setBusy(true);
  try {
    const result = await request("/api/reset", {});
    messages.replaceChildren();
    input.value = "";
    updateCharCount();
    renderProfile(result.profile);
    updateEmptyState();
    updateMascot({ expression: "neutral", state: "idle" });
    setStatus("New conversation started.");
  } catch (error) {
    updateMascot({ state: "error" });
    setStatus(error.message, true);
  } finally {
    setBusy(false);
  }
});

chips.forEach((chip) => {
  chip.addEventListener("click", () => {
    if (send.disabled) return;
    input.value = chip.textContent.trim();
    updateCharCount();
    form.requestSubmit();
  });
});

// "What Pawi can do" dialog: button, Close button, native Escape, and backdrop click.
if (aboutDialog && aboutOpen && typeof aboutDialog.showModal === "function") {
  let pressStartedOnBackdrop = false;
  aboutOpen.addEventListener("click", () => {
    if (!aboutDialog.open) aboutDialog.showModal();
  });
  if (aboutClose) {
    aboutClose.addEventListener("click", (event) => {
      event.preventDefault();
      aboutDialog.close();
    });
  }
  aboutDialog.addEventListener("pointerdown", (event) => {
    pressStartedOnBackdrop = event.target === aboutDialog;
  });
  aboutDialog.addEventListener("click", (event) => {
    if (pressStartedOnBackdrop && event.target === aboutDialog) {
      aboutDialog.close();
    }
    pressStartedOnBackdrop = false;
  });
} else if (aboutOpen) {
  aboutOpen.hidden = true;
}

window.addEventListener("beforeunload", stopSpeech);

updateCharCount();
renderMascot();

request("/api/session").then((session) => {
  botName = session.bot_name || "Pawi";
  for (const message of session.messages || []) {
    const isRedacted = message.role === "user" && message.content === REDACTED_TEXT;
    addMessage(message.role, message.content, { redacted: isRedacted, scroll: false });
  }
  renderProfile(session.profile);
  updateEmptyState();
  scrollToBottom();
  updateMascot({ expression: session.expression, state: "idle" });
  setStatus(session.configured ? "Ready" : "Add your Gemini or OpenRouter API key to begin.");
  setBusy(false);
}).catch((error) => {
  updateMascot({ state: "error" });
  setStatus(error.message + " Refresh the page to reconnect.", true);
});