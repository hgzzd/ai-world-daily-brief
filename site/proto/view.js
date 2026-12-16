// 原型共用：渲染、快捷键、抽屉、已读收藏、分拣计时、测量。两版只换样式表（a.css / b.css）。
// 网址参数：v=a|b  data=new|legacy|extreme  theme=auto|light|dark  font=system|web  m=1|2|3（栏数和行长档）
const P = new URLSearchParams(location.search);
// 只认白名单里的值：这些值会拼进样式表地址、存进 localStorage、显示在对比页
const pick = (k, ok) => ok.includes(P.get(k)) ? P.get(k) : ok[0];
const cfg = { v: pick("v", ["a", "b"]), data: pick("data", ["new", "legacy", "extreme"]), theme: pick("theme", ["auto", "light", "dark"]), font: pick("font", ["system", "web"]), m: pick("m", ["2", "1", "3"]) };
const root = document.documentElement;
Object.assign(root.dataset, cfg);
const T0 = performance.now();
const reduced = matchMedia("(prefers-reduced-motion: reduce)");

// ---------- 样式和字体 ----------
document.head.append(Object.assign(document.createElement("link"), { rel: "stylesheet", href: `${cfg.v}.css` }));
const WEBFONTS = {
  a: "https://fonts.googleapis.com/css2?family=Noto+Sans+SC:wght@400;500;600;700&display=swap",
  b: "https://fonts.googleapis.com/css2?family=Noto+Serif+SC:wght@600;900&family=Newsreader:opsz,wght@6..72,500;6..72,700&display=swap",
};
if (cfg.font === "web") {
  for (const h of ["https://fonts.googleapis.com", "https://fonts.gstatic.com"])
    document.head.append(Object.assign(document.createElement("link"), { rel: "preconnect", href: h, crossOrigin: "" }));
  document.head.append(Object.assign(document.createElement("link"), { rel: "stylesheet", href: WEBFONTS[cfg.v] }));
}

// ---------- 小工具 ----------
function el(tag, attrs = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k === "class") e.className = v;
    else if (k === "text") e.textContent = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v === true ? "" : v);
  }
  for (const c of kids.flat(Infinity)) if (c != null && c !== false) e.append(c instanceof Node ? c : String(c));
  return e;
}
const ICON = {
  out: '<path d="M8 16 16 8M10 8h6v6"/>',
  mark: '<path d="M7 4h10a1 1 0 0 1 1 1v15l-6-4-6 4V5a1 1 0 0 1 1-1z"/>',
  check: '<path d="M5 12.5 10 17l9-10"/>',
  chev: '<path d="m7 10 5 5 5-5"/>',
  up: '<path d="M7 14l5-5 5 5"/>',
  down: '<path d="M7 10l5 5 5-5"/>',
  cards: '<rect x="4" y="4" width="16" height="7" rx="1.8"/><rect x="4" y="13" width="16" height="7" rx="1.8"/>',
  list: '<path d="M8 6h12M8 12h12M8 18h12M4 6h.01M4 12h.01M4 18h.01"/>',
  timer: '<circle cx="12" cy="13" r="7"/><path d="M12 9v4l2.5 2M10 3h4"/>',
  key: '<rect x="3" y="6" width="18" height="12" rx="2.5"/><path d="M7 10h.01M11 10h.01M15 10h.01M8 14h8"/>',
};
const icon = (n, cls = "ic") => { const s = el("span", { class: cls, "aria-hidden": "true" }); s.innerHTML = `<svg viewBox="0 0 24 24">${ICON[n]}</svg>`; return s; };
const WEEK = ["星期日", "星期一", "星期二", "星期三", "星期四", "星期五", "星期六"];
const md = d => { const [, m, dd] = d.split("-").map(Number); return `${m}月${dd}日`; };
const weekday = d => WEEK[new Date(d + "T12:00").getDay()];

