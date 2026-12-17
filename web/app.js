"use strict";

const byId = (id) => document.getElementById(id);
const company = byId("company");
const chatForm = byId("chat-form");
const questionInput = byId("question");
const messages = byId("messages");
const chatStatus = byId("chat-status");
const evaluationForm = byId("evaluation-form");
const evaluationFile = byId("evaluation-file");
const progress = byId("progress-bar");
const download = byId("evaluation-download");
const repeat = byId("evaluation-repeat");
const companyNames = new Map([["shared", "Общий документ"]]);
let history = [];
let messageCount = 0;
let asking = false;
let runId = null;
let evalBusy = false;
let pollTimer;

async function request(path, options) {
  const response = await fetch(path, options);
  const data = await response.json().catch(() => null);
  if (!response.ok || data === null) {
    throw new Error(data?.error?.message || "Сервис недоступен. Попробуйте ещё раз.");
  }
  return data;
}

function navigate() {
  const panel = location.hash === "#evaluation" ? "evaluation" : "chat";
  for (const id of ["chat", "evaluation"]) {
    byId(id).hidden = id !== panel;
    const link = document.querySelector(`nav a[href="#${id}"]`);
    if (id === panel) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
}

async function setup() {
  const [health, companies] = await Promise.allSettled([
    request("/api/health"),
    request("/api/companies"),
  ]);
  const status = byId("service-status");
  if (health.status !== "fulfilled") status.textContent = "Сервис недоступен";
  else if (!health.value.index.chunks) status.textContent = "Индекс пуст";
  else if (!health.value.llm.configured) status.textContent = "Ответы по выдержкам";
  else if (health.value.llm.reachable === false) status.textContent = "Модель недоступна";
  else status.textContent = "База знаний готова";
  if (companies.status === "fulfilled") {
    for (const item of companies.value.companies) {
      companyNames.set(item.id, item.name);
      company.add(new Option(item.name, item.id));
    }
  }
}

function appendMessage(role, text) {
  byId("chat-empty").hidden = true;
  const item = document.createElement("article");
  item.className = `message ${role}`;
  const label = document.createElement("span");
  label.className = "message-label";
  label.textContent = role === "user" ? "Вы" : "Ассистент";
  const body = document.createElement("div");
  body.className = "message-body";
  body.textContent = text;
  item.append(label, body);
  messages.append(item);
  messages.scrollTop = messages.scrollHeight;
  return { item, body };
}

function appendInline(body, text, sourceNodes) {
  const token = /(?<!\\)\[(\d+)\](?!(?:\[\d+\])*(?:[:(]|\[(?!\d+\])))|`([^`\n]+)`|\*\*([^*\n]+)\*\*/g;
  const plain = (value) => value.replace(/\\([\\`*_{}\[\]<>])/g, "$1");
  let offset = 0;
  for (const match of text.matchAll(token)) {
    body.append(document.createTextNode(plain(text.slice(offset, match.index))));
    const target = sourceNodes.get(match[1]);
    if (target) {
      const link = document.createElement("a");
      link.className = "citation";
      link.href = `#${target.id}`;
      link.textContent = match[0];
      link.addEventListener("click", (event) => {
        event.preventDefault();
        target.open = true;
        target.querySelector("summary").focus();
        target.scrollIntoView({ block: "nearest" });
      });
      body.append(link);
    } else if (match[2] || match[3]) {
      const element = document.createElement(match[2] ? "code" : "strong");
      appendInline(element, match[2] || match[3], sourceNodes);
      body.append(element);
    } else {
      body.append(document.createTextNode(match[0]));
    }
    offset = match.index + match[0].length;
  }
  body.append(document.createTextNode(plain(text.slice(offset))));
}

