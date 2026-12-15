"use strict";
const main = document.getElementById("main");
const state = { dates: [], weekly: [], votes: {} };
const WEEKDAYS = ["星期日", "星期一", "星期二", "星期三", "星期四", "星期五", "星期六"];

function el(tag, attrs = {}, ...children) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === false || v == null) continue;
    if (k === "class") e.className = v;
    else if (k === "text") e.textContent = v;
    else e.setAttribute(k, v === true ? "" : String(v));
  }
  for (const c of children.flat(Infinity)) {
    if (c == null || c === false) continue;
    e.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return e;
}
function safeUrl(u) {
  try { const x = new URL(u); return x.protocol === "https:" || x.protocol === "http:" ? x.href : null; }
  catch { return null; }
}
async function api(path, opt) {
  const r = await fetch(path, opt);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}
function post(path, body) {
  return api(path, { method: "POST", headers: { "Content-Type": "application/json", "X-InfoBrief": "1" }, body: JSON.stringify(body) });
}
function parseDate(s) { const [y, m, d] = s.split("-").map(Number); return new Date(y, m - 1, d); }
function fmtDate(s) { const d = parseDate(s); return `${d.getFullYear()} 年 ${d.getMonth() + 1} 月 ${d.getDate()} 日 · ${WEEKDAYS[d.getDay()]}`; }
function fmtShort(s) { const d = parseDate(s); return `${d.getMonth() + 1} 月 ${d.getDate()} 日`; }
function ago(iso) {
  const h = (Date.now() - new Date(iso).getTime()) / 36e5;
  if (h < 1) return `${Math.max(1, Math.round(h * 60))} 分钟前`;
  if (h < 48) return `${Math.round(h)} 小时前`;
  return `${Math.round(h / 24)} 天前`;
}
function show(...nodes) { main.replaceChildren(...nodes.flat()); }
function notice(text) { return el("div", { class: "notice", text }); }
function setTab(name) {
  document.querySelectorAll(".tabs a").forEach(a => a.toggleAttribute("aria-current", a.dataset.tab === name));
  if (name) document.querySelector(`.tabs a[data-tab="${name}"]`)?.setAttribute("aria-current", "page");
}
function sectionHead(title, note) { return el("h2", { class: "section-h" }, title, note && el("small", { text: note })); }

