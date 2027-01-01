"use strict";
const $ = (id) => document.getElementById(id);
const zone = document.body.dataset.timezone;
let current = null;      // the run on screen
let timer = null;
let drawn = "";          // last drawn run, to avoid redrawing (and closing) things for nothing

// Everything from the web goes in as text, never as HTML.
function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.filter(Boolean));
  return node;
}

async function api(path, data) {
  const options = data === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data),
  };
  let response;
  try { response = await fetch(path, options); }
  catch { throw new Error("The dashboard isn't responding. Check that python app.py is still running."); }
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(result.error || `Something went wrong (${response.status})`);
  return result;
}

const when = (seconds) => new Date(seconds * 1000).toLocaleString([], {
  weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit", timeZone: zone,
});
const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;
const showError = (message) => { $("form-error").textContent = message; $("form-error").hidden = !message; };

/* ---------- one run ---------- */

const ORDER = ["fetch", "editor", "writer", "reviewer"];

function drawSteps(run) {
  const by = (...names) => run.stories.filter((s) => names.includes(s.status)).length;
  const judged = run.stories.some((s) => s.score || s.reason);
  const drafts = run.stories.reduce((n, s) => n + s.drafts.length, 0);
  const kept = run.stories.length - by("cut", "waiting");
  const text = {
    fetch: ["Fetch", run.stories.length ? `${run.stories.length} articles read` : ""],
    editor: ["Editor", judged ? `${kept} kept, ${by("cut")} cut` : ""],
    writer: ["Writer", drafts ? plural(drafts, "draft", "drafts") : ""],
    reviewer: ["Reviewer", drafts ? `${by("approved")} approved, ${by("withheld")} withheld` : ""],
  };
  const reached = ORDER.indexOf(run.stage);
  $("steps").replaceChildren(...ORDER.map((name, i) => {
    const now = run.status === "running" && i === reached;
    const done = !now && Boolean(text[name][1]);
    const li = el("li", { className: now ? "now" : done ? "done" : "" }, el("b", { textContent: text[name][0] }), text[name][1]);
    if (now) li.setAttribute("aria-current", "step");
    return li;
  }));
}

function headline(story) {
  const safe = /^https?:\/\//i.test(story.url);
  return el("h4", { dir: "auto" }, safe
    ? el("a", { href: story.url, target: "_blank", rel: "noopener noreferrer", textContent: story.title })
    : story.title);
}

function trail(story) {
  const rejected = story.drafts.filter((d) => d.problems.length);
  if (!rejected.length) return null;
  return el("details", { className: "trail" },
    el("summary", { textContent: `See what the Reviewer sent back (${plural(rejected.length, "draft", "drafts")})` }),
    el("ol", {}, ...rejected.map((d) => el("li", {},
      d.text && el("del", { dir: "auto", textContent: d.text }),
      ...d.problems.map((p) => el("p", { className: "note", dir: "auto", textContent: p }))))));
}

function fullStory(story) {
  const approved = story.status === "approved";
  const rewrites = story.drafts.length - 1;
  let mark = "";
  if (approved) mark = (rewrites ? `Approved after ${plural(rewrites, "rewrite", "rewrites")}` : "Approved first time") + (story.sent ? ", sent" : "");
  if (story.status === "withheld") mark = "Withheld, never passed the Reviewer";
  const score = story.score ? ` Score ${story.score} of 5.` : "";
  return el("article", { className: "story" },
    headline(story),
    story.source && el("p", { className: "quiet", dir: "auto", textContent: story.source }),
    approved && el("p", { className: "summary", dir: "auto", textContent: story.summary }),
    story.reason && el("p", { className: "why", dir: "auto", textContent: `Why it was picked: ${story.reason}${/[.!?؟]$/.test(story.reason) ? "" : "."}${score}` }),
    mark && el("span", { className: `mark ${approved ? "pass" : "cut"}`, textContent: mark }),
    trail(story));
}

const smallStory = (story, why) => el("article", { className: "story small" },
  headline(story),
  el("p", { className: "why", dir: "auto", textContent: [story.source, why].filter(Boolean).join(": ") }));