// ---------- 数据 ----------
const SECS = [["headlines", "要闻"], ["ai", "AI"], ["world", "世界"], ["deep_reads", "导读"]];
async function load() {
  if (cfg.data === "legacy") {
    const b = await (await fetch("/api/brief/2026-12-15")).json();
    return b;
  }
  return (await fetch(`data/${cfg.data}.json`)).json();
}
function norm(it, sec) {
  const guide = sec === "deep_reads";
  return Object.assign({}, it, {
    sec, guide,
    kind: it.kind || (guide ? "guide" : "legacy"),
    kind_name: it.kind_name || (guide ? "导读" : "快讯"),
    points: it.points || [],
    metrics: it.metrics || [],
    pirs: it.pirs || [],
    sources: it.sources || [],
  });
}
const lede = it => it.guide ? (it.conclusion || it.summary || "") : (it.points[0] || it.why || "");
const rest = it => it.guide ? it.points : it.points.slice(1);
const srcName = s => s.name.split("（")[0];
function scent(it) {
  const o = it.original;
  if (o) return [o.source, o.label, o.lang === "zh" ? "中文" : "英文", `${o.minutes} 分钟`, o.paywall ? "付费" : null, o.partial ? "只抓到开头" : null].filter(Boolean);
  if (!it.sources.length) return [];
  const types = [...new Set(it.sources.map(s => s.type))].join(" + ");
  return [it.sources.length > 1 ? `${srcName(it.sources[0])} 等 ${it.sources.length} 个来源` : srcName(it.sources[0]), types];
}
// 只放行 http / https 链接（数据里的网址来自模型和信源，不能信任 javascript: 这类）
function safeUrl(u) {
  try { const x = new URL(u); return x.protocol === "https:" || x.protocol === "http:" ? x.href : null; }
  catch { return null; }
}
const goUrl = it => safeUrl((it.original && it.original.url) || (it.sources[0] || {}).url);

// ---------- 状态（原型只存在本页，刷新即清空） ----------
const S = { items: [], read: new Set(), star: new Set(), cur: null, mode: "cards", timing: null };

// ---------- 卡片 ----------
function metricView(m, big) {
  return el("div", { class: "metric" + (big ? " big" : "") },
    el("b", { class: "mv", text: m.value }), el("span", { class: "ml", text: m.label }), m.note ? el("span", { class: "mn", text: m.note }) : null);
}
function fb() {
  const mk = (t, d) => el("button", { type: "button", class: "fb", "data-fb": d, "aria-pressed": "false", text: t });
  return el("span", { class: "fbs" }, mk("多来点", "up"), mk("少来点", "down"));
}
function card(it, role = "") {
  const sc = scent(it), m0 = it.metrics[0];
  const go = goUrl(it) ? el("a", { class: "go", href: goUrl(it), target: "_blank", rel: "noopener noreferrer", "data-act": "open" },
    el("span", { text: it.original ? "读原文" : "看来源" }), icon("out", "ic sm")) : null;
  const drawer = el("div", { class: "drawer" }, el("div", { class: "drawer-in" },
    rest(it).length ? el(it.guide ? "ol" : "ul", { class: "pts" }, rest(it).map(x => el("li", { text: x }))) : null,
    it.best_part ? el("p", { class: "best" }, el("b", { text: "最值得看：" }), it.best_part) : null,
    it.metrics.length > 1 ? el("div", { class: "metrics" }, it.metrics.slice(1).map(m => metricView(m))) : null,
    it.detail ? el("p", { class: "detail", text: it.detail }) : null,
    it.quote ? el("blockquote", { class: "quote", lang: /[a-z]{4}/i.test(it.quote) ? "en" : "zh" }, el("p", { text: it.quote }), it.quote_from ? el("cite", { text: it.quote_from }) : null) : null,
    it.pirs.length ? el("div", { class: "dr-row" }, el("span", { class: "dr-k", text: "关注问题" }),
      el("ul", { class: "pirs" }, it.pirs.map(q => el("li", {}, el("b", { text: q.id }), " ", q.q)))) : null,
    it.sources.length ? el("div", { class: "dr-row" }, el("span", { class: "dr-k", text: `${it.sources.length} 个来源` }),
      el("ul", { class: "srcs" }, it.sources.slice(0, 6).map(s => el("li", {}, safeUrl(s.url) ? el("a", { href: safeUrl(s.url), target: "_blank", rel: "noopener noreferrer", text: srcName(s) }) : srcName(s), el("span", { text: ` · ${s.type}` }))),
        it.sources.length > 6 ? el("li", { class: "more-n", text: `还有 ${it.sources.length - 6} 个` }) : null)) : null,
    it.rank ? el("div", { class: "dr-row" }, el("span", { class: "dr-k", text: "为什么入选" }),
      el("p", { class: "why" }, `${it.rank.role}，总分 ${Number(it.rank.total).toFixed(2)} / 5`, it.rank.dims ? `：${it.rank.dims.map(d => `${d.name} ${d.score}`).join(" · ")}` : "")) : null,
    el("div", { class: "dr-row fb-touch" }, el("span", { class: "dr-k", text: "反馈" }), fb())));
  const a = el("article", { class: `card k-${it.kind} ${role}`, id: `c-${it.id}`, "data-id": it.id, tabindex: "-1", "aria-expanded": "false" },
    el("div", { class: "c-meta" },
      el("span", { class: "kind", text: it.kind_name }), it.bucket_name ? el("span", { class: "bucket", text: it.bucket_name }) : null,
      it.unverified ? el("span", { class: "flag warn", text: "未证实" }) : null, it.wildcard ? el("span", { class: "flag wild", text: "破圈" }) : null,
      el("span", { class: "c-tools" },
        el("button", { type: "button", class: "tool read-b", "data-act": "read", "aria-label": "标为已读", title: "已读（e）" }, icon("check")),
        el("button", { type: "button", class: "tool star-b", "data-act": "star", "aria-label": "收藏", "aria-pressed": "false", title: "收藏（s）" }, icon("mark")))),
    el("h3", { class: "c-title" }, el("span", { text: it.title })),
    it.author ? el("p", { class: "author", text: it.author }) : null,
    lede(it) ? el("p", { class: "c-lede", text: lede(it) }) : null,
    m0 && !it.guide ? metricView(m0, true) : null,
    role === "lead" && it.quote ? el("blockquote", { class: "lead-quote", lang: "en" }, el("p", { text: it.quote }), el("cite", { text: it.quote_from })) : null,
    el("div", { class: "c-foot" },
      go, sc.length ? el("span", { class: "scent" }, sc.map(x => el("span", { text: x }))) : null,
      el("span", { class: "c-hover" }, fb(),
        el("button", { type: "button", class: "more-b", "data-act": "expand", "aria-label": "展开" }, el("span", { class: "more-t", text: "更多" }), icon("chev", "ic sm chev")))),
    drawer);
  return a;
}

