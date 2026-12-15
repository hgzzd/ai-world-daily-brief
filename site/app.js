"use strict";
const main = document.getElementById("main");
const state = { dates: [], weekly: [], votes: {}, reasons: null };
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
function show(...nodes) { main.replaceChildren(...nodes.flat(Infinity).filter(n => n != null && n !== false)); }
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
function reasonText(v) {
  const r = [...(v.reasons || []), ...(v.note ? [v.note] : [])];
  return r.length ? `已记下：${r.join("、")}` : "已记下";
}
function feedbackView(it, date) {
  const cur = state.votes[it.id] || {};
  const up = el("button", { type: "button", "aria-pressed": String(cur.vote === "up") }, "多来点");
  const down = el("button", { type: "button", "aria-pressed": String(cur.vote === "down") }, "少来点");
  const saved = el("span", { class: "saved", "aria-live": "polite", text: cur.vote ? reasonText(cur) : "" });
  const panel = el("div", { class: "why-panel", hidden: true, role: "group", "aria-label": "反馈原因" });
  const send = (vote, reasons = [], note = "") => post("/api/feedback", { date, item_id: it.id, vote, reasons, note })
    .then(() => { state.votes[it.id] = { vote, reasons, note }; });
  const paint = v => { up.setAttribute("aria-pressed", String(v === "up")); down.setAttribute("aria-pressed", String(v === "down")); };
  const openPanel = vote => {
    const prev = state.votes[it.id] || {};
    const chosen = new Set(prev.vote === vote ? prev.reasons || [] : []);
    const chips = ((state.reasons || {})[vote] || []).map(r => {
      const b = el("button", { type: "button", class: "reason", "aria-pressed": String(chosen.has(r)) }, r);
      b.addEventListener("click", () => {
        if (chosen.has(r)) chosen.delete(r); else chosen.add(r);
        b.setAttribute("aria-pressed", String(chosen.has(r)));
      });
      return b;
    });
    const own = el("input", { type: "text", maxlength: 40, placeholder: "自己写一个原因（会记下来，下次可以直接点）", "aria-label": "自己写的原因" });
    const ok = el("button", { type: "button", class: "save" }, "保存");
    const close = el("button", { type: "button", class: "close", "aria-label": "关闭" }, "×");
    const hide = () => { panel.hidden = true; (vote === "up" ? up : down).focus(); };
    const save = () => {
      const mine = own.value.trim();
      const reasons = [...chosen, ...(mine && !chosen.has(mine) ? [mine] : [])];
      send(vote, reasons, prev.vote === vote ? prev.note || "" : "").then(() => {
        if (mine && state.reasons && !state.reasons[vote].includes(mine)) state.reasons[vote].push(mine);
        saved.textContent = reasonText(state.votes[it.id]);
        panel.hidden = true;
      }).catch(() => { saved.textContent = "没记上：本机服务可能没开"; });
    };
    ok.addEventListener("click", save);
    close.addEventListener("click", hide);
    own.addEventListener("keydown", e => { if (e.key === "Enter") save(); });
    panel.onkeydown = e => { if (e.key === "Escape") hide(); };
    panel.replaceChildren(
      el("div", { class: "why-head" },
        el("span", { text: vote === "up" ? "为什么想多看？可以多选，也可以不选" : "为什么想少看？可以多选，也可以不选" }), close),
      el("div", { class: "chips" }, chips),
      el("div", { class: "own" }, own, ok));
    panel.hidden = false;
    (chips[0] || own).focus();
  };
  const click = vote => {
    const nv = (state.votes[it.id] || {}).vote === vote ? "none" : vote;
    send(nv).then(() => {  // 先把投票记下，原因在弹出来的框里补
      paint(nv);
      if (nv === "none") { panel.hidden = true; saved.textContent = "已取消"; }
      else { saved.textContent = "已记下，选个原因更准"; openPanel(nv); }
    }).catch(() => { saved.textContent = "没记上：本机服务可能没开"; });
  };
  up.addEventListener("click", () => click("up"));
  down.addEventListener("click", () => click("down"));
  return el("div", { class: "fb-wrap" }, el("div", { class: "fb" }, up, down, saved), panel);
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
    it.quote && el("p", { class: "quote" }, "原文：", el("q", { text: it.quote }),
      it.quote_from && !/^https?:/.test(it.quote_from) ? `（${it.quote_from}）` : null),
    (it.pirs || []).length > 0 && el("p", { class: "pirs", text: "回答的关注问题：" + it.pirs.map(q => `${q.id} ${q.q}`).join("；") }),
    whyPicked(it.rank),
    sourcesList(it.sources));
  head.addEventListener("click", () => toggle(head, body));
  return el("article", { class: "item" + (headline ? " headline" : "") }, head, body, feedbackView(it, date));
}
function whyPicked(r) {
  if (!r || !r.dims) return null;  // 旧简报没有评分明细
  const fb = r.feedback ? `，你的反馈 ${r.feedback > 0 ? "+" : ""}${(r.total - r.raw).toFixed(2)}` : "";
  return el("details", { class: "why-picked" },
    el("summary", {}, `为什么入选：${r.role}，总分 ${r.total.toFixed(2)} / 5`),
    el("p", { class: "meta-s", text: `按"${r.group_name}"的权重，6 项分（每项 1–5）加权平均${fb}。可信度 ${r.credibility} / 5，只当门槛：1 分不选，3 分以上才能当要闻。` }),
    el("table", { class: "dims" },
      el("thead", {}, el("tr", {}, el("th", { text: "项" }), el("th", { text: "得分（1–5）" }), el("th", { text: "权重" }))),
      el("tbody", {}, r.dims.map(d => el("tr", {},
        el("td", { text: d.name }), el("td", { text: String(d.score) }), el("td", { text: `${d.weight}%` }))))));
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
// ---------- 新版日报：结论先行 + 按类型的卡片 ----------
function originLine(o) {
  if (!o) return "没读到原文，以上来自候选摘要";
  return [o.label, o.lang === "zh" ? "中文" : "英文", `约 ${o.minutes} 分钟`,
    o.paywall ? "可能要付费" : null, o.partial ? "只抓到开头" : null].filter(Boolean).join(" · ");
}
function goLink(it) {
  const u = safeUrl(it.original ? it.original.url : (it.sources[0] || {}).url);
  if (!u) return null;
  return el("a", { class: "go", href: u, target: "_blank", rel: "noopener noreferrer" }, it.original ? "读原文 →" : "看来源 →");
}
function blufView(b) {
  if (!b.bluf || !b.bluf.length) return null;
  const ups = b.assessment_updates || [];
  const changes = ups.map(u => u.prev_wep ? `${u.pir} ${u.prev_wep} → ${u.wep}` : `${u.pir} 新判断：${u.wep}`);
  return el("section", { class: "bluf", "aria-label": "今天的结论" },
    el("div", { class: "bluf-h", text: "今天的结论" }),
    el("ol", {}, b.bluf.map(x => el("li", { text: x }))),
    changes.length ? el("p", { class: "bluf-j" }, "判断变化：", changes.join("；"), "（详情见下方\"今天改变的判断\"）") : null);
}
function cardView(it, date, headline = false) {
  const o = it.original;
  const shownQuote = (it.kind === "opinion" || it.kind === "event") && it.quote;
  const more = el("details", { class: "card-more" },
    el("summary", { text: `更多：${it.sources.length} 个来源${shownQuote ? "" : "、原文引句"}、为什么入选` }),
    !shownQuote && it.quote ? el("p", { class: "quote" }, "原文：", el("q", { text: it.quote })) : null,
    sourcesList(it.sources),
    whyPicked(it.rank));
  return el("article", { class: "card" + (headline ? " headline" : "") },
    el("div", { class: "tagline" },
      el("span", { class: "kind", text: it.kind_name }),
      el("span", { text: it.bucket_name }),
      el("span", { class: "via", text: o ? o.source : sourceSummary(it.sources) }),
      it.unverified && el("span", { class: "chip warn", text: "未证实" }),
      it.wildcard && el("span", { class: "chip wild", text: "破圈" })),
    el("h3", { text: it.title }),
    it.original_title && el("p", { class: "orig-t", text: it.original_title }),
    it.kind === "opinion" && it.author && el("p", { class: "author", text: `作者：${it.author}` }),
    it.metrics.length > 0 && el("div", { class: "metrics" }, it.metrics.map(m => el("div", { class: "metric" },
      el("span", { class: "ml", text: m.label }), el("b", { text: m.value }), m.note && el("span", { class: "mn", text: m.note })))),
    it.points.length > 0 && el("ul", { class: "points" }, it.points.map(x => el("li", { text: x }))),
    shownQuote && el("p", { class: "quote" }, el("q", { text: it.quote }),
      it.quote_from && !/^https?:/.test(it.quote_from) ? ` —— ${it.quote_from}` : null),
    it.pirs.length > 0 && el("p", { class: "pir", text: `对应 ${it.pirs.map(q => `${q.id}：${q.q}`).join("；")}` }),
    el("div", { class: "card-foot" },
      el("span", { class: "origin" }, originLine(o), it.more ? el("span", { class: "more-t", text: ` · 原文里还有：${it.more}` }) : null),
      goLink(it)),
    more,
    feedbackView(it, date));
}
function guideView(d, date) {
  const o = d.original;
  const u = o && safeUrl(o.url);
  return el("article", { class: "guide" },
    el("div", { class: "tagline" }, el("span", { class: "kind", text: "导读" }), el("span", { text: d.bucket_name }),
      o && el("span", { class: "via", text: `${o.source} · ${originLine(o)}` })),
    el("h3", { text: d.title }),
    el("p", { class: "concl", text: d.conclusion }),
    el("ol", { class: "points" }, d.points.map(x => el("li", { text: x }))),
    el("p", { class: "best" }, el("b", { text: "最值得看：" }), d.best_part),
    u && el("a", { class: "go", href: u, target: "_blank", rel: "noopener noreferrer" }, "读原文 →"),
    feedbackView(d, date));
}
function statusBanner(st) {
  if (!st || !st.today) return null;
  const run = st.run && st.run.date === st.today ? st.run : null;
  const t = iso => new Date(iso).toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit", hour12: false });
  if (st.latest_brief === st.today) {
    const f = run && run.fetch;
    if (f && f.sources_total && f.sources_ok / f.sources_total < 0.9)
      return el("div", { class: "banner", role: "status" }, `今天有 ${f.sources_total - f.sources_ok} 个信源没抓到，`, el("a", { href: "#/sources" }, "去信源页看看"), "。");
    return null;
  }
  const n = new Date(st.now);
  if (n.getHours() * 60 + n.getMinutes() < 7 * 60 + 30) return null;  // 还没到点
  let msg;
  if (!run) msg = "今天 7 点的简报还没开始生成。多半是 Claude App 没开，或者电脑在睡眠；打开 App 后会自动补跑。";
  else if (run.brief && !run.brief.ok) msg = `今天的简报卡在最后一步（${t(run.brief.at)}）：${(run.brief.errors || [])[0] || "未知错误"}`;
  else if (run.select && !run.select.ok) msg = `今天的简报卡在挑选这一步（${t(run.select.at)}）：${(run.select.errors || [])[0] || "未知错误"}`;
  else if (run.fetch) msg = `今天 ${t(run.fetch.at)} 抓完了 ${run.fetch.items} 条候选，简报还没写完：可能还在写，也可能中途停了。`;
  else return null;
  return el("div", { class: "banner", role: "status" }, msg);
}
function judgmentsToday(ups) {
  if (!ups || !ups.length) return null;
  return [sectionHead("今天改变的判断", `${ups.length} 个关注问题`),
    el("ul", { class: "judg-today" }, ups.map(u => el("li", {},
      el("div", { class: "q", text: `${u.pir} ${u.q}` }),
      el("div", {}, el("span", { class: "chip wep", text: u.wep }), " ", u.judgment),
      u.prev_judgment && el("div", { class: "prev", text: `之前（${u.prev_wep}）：${u.prev_judgment}` }),
      el("div", { class: "because", text: "依据：" + (u.because || []).map(x => `${x.item_id} ${x.title}`).join("；") }))))];
}
function cutList(cut) {
  if (!cut || !cut.length) return null;
  const scored = cut.some(c => c.total !== undefined);  // 新版：评过分但没入选；旧版：脚本粗分最高的候选
  const nUnscored = cut.filter(c => c.unscored).length;
  return el("details", { class: "drawer cut" },
    el("summary", {}, el("span", { class: "name", text: "没选上的" }),
      el("span", { class: "note", text: scored
        ? `评过分但没入选的 ${cut.length - nUnscored} 个事件按总分（满分 5）排，最后 ${nUnscored} 条是连打分都没进的候选；抽查有没有漏掉大事`
        : `粗分最高的 ${cut.length} 条，抽查有没有漏掉大事` })),
    el("ul", { class: "sources" }, cut.map(c => {
      const u = safeUrl(c.url);
      const t = u ? el("a", { href: u, target: "_blank", rel: "noopener noreferrer" }, c.title) : c.title;
      if (c.total !== undefined) return el("li", {}, t, ` · ${c.bucket_name} · 总分 ${c.total.toFixed(2)} · ${c.why_not}`);
      if (c.unscored) return el("li", {}, t, ` · ${c.source} · 没进打分清单`);
      return el("li", {}, t, ` · ${c.source}`, c.cluster_size > 1 ? ` · ${c.cluster_size} 家报道` : null);
    })));
}
async function renderDaily(date) {
  setTab("daily");
  const st = await api("/api/status").catch(() => null);
  if (!state.dates.length) return show(statusBanner(st), notice("还没有简报。第一期生成后会出现在这里。"));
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
  const ps = s.prescreen || {};
  const footer = el("p", { class: "meta" }, el("span", { text: `生成于 ${new Date(b.generated_at).toLocaleString("zh-CN", { hour12: false })}${b.model ? "，由 " + b.model + " 写作" : ""}。${s.zh_items !== undefined ? `中文来源的条目 ${s.zh_items} 条。` : ""}${ps.picked ? `选用的 ${ps.picked} 条候选里，${ps.in_focus} 条在预筛前 150 条里。` : ""}` }));
  if (b.bluf) {  // 新版式：结论先行 + 按类型的卡片 + 导读
    return show(
      date === state.dates[0] ? statusBanner(st) : null,
      el("div", { class: "dateline" }, prev, el("div", { class: "when", text: fmtDate(date) }), pick, next),
      el("div", { class: "meta" }, el("p", { text: `从 ${s.sources_ok ?? "?"} 个信源抓到的 ${s.candidates ?? "?"} 条候选里，选出 ${all.length} 条（AI ${s.ai ?? "?"} 条、世界 ${s.world ?? "?"} 条），其中 ${s.read_items ?? "?"} 条读了原文；另有 ${b.deep_reads.length} 篇导读。` })),
      blufView(b),
      sectionHead("要闻", "3 条"), b.headlines.map(it => cardView(it, date, true)),
      sectionHead("AI", `${b.ai.length} 条 · 按总分排`), b.ai.map(it => cardView(it, date)),
      sectionHead("世界", `${b.world.length} 条 · 按总分排`), b.world.map(it => cardView(it, date)),
      sectionHead("导读", `${b.deep_reads.length} 篇 · 今天最值得读的原文`), b.deep_reads.map(d => guideView(d, date)),
      judgmentsToday(b.assessment_updates),
      cutList(b.cut),
      footer);
  }
  show(
    date === state.dates[0] ? statusBanner(st) : null,
    el("div", { class: "dateline" }, prev, el("div", { class: "when", text: fmtDate(date) }), pick, next),
    el("div", { class: "meta" },
      el("p", { text: `从 ${s.sources_ok ?? "?"} 个信源抓到的 ${s.candidates ?? "?"} 条候选里，选出 ${all.length} 条快讯（AI ${s.ai ?? "?"} 条、世界 ${s.world ?? "?"} 条）和 ${b.deep_reads.length} 篇深读。只扫标题约 3 分钟，全部展开约 15 分钟。` }),
      expand),
    sectionHead("今日要闻", "过去 24 小时最重要的 3 件事"), b.headlines.map(it => itemView(it, date, true)),
    judgmentsToday(b.assessment_updates),
    sectionHead("AI 快讯", `${b.ai.length} 条`), b.ai.map(it => itemView(it, date)),
    sectionHead("世界快讯", `${b.world.length} 条`), b.world.map(it => itemView(it, date)),
    sectionHead("今日深读", `${b.deep_reads.length} 篇 · 来龙去脉、各方观点、会影响什么`), b.deep_reads.map(d => deepView(d, date)),
    cutList(b.cut),
    footer,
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
    judgmentsToday(w.assessment_updates)?.map((x, i) => i === 0 ? sectionHead("这周复核后改了的判断", `${w.assessment_updates.length} 个关注问题`) : x),
    sectionHead("漏报复盘", `${(w.misses || []).length} 件`),
    (w.misses || []).length
      ? el("ul", { class: "change" }, w.misses.map(m => el("li", {}, `${m.date ? fmtShort(m.date) + "：" : ""}${m.event}`,
          el("span", { class: "chip", text: m.verdict }), m.fix ? `　下次：${m.fix}` : "")))
      : el("p", { class: "change", text: "这周没发现重要的漏报。" }),
    validationView(w.validation, w.source_health),
    sectionHead("根据你的反馈调了什么", `本周 ${st.up ?? 0} 次多来点、${st.down ?? 0} 次少来点`),
    (w.changes?.length
      ? el("ul", { class: "change" }, w.changes.map(c => el("li", {}, `${c.bucket_name}：占${c.section === "ai" ? " AI " : "世界"}的 ${c.old}% → ${c.new}%`, c.reason ? `（${c.reason}）` : "")))
      : el("p", { class: "change", text: "这周没有调整比例。" })),
    el("p", { class: "meta", text: "下周一起生效。不满意的话，跟 Claude 说一句就能撤回。" }),
  );
}

function validationView(v, h) {
  if (!v) return null;
  const wk = v.wiki || {}, p = v.prescreen || {};
  const lines = [
    `对照维基百科时事门户：这周记了 ${wk.events ?? "?"} 件大事（不含体育），按标题粗配，简报里有 ${wk.in_brief ?? "?"} 件，候选里有但没选 ${wk.in_candidates ?? "?"} 件，候选里根本没有 ${wk.not_in_candidates ?? "?"} 件。${wk.error ? "（维基百科没抓全）" : ""}`,
    `AI 官方发布没进简报的：${v.official_missed ?? 0} 条。`,
    p.picked ? `预筛命中率：选用的 ${p.picked} 条候选里，${p.in_focus} 条在粗分前 150 条里（${Math.round(p.in_focus / p.picked * 100)}%）。` : "预筛命中率：还没有数据。",
  ];
  const broken = (h && h.broken) || [], silent = (h && h.silent) || [];
  return [sectionHead("验证数据", "不靠我们自己判断的检查"),
    el("ul", { class: "change" }, lines.map(t => el("li", { text: t }))),
    sectionHead("信源健康", `这周有记录的 ${h ? h.sources : "?"} 个信源`),
    el("ul", { class: "change" },
      broken.length ? broken.map(x => el("li", { text: `经常抓不到：${x.name}（${x.runs} 次里失败 ${x.fails} 次）` })) : el("li", { text: "没有经常抓不到的信源。" }),
      el("li", { text: `整周没有新内容的：${silent.length} 个${silent.length ? "（" + silent.slice(0, 20).map(x => x.name).join("、") + "）" : ""}。更新慢的博客出现在这里是正常的。` }))];
}

// ---------- 判断 ----------
function judgmentRow(q, j) {
  return el("div", { class: "judg" },
    el("div", { class: "q" }, el("b", { text: q.id }), " ", q.q),
    j ? [el("p", { class: "j" }, el("span", { class: "chip wep", text: j.wep }), " ", j.judgment),
      el("p", { class: "meta-s" }, `${j.updated} 更新 · 依据：`,
        (j.because || []).map((x, i) => [i ? "；" : "", el("a", { href: `#/d/${x.date}` }, `${fmtShort(x.date)} ${x.title}`)])),
      (j.history || []).length ? el("details", { class: "hist" },
        el("summary", { text: `以前的判断 ${j.history.length} 条` }),
        el("ul", {}, j.history.slice().reverse().map(h => el("li", { text: `${h.updated}（${h.wep}）：${h.judgment}` })))) : null]
      : el("p", { class: "meta-s", text: "还没有判断：等简报里出现能回答它的事。" }));
}
async function renderJudgments() {
  setTab("judgments");
  const d = await api("/api/assessments");
  const A = d.assessments || {};
  const all = Object.values(d.pirs).flat();
  const have = all.filter(q => A[q.id]).length;
  const sec = (key, title) => el("details", { class: "drawer", open: true },
    el("summary", {}, el("span", { class: "name", text: title })),
    Object.entries(d.buckets).filter(([, v]) => v.section === key).map(([bk, bv]) => {
      const qs = d.pirs[bk] || [];
      const n = qs.filter(q => A[q.id]).length;
      return el("details", { class: "drawer", open: n > 0 },
        el("summary", {}, el("span", { class: "name", text: bv.name }), el("span", { class: "note", text: `${qs.length} 个问题 · ${n} 个有判断` })),
        qs.map(q => judgmentRow(q, A[q.id])));
    }));
  show(
    el("div", { class: "notice" },
      el("p", { text: `共 ${all.length} 个关注问题，${have} 个已经有判断。每天的简报和每周的周报会更新这些判断。` }),
      el("p", { text: "把握大小只用 5 个词：" + Object.entries(d.wep).map(([k, v]) => `${k}（${v}）`).join("、") + "。" })),
    sec("ai", "AI"), sec("world", "世界"));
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
    if (!state.reasons) state.reasons = await api("/api/feedback-reasons").catch(() => ({ up: [], down: [] }));
    let m;
    if ((m = h.match(/^d\/(\d{4}-\d{2}-\d{2})$/))) await renderDaily(m[1]);
    else if ((m = h.match(/^w\/(\d{4}-W\d{2})$/))) await renderWeekly(m[1]);
    else if (h === "weekly") await renderWeekly();
    else if (h === "sources") await renderSources();
    else if (h === "judgments") await renderJudgments();
    else await renderDaily();
  } catch (e) {
    show(notice(`加载失败：${e.message}。如果是直接打开的文件，请改用 http://127.0.0.1:8765 打开。`));
  }
  window.scrollTo(0, 0);
}
window.addEventListener("hashchange", route);
route();