function group(key, title, nodes, folded) {
  if (!nodes.length) return null;
  const box = folded
    ? el("details", { className: "group" }, el("summary", { textContent: title }), ...nodes)
    : el("section", { className: "group" }, el("h3", { textContent: title }), ...nodes);
  box.dataset.key = key;
  return box;
}

function drawStories(run) {
  const pick = (...names) => run.stories.filter((s) => names.includes(s.status));
  const open = new Set([...$("stories").querySelectorAll("details[open]")].map((d) => d.dataset.key));
  const cut = pick("cut"), spare = pick("spare");
  const approved = pick("approved"), withheld = pick("withheld");
  const waiting = pick("waiting", "kept", "writing");
  const groups = [
    group("approved", "Approved", approved.map(fullStory)),
    group("withheld", "Withheld", withheld.map(fullStory)),
    group("waiting", run.status === "running" ? "In progress" : "Not finished", waiting.map((s) =>
      smallStory(s, s.status === "writing" ? "being written and checked" : s.reason || "waiting for the Editor"))),
    group("cut", `Cut by the Editor (${cut.length})`, cut.map((s) => smallStory(s, s.reason)), true),
    group("spare", `Good, but not needed (${spare.length})`, spare.map((s) => smallStory(s, s.reason)), true),
    group("skipped", `Couldn't use (${run.skipped.length})`, run.skipped.map((s) => smallStory(s, s.reason)), true),
  ].filter(Boolean);
  $("stories").replaceChildren(...groups);
  // Give each drafts trail a stable key and reopen whatever was open.
  $("stories").querySelectorAll(".trail").forEach((t) => { t.dataset.key = t.closest("article").querySelector("h4").textContent; });
  $("stories").querySelectorAll("details").forEach((d) => { d.open = open.has(d.dataset.key); });
}

function drawRun(run) {
  const snapshot = JSON.stringify(run);
  if (snapshot === drawn) return;
  drawn = snapshot;
  const running = run.status === "running";
  const unsent = run.stories.filter((s) => s.status === "approved" && !s.sent).length;
  const trigger = { manual: "Started by you", schedule: "Scheduled", command: "From the command line" }[run.trigger];
  $("empty").hidden = true;
  $("run").hidden = false;
  $("run-topic").textContent = run.topic;
  $("run-topic").dir = "auto";
  $("run-meta").textContent = `${trigger}, ${when(run.started)}`;
  $("stop").hidden = !running || run.trigger === "command";
  $("send").hidden = running || !unsent;
  $("run-message").textContent = run.error || run.message;
  $("run-message").className = run.error ? "message failed" : "message";
  const notes = [...run.notes, run.send_error && `Not everything was sent. ${run.send_error}`].filter(Boolean);
  $("notes").replaceChildren(...notes.map((n) => el("p", { textContent: n })));
  drawSteps(run);
  drawStories(run);
}

async function openRun(id) {
  clearTimeout(timer);
  const previous = current;
  current = id;
  if (previous !== id) { $("stop").disabled = $("send").disabled = false; $("send").textContent = "Send to Telegram"; }
  let again = 1500;
  try {
    const run = await api(`/api/runs/${id}`);
    if (current !== id) return;
    drawRun(run);
    if (run.status !== "running") {
      again = 0;
      loadHistory();
    }
  } catch (error) {
    if (current !== id) return;
    $("run-message").textContent = error.message;
    again = 5000;
  }
  if (again) timer = setTimeout(() => openRun(id), again);
}

/* ---------- past runs ---------- */

function outcome(run) {
  if (run.status === "running") return "Running now";
  if (run.status === "failed") return "Failed";
  if (run.status === "stopped") return "Stopped";
  if (!run.approved) return "Nothing approved";
  return `${run.approved} approved, ${run.sent ? `${run.sent} sent` : "not sent"}`;
}