// ---------- 页面 ----------
function section(id, title, items) {
  if (!items.length) return null;
  const roles = items.map((_, i) => id === "headlines" ? (i === 0 ? "lead" : "second") : (i === 0 && items.length > 2 ? "first" : ""));
  return el("section", { class: `sec sec-${id}`, id: `s-${id}`, "aria-labelledby": `h-${id}` },
    el("header", { class: "sec-h" }, el("h2", { id: `h-${id}`, text: title }), el("span", { class: "sec-n", text: `${items.length} 条` })),
    el("div", { class: "grid" }, items.map((it, i) => card(it, roles[i]))));
}
function render(b) {
  S.items = SECS.flatMap(([k]) => (b[k] || []).map(it => norm(it, k)));
  const by = k => S.items.filter(i => i.sec === k);
  const st = b.stats || {};
  const statLine = `${st.sources_ok ?? "?"} 个信源 · ${st.candidates ?? "?"} 条候选 · 选出 ${st.items ?? S.items.length} 条${st.read_items != null ? ` · ${st.read_items} 条读了原文` : ""}`;
  const nav = SECS.filter(([k]) => by(k).length).map(([k, t]) =>
    el("a", { class: "nav-i", href: `#s-${k}`, "data-sec": k }, el("span", { class: "nav-t", text: t }), el("span", { class: "nav-n", text: by(k).length })));
  const ring = el("span", { class: "ring", "aria-hidden": "true" });
  const prog = el("span", { class: "prog", title: "已看 / 全部" }, ring, el("span", { class: "prog-t", "data-prog": "" }));
  const seg = el("div", { class: "seg", role: "group", "aria-label": "显示方式" },
    el("button", { type: "button", "aria-pressed": "true", "data-mode": "cards", title: "卡片" }, icon("cards", "ic sm"), el("span", { text: "卡片" })),
    el("button", { type: "button", "aria-pressed": "false", "data-mode": "list", title: "标题" }, icon("list", "ic sm"), el("span", { text: "标题" })));
  const timerB = el("button", { type: "button", class: "tb-b", "data-timer": "", title: "分拣计时" }, icon("timer", "ic sm"), el("span", { text: "计时" }));
  const keysB = el("button", { type: "button", class: "tb-b", "data-help": "", title: "快捷键（?）" }, icon("key", "ic sm"), el("span", { class: "tb-bt", text: "快捷键" }));
  const app = el("div", { class: "app" },
    el("aside", { class: "side" },
      el("p", { class: "side-brand", text: "每日简报" }),
      el("p", { class: "side-date", text: `${md(b.date)} · ${weekday(b.date)}` }),
      el("nav", { class: "nav", "aria-label": "目录" }, nav),
      el("div", { class: "side-foot" }, el("p", { text: "日报" }),
        el("a", { class: "nav-i", href: "#", "aria-current": "page" }, el("span", { class: "nav-t", text: "12月15日 周二" })),
        el("a", { class: "nav-i", href: "#" }, el("span", { class: "nav-t", text: "12月14日 周一" })))),
    el("main", { class: "main" },
      el("header", { class: "tb" },
        el("span", { class: "tb-title", text: `每日简报 · ${md(b.date)}` }),
        el("nav", { class: "tb-nav", "aria-label": "目录" }, nav.map(n => n.cloneNode(true))),
        el("span", { class: "tb-r" }, seg, prog, timerB, keysB)),
      el("div", { class: "page" },
        el("header", { class: "mast" },
          el("p", { class: "nameplate", text: "每日简报" }),
          el("div", { class: "dateline" },
            el("span", { class: "eyebrow", text: `${weekday(b.date)} · 第 2 期${b.sample ? " · 样例数据" : ""}` }),
            el("h1", { class: "date", text: md(b.date) }),
            el("span", { class: "stat", text: statLine }))),
        b.bluf ? el("section", { class: "bluf", "aria-label": "今天的结论" },
          el("h2", { class: "bluf-h", text: "今天三件事" }),
          el("ol", {}, b.bluf.map((x, i) => el("li", {}, el("span", { class: "n", text: i + 1 }), el("span", { class: "t", text: x }))))) : null,
        SECS.map(([k, t]) => section(k, t, by(k))),
        (b.assessment_updates || []).length ? el("section", { class: "sec sec-judg" },
          el("header", { class: "sec-h" }, el("h2", { text: "今天改变的判断" })),
          el("ul", { class: "judg" }, b.assessment_updates.map(u => el("li", {},
            el("p", { class: "jq" }, el("b", { text: u.pir }), " ", u.q || ""),
            el("p", { class: "jj" }, el("span", { class: "wep", text: u.prev_wep ? `${u.prev_wep} → ${u.wep}` : u.wep }), " ", u.judgment))))) : null,
        el("footer", { class: "colo" }, el("p", { text: `生成于 ${new Date(b.generated_at || Date.now()).toLocaleString("zh-CN", { hour12: false })}${b.model ? "，由 " + b.model + " 写作" : ""}` })))));
  document.body.replaceChildren(app,
    el("div", { class: "hud", hidden: true, role: "status", "aria-live": "polite" }),
    helpView());
  sync();
  wire(app);
}
function helpView() {
  const keys = [["j / k", "下一条 / 上一条"], ["o", "打开原文（同时标为已读）"], ["s", "收藏"], ["e", "标为已读 / 未读"], ["Enter 或 x", "展开 / 收起"], ["Esc", "收起，退出当前条"], ["t", "开始 / 结束分拣计时"], ["v", "切换卡片 / 标题"], ["?", "这张表"]];
  return el("div", { class: "help", hidden: true, role: "dialog", "aria-label": "快捷键" },
    el("div", { class: "help-card" }, el("p", { class: "help-h", text: "快捷键" }),
      el("dl", {}, keys.map(([k, t]) => [el("dt", {}, el("kbd", { text: k })), el("dd", { text: t })])),
      el("p", { class: "help-f", text: "按任意键关闭" })));
}

