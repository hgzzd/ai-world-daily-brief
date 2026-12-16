// 基础：DOM 小工具、图标、弹簧动画、数据加载、已读和收藏、路由和筛选。
"use strict";

// ---------- 小工具 ----------
export function el(tag, attrs = {}, ...children) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === false || v == null) continue;
    if (k === "class") e.className = v;
    else if (k === "text") e.textContent = v;
    else if (k.startsWith("on") && typeof v === "function") e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v === true ? "" : String(v));
  }
  for (const c of children.flat(Infinity)) {
    if (c == null || c === false) continue;
    e.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return e;
}
// replaceChildren 会把 null 写成文字 "null"，这里先滤掉
export function fill(node, ...kids) { node.replaceChildren(...kids.flat(Infinity).filter(k => k != null && k !== false)); }
export function safeUrl(u) {
  try { const x = new URL(u); return x.protocol === "https:" || x.protocol === "http:" ? x.href : null; }
  catch { return null; }
}
export async function api(path, opt) {
  const r = await fetch(path, opt);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}
export function post(path, body) {
  return api(path, { method: "POST", headers: { "Content-Type": "application/json", "X-InfoBrief": "1" }, body: JSON.stringify(body) });
}
const WEEKDAYS = ["星期日", "星期一", "星期二", "星期三", "星期四", "星期五", "星期六"];
export function parseDate(s) { const [y, m, d] = s.split("-").map(Number); return new Date(y, m - 1, d); }
export function fmtDate(s) { const d = parseDate(s); return `${d.getFullYear()} 年 ${d.getMonth() + 1} 月 ${d.getDate()} 日 · ${WEEKDAYS[d.getDay()]}`; }
export function fmtShort(s) { const d = parseDate(s); return `${d.getMonth() + 1} 月 ${d.getDate()} 日`; }
export function fmtMD(s) { const d = parseDate(s); return `${d.getMonth() + 1}月${d.getDate()}日`; }
export function weekday(s) { return WEEKDAYS[parseDate(s).getDay()]; }
export function ago(iso) {
  const h = (Date.now() - new Date(iso).getTime()) / 36e5;
  if (h < 1) return `${Math.max(1, Math.round(h * 60))} 分钟前`;
  if (h < 48) return `${Math.round(h)} 小时前`;
  return `${Math.round(h / 24)} 天前`;
}
export const reduced = matchMedia("(prefers-reduced-motion: reduce)");
export const narrow = matchMedia("(max-width: 899px)");  // 侧栏变抽屉
export const store = {
  get(k, d) { try { return localStorage.getItem(k) ?? d; } catch { return d; } },
  set(k, v) { try { localStorage.setItem(k, v); } catch { /* 隐私模式 */ } },
};

// ---------- 主题：跟系统 / 浅色 / 深色（index.html 里有一行先套上，避免闪一下） ----------
export const THEMES = [["auto", "跟随系统", "auto"], ["light", "浅色", "sun"], ["dark", "深色", "moon"]];
export function getTheme() { const t = store.get("brief-theme", "auto"); return THEMES.some(x => x[0] === t) ? t : "auto"; }
export function setTheme(t) {
  store.set("brief-theme", t);
  if (t === "auto") delete document.documentElement.dataset.theme; else document.documentElement.dataset.theme = t;
  window.dispatchEvent(new Event("theme"));
}

