"use strict";

const byId = (id) => document.getElementById(id);
const urlInput = byId("url");
const question = byId("question");
const activeStages = new Set(["robots", "crawl", "index"]);
let statusTimer;
let asking = false;
let currentIndex = "";
let pendingControl = false;

async function api(path, data) {
  const options = data === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  };
  const response = await fetch(path, options);
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.error || "The request failed.");
  return payload;
}

function showJobError(message) {
  byId("progress-box").hidden = false;
  byId("job-message").textContent = message;
  byId("progress").hidden = true;
  byId("job-count").textContent = "";
  byId("job-current").textContent = "";
}

function renderStatus(status) {
  const { job, index } = status;
  const busy = activeStages.has(job.stage);
  const progress = byId("progress");
  byId("index-button").disabled = busy || pendingControl;
  byId("sample-button").disabled = busy || pendingControl || index.kind === "sample";
  byId("progress-box").hidden = job.stage === "idle";
  if (job.stage !== "idle") {
    byId("job-message").textContent = job.message;
    progress.hidden = !busy;
    progress.max = job.limit ?? 1;
    progress.value = job.pages ?? 0;
    byId("job-count").textContent = job.stage === "error" ? "" :
      `${job.pages ?? 0} indexed · ${job.attempted ?? 0} checked · ${job.skipped ?? 0} skipped`;
    byId("job-current").textContent = job.current || job.detail || "";
  }
  const url = new URL(index.url);
  byId("index-host").textContent = url.hostname;
  const link = byId("index-path");
  link.textContent = `${url.pathname} ↗`;
  link.href = url.href;
  byId("page-count").textContent = index.pages;
  byId("passage-count").textContent = index.passages;
  byId("index-kind").textContent = index.kind === "sample" ? "Bundled Python sample" : "Live crawl";
  byId("examples").hidden = !index.url.startsWith(status.sample_url);
  byId("workspace-note").querySelector("p").textContent = status.model_enabled
    ? "Index and search run locally. The configured model receives questions and relevant excerpts."
    : "Index and search run locally.";
  const signature = JSON.stringify(index);
  if (currentIndex && currentIndex !== signature) {
    byId("result").hidden = true;
    byId("ask-status").textContent = "";
  }
  currentIndex = signature;
  clearTimeout(statusTimer);
  if (busy) statusTimer = setTimeout(refresh, 650);
}

async function refresh() {
  try {
    renderStatus(await api("/api/status"));
  } catch (error) {
    showJobError(error.message);
    statusTimer = setTimeout(refresh, 2000);
  }
}

async function indexControl(path, payload) {
  pendingControl = true;
  byId("index-button").disabled = byId("sample-button").disabled = true;
  try {
    const status = await api(path, payload);
    pendingControl = false;
    renderStatus(status);
  } catch (error) {
    pendingControl = false;
    await refresh();
    showJobError(error.message);
  }
}

byId("index-form").addEventListener("submit", (event) => {
  event.preventDefault();
  indexControl("/api/index", { url: urlInput.value.trim(), limit: Number(byId("limit").value) });
});
byId("sample-button").addEventListener("click", () => indexControl("/api/sample", {}));

function sourceLink(source, label) {
  const anchor = document.createElement("a");
  const url = new URL(source.url);
  if (["https:", "http:"].includes(url.protocol)) anchor.href = url.href;
  anchor.target = "_blank";
  anchor.rel = "noreferrer";
  anchor.textContent = label;
  return anchor;
}

function renderAnswer(data) {
  byId("answer-mode").textContent = data.insufficient ? "Insufficient evidence" :
    data.answer_mode === "generated" ? "Model answer" : "Documentation excerpt";
  const answer = byId("answer");
  answer.replaceChildren();
  for (const text of data.answer.split(/\n\n+/)) {
    const paragraph = document.createElement("p");
    const parts = text.split(/(\[\d+\])/);
    for (const part of parts) {
      const number = /^\[(\d+)\]$/.exec(part)?.[1];
      const source = number && data.sources[Number(number) - 1];
      if (source) {
        const link = sourceLink(source, number);
        link.className = "citation";
        link.setAttribute("aria-label", `Source ${number}, ${source.heading}`);
        paragraph.append(link);
      } else {
        paragraph.append(part);
      }
    }
    answer.append(paragraph);
  }
  const notice = byId("answer-notice");
  notice.hidden = !data.notice;
  notice.textContent = data.notice || "";
  const sources = byId("sources");
  sources.replaceChildren();
  if (data.sources.length) {
    const title = document.createElement("h3");
    title.textContent = "Sources";
    sources.append(title);
  }
  data.sources.forEach((source, index) => {
    const card = document.createElement("details");
    card.className = "source-card";
    const summary = document.createElement("summary");
    summary.append(sourceLink(source, `${index + 1}. ${source.heading} ↗`));
    if (source.heading !== source.title) summary.append(` · ${source.title}`);
    const excerpt = document.createElement("p");
    excerpt.textContent = source.excerpt;
    card.append(summary, excerpt);
    sources.append(card);
  });
  byId("result").hidden = false;
}

byId("ask-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (asking) return;
  asking = true;
  const signature = currentIndex;
  const button = byId("ask-button");
  const feedback = byId("ask-status");
  button.disabled = true;
  byId("result").hidden = true;
  feedback.classList.remove("visually-hidden");
  feedback.textContent = "Searching the active index…";
  try {
    const data = await api("/api/ask", { question: question.value.trim(), mode: byId("mode").value });
    if (signature === currentIndex) {
      renderAnswer(data);
      feedback.textContent = "Search complete.";
      feedback.classList.add("visually-hidden");
    }
  } catch (error) {
    feedback.textContent = error.message;
  } finally {
    if (feedback.textContent !== "Search complete.") feedback.classList.remove("visually-hidden");
    asking = false;
    button.disabled = false;
  }
});

document.querySelectorAll("[data-question]").forEach((button) => {
  button.addEventListener("click", () => {
    question.value = button.dataset.question;
    byId("ask-form").requestSubmit();
  });
});

api("/api/status").then((status) => {
  urlInput.value = status.index.url;
  renderStatus(status);
}).catch((error) => showJobError(error.message));