// ---------- 状态同步 ----------
function sync() {
  document.querySelectorAll(".card").forEach(c => {
    const id = c.dataset.id;
    c.classList.toggle("is-read", S.read.has(id));
    c.classList.toggle("is-star", S.star.has(id));
    c.querySelector(".star-b").setAttribute("aria-pressed", String(S.star.has(id)));
    c.querySelector(".read-b").setAttribute("aria-label", S.read.has(id) ? "标为未读" : "标为已读");
  });
  const n = S.items.length, r = S.items.filter(i => S.read.has(i.id)).length;
  document.querySelectorAll("[data-prog]").forEach(x => { x.textContent = `${r} / ${n}`; });
  document.querySelectorAll(".ring").forEach(x => x.style.setProperty("--p", n ? r / n : 0));
}
const cards = () => [...document.querySelectorAll(".card")].filter(c => c.offsetParent);
function setCur(c, { scroll = true } = {}) {
  if (S.cur === c) return;
  if (S.timing && S.cur) decide(S.cur, "跳过");
  S.cur?.classList.remove("cur");
  S.cur = c;
  if (!c) return;
  c.classList.add("cur");
  c.focus({ preventScroll: true });
  if (scroll) {
    const r = c.getBoundingClientRect(), tb = document.querySelector(".tb").offsetHeight;
    if (r.top < tb + 12 || r.bottom > innerHeight - 12)
      scrollBy({ top: r.top - tb - Math.max(16, (innerHeight - tb - r.height) / 3), behavior: reduced.matches ? "auto" : "smooth" });
  }
  if (S.timing) S.timing.start = performance.now();
}
// A 版卡片模式：展开的卡片占满整行，用 View Transitions 让周围卡片滑到新位置；其他情况原地展开
const wideOK = matchMedia("(min-width: 900px)");
function expand(c, open, animate = true) {
  open ??= c.getAttribute("aria-expanded") !== "true";
  if (String(open) === c.getAttribute("aria-expanded")) return;
  const set = () => c.setAttribute("aria-expanded", String(open));
  const morph = cfg.v === "a" && S.mode === "cards" && wideOK.matches && !c.classList.contains("lead") && animate && document.startViewTransition && !reduced.matches;
  if (!morph) return set();
  const sib = [...c.parentNode.children];
  sib.forEach(x => { x.style.viewTransitionName = `vt-${x.dataset.id}`; });
  const t = document.startViewTransition(set);
  t.finished.finally(() => sib.forEach(x => { x.style.viewTransitionName = ""; }));
}
function toggleRead(id, on) { on ??= !S.read.has(id); on ? S.read.add(id) : S.read.delete(id); sync(); }
function toggleStar(id) { S.star.has(id) ? S.star.delete(id) : S.star.add(id); sync(); }
function act(c, what) {
  const id = c.dataset.id;
  if (what === "open") { const a = c.querySelector(".go"); if (a) { window.open(a.href, "_blank", "noopener"); toggleRead(id, true); decide(c, "读原文"); } }
  if (what === "read") { toggleRead(id); if (S.read.has(id)) decide(c, "已读"); }
  if (what === "star") { toggleStar(id); decide(c, "收藏"); }
  if (what === "expand") expand(c);
}
function setMode(mode) {
  if (mode === S.mode) return;
  const go = () => {
    S.mode = mode; root.dataset.mode = mode;
    document.querySelectorAll(".seg button").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.mode === mode)));
    document.querySelectorAll(".card").forEach(c => expand(c, false, false));
  };
  if (document.startViewTransition && !reduced.matches) document.startViewTransition(go); else go();
}

