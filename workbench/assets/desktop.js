"use strict";

const byId = (id) => document.getElementById(id);
const labels = {
  material: "语料", lesson: "课程", close_reading: "精读", review: "复习",
  question: "练习题", answer: "原答", feedback: "纠错与升级", complete: "结课",
  onboarding: "水平摸底", pause: "暂停",
};
const stages = {
  INPUT: "待开始", EXPLAIN: "待原文精读", REVIEW: "待原文复习", READY: "待进入练习",
  OUTPUT: "待作答", AWAITING_FEEDBACK: "待反馈", REPAIR_EXPLAIN: "待升级稿精读",
  REPAIR_REVIEW: "待升级稿复习", REPAIR_READY: "待练习或结课", RETEST: "待换场景复测",
  COMPLETE: "待结课",
};
const fields = {
  title: "标题", text: "内容", content: "内容", passage: "原文", prompt: "原题",
  answer: "原答", feedback: "反馈", corrections: "纠错", upgrade: "升级稿",
  analysis: "分析", sentences: "逐句精读", translation: "翻译", expression: "表达",
  meaning: "释义", example: "例句", note: "笔记", evidence: "证据", targets: "训练目标",
};
const state = { tab: "journal", date: null, lesson: null, older: null,
  historyNext: null, reviewNext: null, revision: null, journalLoad: 0, reviewLoad: 0 };

function node(tag, text, className) {
  const item = document.createElement(tag);
  if (text !== null) item.textContent = String(text);
  if (className) item.className = className;
  return item;
}

function notice(error) {
  const el = byId("notice");
  el.hidden = !error;
  el.textContent = error ? error.message : "";
}

async function api(path, params = {}) {
  const url = new URL(path, location.origin);
  Object.entries(params).forEach(([key, value]) => url.searchParams.set(key, value));
  let response;
  try {
    response = await fetch(url);
  } catch {
    throw new Error("无法连接本地工作台，请确认启动窗口仍在运行。");
  }
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "读取失败，请刷新。");
  return data;
}

function empty(title, hint) {
  const block = node("div", null, "empty");
  block.append(node("h3", title), node("p", hint));
  return block;
}

function fieldLabel(key) {
  return fields[key] || key;
}

function renderValue(value) {
  if (Array.isArray(value)) {
    const list = node("ul", null);
    value.forEach((entry) => {
      const li = node("li", null);
      li.append(renderValue(entry));
      list.append(li);
    });
    return list;
  }
  if (value && typeof value === "object") {
    const list = node("dl", null);
    Object.entries(value).forEach(([key, entry]) => {
      const dd = node("dd", null);
      dd.append(renderValue(entry));
      list.append(node("dt", fieldLabel(key)), dd);
    });
    return list;
  }
  return node("p", value);
}

function renderRecord(event) {
  const card = node("details", null, "record");
  const body = node("div", null, "record-body");
  const summary = node("summary", null);
  const label = labels[event.kind] || event.kind;
  const title = event.body.title || (event.kind === "question" && event.body.prompt);
  const stamp = event.occurred_at.slice(11, 16);
  summary.append(node("span", label, "tag"));
  if (title) summary.append(node("strong", String(title).slice(0, 100)));
  summary.append(node("span", event.day + " · " + stamp, "stamp"));
  Object.entries(event.body).forEach(([key, value]) => {
    if (key === "title" || value === null || key.endsWith("_id")) return;
    body.append(node("h4", fieldLabel(key)), renderValue(value));
  });
  if (event.lesson_id && state.lesson !== event.lesson_id) {
    const course = node("button", "整课档案", "quiet");
    course.type = "button";
    course.addEventListener("click", () => openLesson(event.lesson_id));
    body.append(course);
  }
  card.append(summary, body);
  return card;
}

function renderDates(dates, append) {
  const container = byId("dates");
  if (!append) container.replaceChildren();
  dates.forEach((item) => {
    const button = node("button", null, "day");
    button.type = "button";
    button.dataset.day = item.day;
    button.append(node("span", item.day), node("span", item.count + " 条"));
    button.addEventListener("click", () => openDay(item.day));
    container.append(button);
  });
  updateDaySelection();
}

function updateDaySelection() {
  byId("date-picker").value = state.date || "";
  byId("dates").querySelectorAll(".day").forEach((button) => {
    button.setAttribute("aria-pressed", String(!state.lesson && button.dataset.day === state.date));
  });
}

function openDay(day) {
  if (!day) return;
  state.date = day;
  state.lesson = null;
  updateDaySelection();
  loadJournal();
}

function openLesson(lesson) {
  state.lesson = lesson;
  updateDaySelection();
  loadJournal();
}

async function loadJournal(append = false) {
  if (!state.date) return;
  const request = ++state.journalLoad;
  const entries = byId("entries");
  const query = state.lesson ? { lesson: state.lesson } : { date: state.date };
  const caption = byId("date-caption");
  caption.textContent = state.lesson ? "跨日期学习记录" : state.date;
  byId("journal-title").textContent = state.lesson ? "整课档案" : "学习档案";
  byId("back-day").hidden = !state.lesson;
  byId("more-entries").hidden = true;
  if (!append) {
    entries.replaceChildren(node("p", "正在读取档案…"));
    byId("export").hidden = true;
  }
  try {
    const page = await api("/api/history", append ? { ...query, after: state.historyNext } : query);
    if (request !== state.journalLoad) return;
    if (!append) entries.replaceChildren();
    if (!append && !page.events.length) {
      entries.append(empty("这天还没有学习记录", "到 WorkBuddy 打开同一个项目，说「开口」开始学习。练习保存后回到这里刷新。"));
    } else {
      entries.append(...page.events.map(renderRecord));
    }
    state.historyNext = page.next_after;
    byId("more-entries").hidden = page.next_after === null;
    if (!append) {
      byId("export").href = "/export?" + new URLSearchParams(query);
      byId("export").hidden = !page.events.length;
    }
    notice(null);
  } catch (error) {
    if (request !== state.journalLoad) return;
    if (!append) entries.replaceChildren();
    notice(error);
  }
}