// ---------- 日报 ----------
function sourceSummary(sources) {
  const types = [...new Set(sources.map(s => s.type))].join(" + ");
  return `${types} · ${sources.length} 个来源`;
}
function sourcesList(sources) {
  return el("ul", { class: "sources" }, sources.map(s => {
    const u = safeUrl(s.url);
    return el("li", {},
      u ? el("a", { href: u, target: "_blank", rel: "noopener noreferrer" }, s.name) : s.name,
      ` · ${s.type} · ${s.lang === "zh" ? "中文" : "英文"}`,
      s.published ? ` · ${ago(s.published)}` : null,
      s.original_title ? el("span", { class: "orig", text: ` · 原标题：${s.original_title}` }) : null);
  }));
}
function feedbackView(it, date) {
  const cur = state.votes[it.id] || {};
  const up = el("button", { type: "button", "aria-pressed": String(cur.vote === "up") }, "多来点");
  const down = el("button", { type: "button", "aria-pressed": String(cur.vote === "down") }, "少来点");
  const note = el("input", { type: "text", placeholder: "原因（可不填，回车保存）", "aria-label": "反馈原因", maxlength: 300, hidden: !cur.vote });
  note.value = cur.note || "";
  const saved = el("span", { class: "saved", "aria-live": "polite" });
  const send = (vote, text = "") => post("/api/feedback", { date, item_id: it.id, vote, note: text })
    .then(() => { state.votes[it.id] = { vote, note: text }; });
  const click = vote => {
    const nv = (state.votes[it.id] || {}).vote === vote ? "none" : vote;
    send(nv, nv === "none" ? "" : note.value.trim()).then(() => {
      up.setAttribute("aria-pressed", String(nv === "up"));
      down.setAttribute("aria-pressed", String(nv === "down"));
      note.hidden = nv === "none";
      saved.textContent = nv === "none" ? "已取消" : "已记下";
    }).catch(() => { saved.textContent = "没记上：本机服务可能没开"; });
  };
  up.addEventListener("click", () => click("up"));
  down.addEventListener("click", () => click("down"));
  note.addEventListener("keydown", e => {
    if (e.key !== "Enter") return;
    const v = (state.votes[it.id] || {}).vote;
    if (v === "up" || v === "down") send(v, note.value.trim()).then(() => { saved.textContent = "原因已记下"; });
  });
  return el("div", { class: "fb" }, up, down, note, saved);
}
function toggle(btn, body, open) {
  open = open ?? body.hidden;
  body.hidden = !open;
  btn.setAttribute("aria-expanded", String(open));
  const caret = btn.querySelector(".caret");
  if (caret) caret.textContent = open ? " 收起" : " 展开";
  if (btn.classList.contains("ghost")) btn.textContent = open ? "收起深读" : "展开深读";
}
function itemView(it, date, headline = false) {
  const bodyId = `b-${it.id}`;
  const head = el("button", { class: "item-head", type: "button", "aria-expanded": "false", "aria-controls": bodyId },
    el("span", { class: "tagline" },
      el("span", { text: it.bucket_name }),
      it.unverified && el("span", { class: "chip warn", text: "未证实" }),
      it.wildcard && el("span", { class: "chip wild", text: "破圈" }),
      el("span", { class: "chip", text: sourceSummary(it.sources) })),
    el("h3", { text: it.title }),
    el("p", { class: "why" }, it.why, el("span", { class: "caret", "aria-hidden": "true", text: " 展开" })));
  const body = el("div", { class: "item-body", id: bodyId, hidden: true },
    el("p", { text: it.detail }),
    (it.pirs || []).length > 0 && el("p", { class: "pirs", text: "回答的关注问题：" + it.pirs.map(q => `${q.id} ${q.q}`).join("；") }),
    sourcesList(it.sources));
  head.addEventListener("click", () => toggle(head, body));
  return el("article", { class: "item" + (headline ? " headline" : "") }, head, body, feedbackView(it, date));
}
function deepView(d, date) {
  const bodyId = `b-${d.id}`;
  const btn = el("button", { class: "ghost", type: "button", "aria-expanded": "false", "aria-controls": bodyId }, "展开深读");
  const body = el("div", { class: "body item-body", id: bodyId, hidden: true },
    d.sections.map(s => [el("h4", { text: s.heading }), s.body.split(/\n+/).filter(Boolean).map(p => el("p", { text: p }))]),
    sourcesList(d.sources));
  btn.addEventListener("click", () => toggle(btn, body));
  return el("article", { class: "deep" },
    el("div", { class: "tagline" }, el("span", { text: d.bucket_name }),
      el("span", { class: "chip", text: sourceSummary(d.sources) })),
    el("h3", { text: d.title }), el("p", { class: "summary", text: d.summary }), btn, body, feedbackView(d, date));
}
async function renderDaily(date) {
  setTab("daily");
  if (!state.dates.length) return show(notice("还没有简报。第一期生成后会出现在这里。"));
  if (!date || !state.dates.includes(date)) date = state.dates[0];
  const [b, votes] = await Promise.all([api(`/api/brief/${date}`), api(`/api/feedback?date=${date}`)]);
  state.votes = votes;
  const i = state.dates.indexOf(date);
  const older = state.dates[i + 1], newer = state.dates[i - 1];
  const prev = el("button", { type: "button", disabled: !older, "aria-label": "前一天" }, "‹ 前一天");
  const next = el("button", { type: "button", disabled: !newer, "aria-label": "后一天" }, "后一天 ›");
  prev.addEventListener("click", () => { location.hash = `#/d/${older}`; });
  next.addEventListener("click", () => { location.hash = `#/d/${newer}`; });
  const pick = el("select", { "aria-label": "选择日期" }, state.dates.map(d => el("option", { value: d, selected: d === date }, fmtShort(d))));
  pick.addEventListener("change", () => { location.hash = `#/d/${pick.value}`; });
  const s = b.stats || {};
  const expand = el("button", { class: "ghost", type: "button" }, "全部展开");
  let allOpen = false;
  expand.addEventListener("click", () => {
    allOpen = !allOpen;
    main.querySelectorAll("[aria-controls]").forEach(btn => toggle(btn, document.getElementById(btn.getAttribute("aria-controls")), allOpen));
    expand.textContent = allOpen ? "全部收起" : "全部展开";
  });
  const all = [...b.headlines, ...b.ai, ...b.world];
  show(
    el("div", { class: "dateline" }, prev, el("div", { class: "when", text: fmtDate(date) }), pick, next),
    el("div", { class: "meta" },
      el("p", { text: `从 ${s.sources_ok ?? "?"} 个信源抓到的 ${s.candidates ?? "?"} 条候选里，选出 ${all.length} 条快讯（AI ${s.ai ?? "?"} 条、世界 ${s.world ?? "?"} 条）和 ${b.deep_reads.length} 篇深读。只扫标题约 3 分钟，全部展开约 15 分钟。` }),
      expand),
    sectionHead("今日要闻", "过去 24 小时最重要的 3 件事"), b.headlines.map(it => itemView(it, date, true)),
    sectionHead("AI 快讯", `${b.ai.length} 条`), b.ai.map(it => itemView(it, date)),
    sectionHead("世界快讯", `${b.world.length} 条`), b.world.map(it => itemView(it, date)),
    sectionHead("今日深读", `${b.deep_reads.length} 篇 · 来龙去脉、各方观点、会影响什么`), b.deep_reads.map(d => deepView(d, date)),
    el("p", { class: "meta" }, el("span", { text: `生成于 ${new Date(b.generated_at).toLocaleString("zh-CN", { hour12: false })}${b.model ? "，由 " + b.model + " 写作" : ""}。中文来源的条目 ${s.zh_items ?? "?"} 条。` })),
  );
}