// ---------- 分拣计时：当前条从出现到做出决定的时间；换到下一条算"跳过" ----------
function decide(c, action) {
  const t = S.timing;
  if (!t || !t.start || t.done.has(c.dataset.id)) return;
  t.log.push({ id: c.dataset.id, ms: performance.now() - t.start, action });
  t.done.add(c.dataset.id);
  t.start = null;
  hud();
}
function hud(final) {
  const h = document.querySelector(".hud"), t = S.timing;
  if (!t && !final) { h.hidden = true; return; }
  const log = (t || final).log, avg = log.length ? log.reduce((a, x) => a + x.ms, 0) / log.length / 1000 : 0;
  const med = log.length ? [...log].sort((a, b) => a.ms - b.ms)[Math.floor(log.length / 2)].ms / 1000 : 0;
  h.hidden = false;
  h.replaceChildren(
    el("span", { class: "hud-dot" + (final ? " done" : "") }),
    el("span", { text: final ? `计时结束：判断了 ${log.length} 条，平均 ${avg.toFixed(1)} 秒，中位 ${med.toFixed(1)} 秒` : `计时中 · 已判断 ${log.length} / ${S.items.length} 条${log.length ? ` · 平均 ${avg.toFixed(1)} 秒` : ""}` }),
    final ? el("button", { type: "button", onclick: () => { h.hidden = true; }, text: "关闭" }) : el("button", { type: "button", onclick: toggleTiming, text: "结束 (t)" }));
}
function toggleTiming() {
  if (S.timing) {
    if (S.cur) decide(S.cur, "跳过");
    const t = S.timing; S.timing = null;
    const rec = { at: new Date().toISOString(), v: cfg.v, data: cfg.data, m: cfg.m, font: cfg.font, w: innerWidth, log: t.log };
    try { const k = "proto-timing"; const all = JSON.parse(localStorage.getItem(k) || "[]"); all.push(rec); localStorage.setItem(k, JSON.stringify(all)); } catch { /* 隐私模式 */ }
    parent !== window && parent.postMessage({ type: "timing", rec }, location.origin);
    document.querySelector("[data-timer]").classList.remove("on");
    hud(t);
    return;
  }
  S.timing = { log: [], done: new Set(), start: null };
  document.querySelector("[data-timer]").classList.add("on");
  scrollTo({ top: 0 });
  S.cur?.classList.remove("cur"); S.cur = null;
  setCur(cards()[0], { scroll: false });
  hud();
}