// ---------- 图标（线条风格） ----------
const ICONS = {
  search: '<circle cx="10.5" cy="10.5" r="6.5"/><path d="M15.5 15.5 20 20"/>',
  bookmark: '<path d="M7 4h10a1 1 0 0 1 1 1v15l-6-4-6 4V5a1 1 0 0 1 1-1z"/>',
  check: '<path d="M5 12.5 10 17l9-10"/>',
  checks: '<path d="M3 12.5 7.5 17 16 7.5M12 16l1 1 8.5-9.5"/>',
  sidebar: '<rect x="3.5" y="5" width="17" height="14" rx="2.5"/><path d="M9.5 5v14"/>',
  chevron: '<path d="m9 6 6 6-6 6"/>',
  down: '<path d="m7 10 5 5 5-5"/>',
  out: '<path d="M8 16 16 8M10 8h6v6"/>',
  cards: '<rect x="4" y="4" width="16" height="7" rx="1.8"/><rect x="4" y="13" width="16" height="7" rx="1.8"/>',
  list: '<path d="M8 6h12M8 12h12M8 18h12M4 6h.01M4 12h.01M4 18h.01"/>',
  prev: '<path d="m15 6-6 6 6 6"/>',
  next: '<path d="m9 6 6 6-6 6"/>',
  news: '<rect x="4" y="4" width="16" height="16" rx="3"/><path d="M8 9h8M8 13h8M8 17h5"/>',
  calendar: '<rect x="4" y="5.5" width="16" height="14.5" rx="2.5"/><path d="M4 10h16M8.5 3.5v4M15.5 3.5v4"/>',
  scale: '<path d="M12 4v16M7 20h10M5 8h14M5 8l-2.5 6a3 3 0 0 0 5 0L5 8zM19 8l-2.5 6a3 3 0 0 0 5 0L19 8z"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2.5v2M12 19.5v2M4.6 4.6l1.4 1.4M18 18l1.4 1.4M2.5 12h2M19.5 12h2M4.6 19.4 6 18M18 6l1.4-1.4"/>',
  moon: '<path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z"/>',
  auto: '<circle cx="12" cy="12" r="8"/><path d="M12 4v16a8 8 0 0 0 0-16z" fill="currentColor" stroke="none"/>',
  keyboard: '<rect x="3" y="6" width="18" height="12" rx="2.5"/><path d="M7 10h.01M11 10h.01M15 10h.01M8 14h8"/>',
  antenna: '<circle cx="12" cy="12" r="2"/><path d="M8.5 8.5a5 5 0 0 0 0 7M15.5 8.5a5 5 0 0 1 0 7M5.6 5.6a9 9 0 0 0 0 12.8M18.4 5.6a9 9 0 0 1 0 12.8"/>',
};
export function icon(name, cls = "ic") {
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  s.setAttribute("viewBox", "0 0 24 24");
  s.setAttribute("class", cls);
  s.setAttribute("aria-hidden", "true");
  s.innerHTML = ICONS[name] || "";  // 只用上面写死的图标，没有外部内容
  return s;
}

// ---------- 弹簧：从当前值出发、带速度、随时可以打断 ----------
// response：大约多久到位（秒）；damping：1 不回弹。值的单位是"进度"（0 到 1）。
export function spring({ from, to, velocity = 0, response = 0.35, damping = 1, onUpdate, onDone }) {
  const k = (2 * Math.PI / response) ** 2, c = 4 * Math.PI * damping / response;
  let x = from, v = velocity, last = performance.now(), raf = 0;
  const step = t => {
    const dt = Math.min(0.064, (t - last) / 1000); last = t;
    const n = Math.max(1, Math.ceil(dt / 0.004)), h = dt / n;
    for (let i = 0; i < n; i++) { v += (-k * (x - to) - c * v) * h; x += v * h; }
    if (Math.abs(x - to) < 0.0015 && Math.abs(v) < 0.02) { x = to; v = 0; onUpdate(x); onDone?.(); return; }
    onUpdate(x);
    raf = requestAnimationFrame(step);
  };
  raf = requestAnimationFrame(step);
  return { stop() { cancelAnimationFrame(raf); }, get value() { return x; }, get velocity() { return v; } };
}
// 苹果的落点预测：按松手速度推算会滑到哪（px/s → px）
export function project(v, rate = 0.998) { return (v / 1000) * rate / (1 - rate); }

const running = new WeakMap();
// 出现 / 消失：透明度加轻微缩放，从触发它的地方展开；减少动态效果时只淡入淡出。instant：键盘触发的，直接出现、直接消失
export function presence(node, show, { origin, scale = 0.96, y = 0, onHidden, instant = false } = {}) {
  const prev = running.get(node);
  if (instant) {
    prev?.stop(); running.delete(node);
    node.style.opacity = show ? "1" : "0"; node.style.transform = "";
    if (show) node.hidden = false; else { node.hidden = true; onHidden?.(); }
    return;
  }
  const start = prev ? prev.value : (show ? 0 : 1);
  const vel = prev ? prev.velocity : 0;
  prev?.stop();
  if (show) node.hidden = false;
  if (origin) node.style.transformOrigin = origin;
  const apply = p => {
    node.style.opacity = String(Math.max(0, Math.min(1, p)));
    node.style.transform = reduced.matches ? "" : `translateY(${(1 - p) * y}px) scale(${scale + (1 - scale) * p})`;
  };
  const a = spring({ from: start, to: show ? 1 : 0, velocity: vel, response: reduced.matches ? 0.18 : show ? 0.3 : 0.22,
    onUpdate: apply,
    onDone: () => { running.delete(node); if (!show) { node.hidden = true; onHidden?.(); } else node.style.transform = ""; } });
  running.set(node, a);
}