function renderReview(item) {
  const card = node("details", null, "record");
  const summary = node("summary", null);
  summary.append(node("strong", item.expression || item.label || item.canonical || item.id),
    node("span", "到期 " + item.due, "stamp"));
  if (item.level) summary.append(node("span", item.level, "tag"));
  const body = node("div", null, "record-body");
  const omit = new Set(["id", "expression", "canonical", "label", "due", "level"]);
  const remaining = Object.entries(item).filter(([key, value]) => !omit.has(key) && value !== null);
  remaining.forEach(([key, value]) => body.append(node("h4", fieldLabel(key)), renderValue(value)));
  if (!remaining.length) body.append(node("p", "在 WorkBuddy 说「复习」，按这个表达做一次无提示练习。"));
  card.append(summary, body);
  return card;
}

async function loadReview(append = false) {
  const request = ++state.reviewLoad;
  const results = byId("review-items");
  byId("more-review").hidden = true;
  if (!append) results.replaceChildren(node("p", "正在读取复习清单…"));
  try {
    const page = await api("/api/review", { offset: append ? state.reviewNext : 0 });
    if (request !== state.reviewLoad) return;
    if (!append) results.replaceChildren();
    if (!append && !page.items.length) {
      results.append(empty("暂时没有到期项目", "开口会根据练习中的真实表现安排复习。新一轮练习可以在 WorkBuddy 里开始。"));
    } else {
      results.append(...page.items.map(renderReview));
    }
    state.reviewNext = page.next_offset;
    byId("more-review").hidden = page.next_offset === null;
    notice(null);
  } catch (error) {
    if (request !== state.reviewLoad) return;
    if (!append) results.replaceChildren();
    notice(error);
  }
}

function renderOverview(data) {
  byId("lessons-count").textContent = data.lessons;
  byId("today-count").textContent = data.today_count;
  byId("due-count").textContent = data.due;
  byId("nav-due").textContent = data.due;
  byId("nav-due").hidden = !data.due;
  const stage = data.cursor && (stages[data.cursor.stage] || data.cursor.stage);
  byId("resume-text").textContent = stage
    ? [data.lesson_title, stage, "在 WorkBuddy 说「继续开口」"].filter(Boolean).join(" · ")
    : "在 WorkBuddy 说「开口」，开始你的下一课。";
  if (!state.date) state.date = data.days[0]?.day || data.today;
  state.older = data.older;
  byId("more-dates").hidden = !data.older;
  renderDates(data.days, false);
}

async function olderDates() {
  if (!state.older) return;
  const button = byId("more-dates");
  button.disabled = true;
  try {
    const page = await api("/api/dates", { before: state.older });
    state.older = page.older;
    renderDates(page.days, true);
    button.hidden = !state.older;
  } catch (error) {
    notice(error);
  } finally {
    button.disabled = false;
  }
}

async function refresh(force) {
  try {
    const data = await api("/api/overview");
    if (!force && state.revision === data.revision) return;
    state.revision = data.revision;
    renderOverview(data);
    if (state.tab === "journal") loadJournal();
    if (state.tab === "review") loadReview();
    notice(null);
  } catch (error) {
    notice(error);
  }
}

function showTab(load = true) {
  const tab = location.hash.slice(1);
  if (tab === "main") return;
  state.tab = ["journal", "review", "guide"].includes(tab) ? tab : "journal";
  ["journal", "review", "guide"].forEach((name) => {
    byId(name).hidden = name !== state.tab;
    const link = document.querySelector("[data-tab=" + name + "]");
    if (name === state.tab) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  });
  if (load && state.tab === "journal") loadJournal();
  if (load && state.tab === "review") loadReview();
}

byId("date-picker").addEventListener("change", (event) => openDay(event.target.value));
byId("back-day").addEventListener("click", () => openDay(state.date));
byId("more-dates").addEventListener("click", olderDates);
byId("more-entries").addEventListener("click", () => loadJournal(true));
byId("more-review").addEventListener("click", () => loadReview(true));
byId("refresh").addEventListener("click", () => refresh(true));
window.addEventListener("hashchange", () => showTab());
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) refresh(false);
});
showTab(false);
refresh(true);

byId("insights").addEventListener("toggle", async () => {
  if (!byId("insights").open) return;
  const host = byId("evidence-list");
  try {
    const data = await api("/api/insights");
    host.replaceChildren(node("p",data.evidenceCount ? "已归档证据 "+data.evidenceCount+" 条" : "尚无可追溯的学习证据。"));
    for (const [id,target] of Object.entries(data.targets)) {
      const detail = node("details");
      detail.append(node("summary",id+" · S"+target.level+" · "+(target.due || "待观察")));
      detail.append(node("p","证据编号 "+target.sources.join("、")));
      host.append(detail);
    }
  } catch (error) {host.textContent = error.message;}
});