function renderAnswer(result, originalQuestion) {
  const { item, body } = appendMessage("assistant", "");
  const number = ++messageCount;
  const sourceNodes = new Map();
  const sources = document.createElement("div");
  sources.className = "sources";
  for (const source of result.sources) {
    const details = document.createElement("details");
    details.id = `source-${number}-${source.id}`;
    details.className = "source";
    const label = document.createElement("summary");
    label.textContent = `[${source.id}] ${source.doc_title}`;
    const meta = document.createElement("p");
    meta.textContent = [
      companyNames.get(source.company) || source.company,
      source.section,
      source.page && `стр. ${source.page}`,
    ].filter(Boolean).join(" · ");
    const quote = document.createElement("p");
    quote.textContent = source.snippet;
    details.append(label, meta, quote);
    sources.append(details);
    sourceNodes.set(String(source.id), details);
  }
  appendInline(body, result.answer_md, sourceNodes);
  if (sourceNodes.size) item.append(sources);

  const choices = document.createElement("div");
  choices.className = "choices";
  for (const option of result.options || []) {
    if (!companyNames.has(option.id)) continue;
    const button = document.createElement("button");
    button.type = "button";
    button.className = "choice";
    button.textContent = option.label;
    button.addEventListener("click", () => {
      if (asking) return;
      company.value = option.id;
      history = [];
      ask(originalQuestion);
    });
    choices.append(button);
  }
  if (choices.childElementCount) item.append(choices);
  messages.scrollTop = messages.scrollHeight;
}

async function ask(question) {
  if (asking || !question.trim()) return;
  asking = true;
  const selected = company.value;
  byId("send").disabled = true;
  company.disabled = true;
  chatStatus.classList.remove("error");
  chatStatus.textContent = "Ищу в документах…";
  messages.setAttribute("aria-busy", "true");
  appendMessage("user", question);
  try {
    const result = await request("/api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question, company: selected || null, history }),
    });
    renderAnswer(result, question);
    history = [...history,
      { role: "user", content: question },
      { role: "assistant", content: result.answer_md.slice(0, 2000) },
    ].slice(-6);
    chatStatus.textContent = "";
  } catch (error) {
    chatStatus.textContent = error.message;
    chatStatus.classList.add("error");
    if (!questionInput.value) questionInput.value = question;
  } finally {
    asking = false;
    byId("send").disabled = false;
    company.disabled = false;
    messages.removeAttribute("aria-busy");
  }
}

function setBatchBusy(value) {
  evalBusy = value;
  byId("evaluation-start").disabled = value;
  evaluationFile.disabled = value;
  repeat.disabled = value;
}

function handleRun(job) {
  clearTimeout(pollTimer);
  runId = job.id;
  const complete = job.status === "completed";
  const failed = job.status === "failed";
  setBatchBusy(!complete && !failed);
  byId("evaluation-progress").hidden = false;
  progress.max = job.total;
  progress.value = job.processed;
  const details = `Обработано ${job.processed} из ${job.total}. Ошибок: ${job.errors}.`;
  if (byId("progress-text").textContent !== details) byId("progress-text").textContent = details;
  download.hidden = !complete;
  repeat.hidden = !complete && !failed;
  if (complete) download.href = `/api/evaluations/${job.id}/results`;
  else if (!failed) pollTimer = setTimeout(() => refreshRun(job.id), 700);
  if (failed) byId("evaluation-error").textContent = "Прогон прервался. Запустите его ещё раз.";
}

async function refreshRun(id, attempt = 0) {
  try {
    const job = await request(`/api/evaluations/${id}`);
    if (runId === id) {
      byId("evaluation-error").textContent = "";
      handleRun(job);
    }
  } catch (error) {
    if (runId !== id) return;
    if (attempt < 5) {
      byId("evaluation-error").textContent = "Нет связи. Повторяем запрос статуса…";
      pollTimer = setTimeout(() => refreshRun(id, attempt + 1), 700 * 2 ** attempt);
      return;
    }
    repeat.hidden = false;
    byId("evaluation-error").textContent = error.message;
    setBatchBusy(false);
  }
}

async function startRun(path, options) {
  if (evalBusy) return;
  setBatchBusy(true);
  byId("evaluation-error").textContent = "";
  try {
    handleRun(await request(path, options));
  } catch (error) {
    byId("evaluation-error").textContent = error.message;
    setBatchBusy(false);
  }
}

chatForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const question = questionInput.value;
  if (asking || !question.trim()) return;
  questionInput.value = "";
  ask(question);
});
company.addEventListener("change", () => { history = []; });
for (const example of document.querySelectorAll(".example")) {
  example.addEventListener("click", () => {
    questionInput.value = example.textContent.trim();
    questionInput.focus();
  });
}

evaluationForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const form = new FormData(evaluationForm);
  startRun("/api/evaluations", { method: "POST", body: form });
});
repeat.addEventListener("click", () => {
  startRun(`/api/evaluations/${runId}/repeat`, { method: "POST" });
});

window.addEventListener("hashchange", navigate);
navigate();
setup();