// ---------- 数据 ----------
export const S = { dates: null, weekly: [], reasons: { up: [], down: [] }, votes: {}, read: new Map(), stars: new Set(), day: null };
export const KINDS = { release: "产品发布", research: "研究", data: "数据", policy: "政策规则", event: "事件", opinion: "观点长文", market: "预测市场" };
export const SECTIONS = [["headlines", "要闻"], ["ai", "AI"], ["world", "世界"], ["deep_reads", "导读"]];

export async function boot() {
  const [d, reasons, marks] = await Promise.all([api("/api/dates"), api("/api/feedback-reasons").catch(() => null), api("/api/marks").catch(() => ({}))]);
  S.dates = d.briefs; S.weekly = d.weekly;
  if (reasons) S.reasons = reasons;
  S.read = new Map(Object.entries(marks.read || {}).map(([k, v]) => [k, new Set(v)]));
  S.stars = new Set((marks.stars || []).map(s => `${s.date}/${s.id}`));
}
// 新旧两种简报统一成一种形状；旧版没有 kind、points，用 why 当要点
function normalize(it, section, date) {
  const guide = section === "deep_reads";
  return Object.assign({}, it, {
    date, section, guide,
    key: `${date}/${it.id}`,
    kind: it.kind || (guide ? "guide" : "legacy"),
    kind_name: it.kind_name || (guide ? (it.conclusion ? "导读" : "深读") : "快讯"),
    points: it.points || (it.why ? [it.why] : []),
    metrics: it.metrics || [],
    pirs: it.pirs || [],
    sources: it.sources || [],
  });
}
export async function loadDay(date) {
  if (!date || !S.dates.includes(date)) date = S.dates[0];
  const [b, votes] = await Promise.all([api(`/api/brief/${date}`), api(`/api/feedback?date=${date}`).catch(() => ({}))]);
  S.votes = votes;
  const sec = Object.fromEntries(SECTIONS.map(([k]) => [k, (b[k] || []).map(it => normalize(it, k, date))]));
  const items = [...sec.headlines, ...sec.ai, ...sec.world, ...sec.deep_reads];
  S.day = { date, brief: b, sec, items, i: S.dates.indexOf(date) };
  return S.day;
}
export async function loadStars() {
  const r = await api("/api/stars");
  S.votes = {};
  return r.stars.map(s => normalize(s.item, /^d/.test(s.item.id) ? "deep_reads" : s.item.section || "ai", s.date));
}

// ---------- 已读和收藏 ----------
export const isRead = it => (S.read.get(it.date) || new Set()).has(it.id);
export const isStar = it => S.stars.has(it.key || `${it.date}/${it.id}`);
function absorb(r) {
  S.read.set(r.date, new Set(r.read));
  for (const k of [...S.stars]) if (k.startsWith(r.date + "/")) S.stars.delete(k);
  r.stars.forEach(id => S.stars.add(`${r.date}/${id}`));
  syncMarks();
}
export function setRead(date, ids, read = true) {
  const cur = S.read.get(date) || new Set();
  ids.forEach(id => read ? cur.add(id) : cur.delete(id));  // 先改界面，再存
  S.read.set(date, cur); syncMarks();
  return post("/api/marks", { date, ids, read }).then(absorb).catch(() => {});
}
export function toggleStar(it) {
  const on = !isStar(it);
  on ? S.stars.add(it.key) : S.stars.delete(it.key); syncMarks();
  return post("/api/marks", { date: it.date, ids: [it.id], star: on }).then(absorb).catch(() => {});
}
export function progress(items = S.day?.items || []) {
  return { read: items.filter(isRead).length, total: items.length };
}
// 页面上带 data-key 的东西，按当前状态刷新样式和文字
export function syncMarks() {
  document.querySelectorAll("[data-key]").forEach(n => {
    const [date, id] = n.dataset.key.split("/");
    n.classList.toggle("is-read", isRead({ date, id }));
    n.classList.toggle("is-star", isStar({ date, id }));
  });
  document.querySelectorAll("[data-star-btn]").forEach(b => {
    const on = S.stars.has(b.dataset.starBtn);
    b.setAttribute("aria-pressed", String(on));
    b.setAttribute("aria-label", on ? "取消收藏" : "收藏");
  });
  document.querySelectorAll("[data-read-btn]").forEach(b => {
    const [date, id] = b.dataset.readBtn.split("/");
    const on = isRead({ date, id });
    b.setAttribute("aria-pressed", String(on));
    b.setAttribute("aria-label", on ? "标为未读" : "标为已读");
  });
  const p = progress();
  document.querySelectorAll("[data-progress]").forEach(n => { n.textContent = `${p.read} / ${p.total}`; });
  document.querySelectorAll("[data-progress-bar]").forEach(n => { n.style.setProperty("--p", p.total ? p.read / p.total : 0); });
  document.querySelectorAll("[data-stars-count]").forEach(n => { n.textContent = S.stars.size || ""; });
}