async function loadHistory() {
  let runs;
  try { runs = await api("/api/runs"); } catch { return null; }
  const active = runs.some((r) => r.status === "running");
  $("run-form").querySelector("button").disabled = active;
  $("history").replaceChildren(...(runs.length ? runs.map((run) => {
    const button = el("button", { type: "button", dir: "auto", onclick: () => { openRun(run.id); loadHistory(); } },
      run.topic, el("span", { dir: "ltr", textContent: `${when(run.started)}. ${outcome(run)}` }));
    button.setAttribute("aria-current", String(run.id === current));
    return el("li", {}, button);
  }) : [el("li", { className: "quiet", textContent: "Runs you start will be kept here." })]));
  return runs;
}

/* ---------- forms and buttons ---------- */

$("run-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.target, button = form.querySelector("button");
  showError("");
  button.disabled = true;
  try {
    const { id } = await api("/api/runs", {
      topic: form.topic.value, count: Number(form.count.value), send: form.send.checked,
    });
    await openRun(id);
  } catch (error) {
    showError(error.message);
    button.disabled = false;
  }
  loadHistory();
});

$("stop").addEventListener("click", async () => {
  $("stop").disabled = true;
  try { await api("/api/stop", {}); $("run-message").textContent = "Stopping after this step"; }
  catch (error) { showError(error.message); $("stop").disabled = false; }
});

$("send").addEventListener("click", async () => {
  const id = current;
  $("send").disabled = true;
  $("send").textContent = "Sending";
  try { await api(`/api/runs/${id}/send`, {}); } catch { /* the run shows what failed */ }
  $("send").disabled = false;
  $("send").textContent = "Send to Telegram";
  if (current === id) openRun(id);
});

function drawSchedule(s) {
  const form = $("schedule-form");
  form.enabled.checked = s.enabled;
  form.day.value = s.day;
  form.time.value = s.time;
  form.elements.topic.value = s.topic;
  form.elements.count.value = s.count;
  $("next").textContent = s.next ? `Next: ${when(s.next)} (${zone})` : "Off";
}

$("schedule-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.target;
  try {
    drawSchedule(await api("/api/schedule", {
      enabled: form.enabled.checked, day: form.day.value, time: form.time.value,
      topic: form.topic.value, count: Number(form.count.value),
    }));
    $("schedule-result").textContent = form.enabled.checked
      ? "Schedule saved. Keep the dashboard running so it can send." : "Schedule saved. It is off.";
  } catch (error) { $("schedule-result").textContent = error.message; }
});

async function loadStatus() {
  try {
    const status = await api("/api/status");
    $("status").replaceChildren(...[status.ollama, status.telegram].map((s) =>
      el("li", { className: s.ok ? "ok" : "off", textContent: s.text })));
  } catch (error) {
    $("status").replaceChildren(el("li", { className: "off", textContent: error.message }));
  }
}

/* ---------- start ---------- */

(async () => {
  loadStatus();
  api("/api/schedule").then(drawSchedule).catch(() => {});
  const runs = await loadHistory();
  if (runs && runs.length) { await openRun(runs[0].id); loadHistory(); }
  else $("empty").hidden = false;
  setInterval(loadStatus, 60000);
  // Notice runs started by the schedule while the page is open.
  setInterval(async () => {
    const list = await loadHistory();
    const active = list && list.find((r) => r.status === "running");
    if (active && active.id !== current && $("run-form").dataset.seen !== String(active.id)) {
      $("run-form").dataset.seen = String(active.id);
      openRun(active.id);
    }
  }, 20000);
})();

/* ---------- model picker ---------- */

async function loadModels() {
  const select = $("model");
  try {
    const { models, current: chosen } = await api("/api/models");
    const options = models.map((name) => el("option", { value: name, textContent: name }));
    if (!models.includes(chosen)) {
      options.unshift(el("option", { value: "", textContent: `${chosen} (not installed)` }));
    }
    select.replaceChildren(...options);
    select.value = models.includes(chosen) ? chosen : "";
    select.disabled = !models.length;
  } catch (error) {
    select.replaceChildren(el("option", { textContent: error.message }));
    select.disabled = true;
  }
}

$("model").addEventListener("change", async () => {
  showError("");
  try { await api("/api/models", { model: $("model").value }); }
  catch (error) { showError(error.message); }
  loadModels();
  loadStatus();
});

loadModels();