// ---------- 周报 ----------
async function renderWeekly(id) {
  setTab("weekly");
  if (!state.weekly.length) return show(notice("还没有周报。每周一早上生成第一份。"));
  if (!id || !state.weekly.includes(id)) id = state.weekly[0];
  const w = await api(`/api/weekly/${id}`);
  const pick = el("select", { "aria-label": "选择周" }, state.weekly.map(x => el("option", { value: x, selected: x === id }, x)));
  pick.addEventListener("change", () => { location.hash = `#/w/${pick.value}`; });
  const [a, z] = w.range || [];
  const st = w.feedback_stats || {};
  show(
    el("div", { class: "dateline" }, el("div", { class: "when", text: `${id} 周报${a ? ` · ${fmtShort(a)}—${fmtShort(z)}` : ""}` }), pick),
    w.summary && el("p", { class: "meta", text: w.summary }),
    sectionHead("本周趋势", `${w.trends.length} 个`),
    w.trends.map(t => el("article", { class: "trend" },
      el("h3", { text: t.title }), (t.body || "").split(/\n+/).filter(Boolean).map(p => el("p", { text: p })),
      t.refs?.length ? el("ul", { class: "refs" }, t.refs.map(r => el("li", {}, el("a", { href: `#/d/${r.date}` }, `${fmtShort(r.date)}：${r.title || r.item_id}`)))) : null)),
    sectionHead("根据你的反馈调了什么", `本周 ${st.up ?? 0} 次多来点、${st.down ?? 0} 次少来点`),
    (w.changes?.length
      ? el("ul", { class: "change" }, w.changes.map(c => el("li", {}, `${c.bucket_name}：占${c.section === "ai" ? " AI " : "世界"}的 ${c.old}% → ${c.new}%`, c.reason ? `（${c.reason}）` : "")))
      : el("p", { class: "change", text: "这周没有调整比例。" })),
    el("p", { class: "meta", text: "下周一起生效。不满意的话，跟 Claude 说一句就能撤回。" }),
  );
}