// ---------- 路由和筛选 ----------
export function route() {
  const h = location.hash.replace(/^#\/?/, "");
  const [path, qs] = h.split("?");
  const params = new URLSearchParams(qs || "");
  let m;
  if (path === "stars" || path === "weekly" || path === "judgments" || path === "sources") return { view: path, params };
  if ((m = path.match(/^w\/(\d{4}-W\d{2})$/))) return { view: "weekly", id: m[1], params };
  if ((m = path.match(/^d\/(\d{4}-\d{2}-\d{2})$/))) return { view: "day", date: m[1], params };
  return { view: "day", date: null, params };
}
export function hrefDay(date, params) {
  const q = params ? params.toString() : "";
  return `#/d/${date}${q ? "?" + q : ""}`;
}
export const FACETS = [
  { key: "kind", name: "类型" }, { key: "bucket", name: "领域" }, { key: "pir", name: "关注问题" }, { key: "status", name: "状态" },
];
const STATUS = { unread: "未读", star: "已收藏", original: "读到原文" };
export function getFilters(params) {
  return Object.fromEntries(FACETS.map(f => [f.key, params.get(f.key) || ""]).filter(([, v]) => v));
}
function hit(it, key, v) {
  if (key === "kind") return it.kind === v;
  if (key === "bucket") return it.bucket === v;
  if (key === "pir") return it.pirs.some(q => q.id === v);
  if (key === "status") return v === "unread" ? !isRead(it) : v === "star" ? isStar(it) : !!(it.original && !it.original.partial);
  return true;
}
export function applyFilters(items, f) {
  return items.filter(it => Object.entries(f).every(([k, v]) => hit(it, k, v)));
}
// 某一项筛选的选项和条数：条数按"其他条件不变、只换这一项"来算
export function facetOptions(items, f, key) {
  const others = Object.fromEntries(Object.entries(f).filter(([k]) => k !== key));
  const base = applyFilters(items, others);
  const opts = new Map();
  const add = (v, label) => { if (!opts.has(v)) opts.set(v, { value: v, label, count: 0 }); opts.get(v).count++; };
  for (const it of base) {
    if (key === "kind" && KINDS[it.kind]) add(it.kind, it.kind_name);
    if (key === "bucket" && it.bucket) add(it.bucket, it.bucket_name);
    if (key === "pir") it.pirs.forEach(q => add(q.id, `${q.id} ${q.q}`));
  }
  if (key === "status") for (const [v, label] of Object.entries(STATUS)) opts.set(v, { value: v, label, count: base.filter(it => hit(it, key, v)).length });
  const list = [...opts.values()];
  if (key !== "status") list.sort((a, b) => b.count - a.count || a.label.localeCompare(b.label, "zh"));
  return [{ value: "", label: "全部", count: base.length }, ...list];
}
export function filterLabel(items, f, key) {
  const v = f[key];
  if (!v) return null;
  const o = facetOptions(items, f, key).find(x => x.value === v);
  return o ? (key === "pir" ? v : o.label) : v;
}
export function setFilter(key, value) {
  const r = route();
  if (value) r.params.set(key, value); else r.params.delete(key);
  r.params.delete("focus");
  history.replaceState(null, "", hrefDay(S.day.date, r.params));
  window.dispatchEvent(new Event("filters"));
}
export function clearFilters() {
  history.replaceState(null, "", hrefDay(S.day.date));
  window.dispatchEvent(new Event("filters"));
}