// ---------- 事件 ----------
function wire(app) {
  app.addEventListener("click", e => {
    const c = e.target.closest(".card");
    const b = e.target.closest("[data-act]");
    const m = e.target.closest("[data-mode]");
    const f = e.target.closest("[data-fb]");
    if (m) return setMode(m.dataset.mode);
    if (e.target.closest("[data-timer]")) return toggleTiming();
    if (e.target.closest("[data-help]")) return help(true);
    if (f) { const on = f.getAttribute("aria-pressed") !== "true"; f.parentNode.querySelectorAll(".fb").forEach(x => x.setAttribute("aria-pressed", "false")); f.setAttribute("aria-pressed", String(on)); return; }
    if (!c) return;
    setCur(c, { scroll: false });
    if (b) {
      if (b.dataset.act === "open") { toggleRead(c.dataset.id, true); decide(c, "读原文"); return; }  // 链接自己打开
      e.preventDefault(); return act(c, b.dataset.act);
    }
    if (e.target.closest("a, .drawer")) return;
    if (getSelection().toString()) return;
    expand(c);
  });
  app.addEventListener("pointerover", e => {
    if (!S.timing || e.pointerType === "touch") return;
    const c = e.target.closest(".card");
    if (c && c !== S.cur) setCur(c, { scroll: false });
  });
  // 目录跟随滚动
  const links = document.querySelectorAll(".nav-i[data-sec]");
  const io = new IntersectionObserver(es => es.forEach(x => {
    if (x.isIntersecting) links.forEach(a => a.classList.toggle("on", a.dataset.sec === x.target.id.slice(2)));
  }), { rootMargin: "-20% 0px -70% 0px" });
  document.querySelectorAll(".sec[id]").forEach(s => io.observe(s));
  new IntersectionObserver(([x]) => document.querySelector(".tb").classList.toggle("stuck", !x.isIntersecting), { rootMargin: "-60px 0px 0px 0px" })
    .observe(document.querySelector(".mast"));
}
function help(show) { const h = document.querySelector(".help"); h.hidden = !show; }
addEventListener("keydown", e => {
  if (e.metaKey || e.ctrlKey || e.altKey || e.target.closest?.("input, textarea")) return;
  const h = document.querySelector(".help");
  if (h && !h.hidden) { help(false); e.preventDefault(); return; }
  const list = cards(), i = list.indexOf(S.cur);
  const k = e.key;
  if (k === "j" || k === "ArrowDown" && S.cur) { e.preventDefault(); setCur(list[Math.min(list.length - 1, i + 1)]); }
  else if (k === "k" || k === "ArrowUp" && S.cur) { e.preventDefault(); setCur(list[Math.max(0, i - 1)]); }
  else if (k === "?") help(true);
  else if (k === "t") toggleTiming();
  else if (k === "v") setMode(S.mode === "cards" ? "list" : "cards");
  else if (!S.cur) return;
  else if (k === "o") act(S.cur, "open");
  else if (k === "s") act(S.cur, "star");
  else if (k === "e") act(S.cur, "read");
  else if (k === "Enter" || k === "x") { if (!e.target.closest("a, button")) { e.preventDefault(); act(S.cur, "expand"); } }
  else if (k === "Escape") { expand(S.cur, false); S.cur.classList.remove("cur"); S.cur = null; }
});