// ---------- 信源 ----------
function statusText(st) {
  if (!st) return ["还没检查过", false];
  const t = new Date(st.checked_at).toLocaleString("zh-CN", { hour12: false, month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" });
  if (!st.ok) return [`抓不到（${t}）：${st.error || "未知错误"}`, true];
  return [`最近一次（${t}）抓到 ${st.in_window} 条新内容${st.newest ? `，最新一条发布于 ${ago(st.newest)}` : ""}`, false];
}
function sourceRow(s) {
  const [txt, bad] = statusText(s.status);
  const input = el("input", { type: "checkbox", "aria-label": `启用 ${s.name}` });
  input.checked = s.enabled !== false;
  const row = el("div", { class: "src" + (input.checked ? "" : " off") },
    el("label", { class: "switch" }, input, el("span")),
    el("div", {}, el("span", { class: "nm", text: s.name }), ` · ${s.type} · ${s.lang === "zh" ? "中文" : "英文"}`),
    el("div", { class: "st" + (bad ? " bad" : ""), text: txt }));
  input.addEventListener("change", () => {
    post(`/api/sources/${s.id}`, { enabled: input.checked })
      .then(() => { s.enabled = input.checked; row.classList.toggle("off", !input.checked); })
      .catch(() => { input.checked = !input.checked; });
  });
  return row;
}
async function renderSources() {
  setTab("sources");
  const d = await api("/api/sources");
  const w = d.weights || {};
  const srcs = d.sources;
  const zh = srcs.filter(s => s.lang === "zh").length;
  const on = srcs.filter(s => s.enabled !== false).length;
  const sec = (key, title) => {
    const buckets = Object.entries(d.buckets).filter(([, v]) => v.section === key);
    return el("details", { class: "drawer", open: true },
      el("summary", {}, el("span", { class: "name", text: title }), el("span", { class: "note", text: `占全部的 ${w.sections?.[key] ?? "?"}%` })),
      buckets.map(([bk, bv]) => {
        const list = srcs.filter(s => s.bucket === bk);
        return el("details", { class: "drawer" },
          el("summary", {}, el("span", { class: "name", text: bv.name }),
            el("span", { class: "note", text: `占${key === "ai" ? " AI " : "世界"}的 ${w.buckets?.[bk] ?? "?"}% · ${list.length} 个信源` })),
          list.length ? list.map(sourceRow) : el("p", { class: "src", text: "这一块没有专门的信源，靠汇总和社区热帖补。" }));
      }));
  };
  const auto = srcs.filter(s => s.bucket === "auto");
  const x = d.x_status;
  show(
    el("div", { class: "notice" },
      el("p", { text: `共 ${srcs.length} 个信源，启用 ${on} 个；中文 ${zh} 个（占 ${Math.round(zh / srcs.length * 100)}%）。` }),
      el("p", { text: "点开每一块可以停用信源，停用后下次抓取就不再抓它。要加新的信源，跟 Claude 说一声。" })),
    sec("ai", "AI"), sec("world", "世界"),
    el("details", { class: "drawer" },
      el("summary", {}, el("span", { class: "name", text: "不固定领域" }), el("span", { class: "note", text: `汇总简报和社区热帖，由模型判断归哪块 · ${auto.length} 个信源` })),
      auto.map(sourceRow),
      x && el("div", { class: "src" }, el("span"), el("div", {}, el("span", { class: "nm", text: "X 推文（经 FxTwitter）" }), " · 社媒 · 自动"),
        el("div", { class: "st", text: `${x.note || ""}；补全 ${x.total} 条，留下 ${x.in_window} 条热门的${x.error ? "；" + x.error : ""}` }))),
  );
}

// ---------- 路由 ----------
async function route() {
  const h = location.hash.replace(/^#\/?/, "");
  try {
    const dates = await api("/api/dates");
    state.dates = dates.briefs; state.weekly = dates.weekly;
    let m;
    if ((m = h.match(/^d\/(\d{4}-\d{2}-\d{2})$/))) await renderDaily(m[1]);
    else if ((m = h.match(/^w\/(\d{4}-W\d{2})$/))) await renderWeekly(m[1]);
    else if (h === "weekly") await renderWeekly();
    else if (h === "sources") await renderSources();
    else await renderDaily();
  } catch (e) {
    show(notice(`加载失败：${e.message}。如果是直接打开的文件，请改用 http://127.0.0.1:8765 打开。`));
  }
  window.scrollTo(0, 0);
}
window.addEventListener("hashchange", route);
route();