// ---------- 测量（给对比页和报告用） ----------
function rgb(s) { const m = s.match(/[\d.]+/g) || []; return m.map(Number); }
function lum([r, g, b]) { const f = c => { c /= 255; return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4; }; return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b); }
function bgOf(n) {
  const stack = [];
  for (let x = n; x; x = x.parentElement) { const c = rgb(getComputedStyle(x).backgroundColor); if (c.length && (c[3] ?? 1) > 0) { stack.push(c); if ((c[3] ?? 1) >= 1) break; } }
  let out = rgb(getComputedStyle(document.documentElement).backgroundColor).slice(0, 3);
  if (!out.length) out = [255, 255, 255];
  for (const c of stack.reverse()) { const a = c[3] ?? 1; out = out.map((v, i) => v * (1 - a) + c[i] * a); }
  return out;
}
function contrast(sel) {
  const n = document.querySelector(sel); if (!n) return null;
  const fg = rgb(getComputedStyle(n).color), bg = bgOf(n), a = fg[3] ?? 1;
  const f = fg.slice(0, 3).map((v, i) => v * a + bg[i] * (1 - a));
  const [l1, l2] = [lum(f), lum(bg)].sort((x, y) => y - x);
  return +((l1 + 0.05) / (l2 + 0.05)).toFixed(2);
}
function perLine(sel) {
  const xs = [...document.querySelectorAll(sel)].filter(n => n.offsetParent).map(n => {
    const fs = parseFloat(getComputedStyle(n).fontSize), w = n.getBoundingClientRect().width;
    return Math.round(w / fs);  // 中文一个字约 1em 宽
  }).sort((a, b) => a - b);
  return xs.length ? { median: xs[xs.length >> 1], min: xs[0], max: xs[xs.length - 1] } : null;
}
window.__measure = async () => {
  await document.fonts.ready;
  const cs = cards(), tbH = document.querySelector(".tb").offsetHeight;
  const vis = top => cs.filter(c => { const r = c.querySelector(".c-title").getBoundingClientRect(); return r.top + scrollY >= top + tbH && r.bottom + scrollY <= top + innerHeight; }).length;
  const firstCard = cs[0].getBoundingClientRect().top + scrollY;
  const fontRes = performance.getEntriesByType("resource").filter(r => /fonts\.(gstatic|googleapis)/.test(r.name));
  return {
    cfg, viewport: [innerWidth, innerHeight],
    firstScreenTitles: vis(0),
    perScreenFromFirstCard: vis(firstCard - tbH - 8),
    perScreenAI: vis(document.getElementById("s-ai").getBoundingClientRect().top + scrollY - tbH),
    pageScreens: +(document.documentElement.scrollHeight / innerHeight).toFixed(1),
    charsPerLine: { lede: perLine(".c-lede"), title: perLine(".card:not(.lead) .c-title") },
    contrast: { title: contrast(".card .c-title"), lede: contrast(".card .c-lede"), scent: contrast(".card .scent"), meta: contrast(".card .bucket"), metricLabel: contrast(".card .ml") },
    fonts: { readyMs: Math.round(fontsReadyAt - T0), requests: fontRes.length, kb: Math.round(fontRes.reduce((a, r) => a + (r.transferSize || 0), 0) / 1024), title: getComputedStyle(document.querySelector(".c-title")).fontFamily },
  };
};
// 动画测试：依次展开、收起 6 张卡，记录每帧间隔
window.__animTest = async () => {
  const cs = cards().slice(0, 6), gaps = [];
  let last = performance.now(), run = true;
  const tick = t => { gaps.push(t - last); last = t; if (run) requestAnimationFrame(tick); };
  requestAnimationFrame(tick);
  for (const c of cs) { expand(c, true); await new Promise(r => setTimeout(r, 450)); expand(c, false); await new Promise(r => setTimeout(r, 450)); }
  setMode("list"); await new Promise(r => setTimeout(r, 600)); setMode("cards"); await new Promise(r => setTimeout(r, 600));
  run = false;
  const s = gaps.slice(2).sort((a, b) => a - b);
  return { frames: s.length, p50: +s[s.length >> 1].toFixed(1), p95: +s[Math.floor(s.length * 0.95)].toFixed(1), max: +s[s.length - 1].toFixed(1), over25ms: s.filter(x => x > 25).length };
};

let fontsReadyAt = 0;
load().then(render).then(() => document.fonts.ready).then(() => { fontsReadyAt = performance.now(); root.classList.add("ready"); })
  .catch(e => { document.body.textContent = `加载失败：${e.message}`; console.error(e); });
