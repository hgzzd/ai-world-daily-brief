// 交互部件：筛选菜单、侧栏抽屉、目录跟随滚动、搜索面板。
import { el, icon, fill, spring, project, presence, reduced, narrow, store, route, hrefDay, S, KINDS,
  fmtShort, weekday, facetOptions, filterLabel, setFilter } from "./core.js";

// ---------- 弹出菜单：从按钮展开，方向键选，Esc 关 ----------
let openMenu = null;
export function menu(trigger, options, onPick, { label = "" } = {}) {
  if (openMenu) { const same = openMenu.trigger === trigger; openMenu.close(); if (same) return; }
  const items = options.map(o => el("button", { type: "button", role: "menuitemradio", class: "menu-item", "aria-checked": String(!!o.checked), disabled: o.count === 0 && !o.checked },
    el("span", { class: "menu-check" }, icon("check")), el("span", { class: "menu-label", text: o.label }), o.count != null ? el("span", { class: "menu-count", text: o.count }) : null));
  const box = el("div", { class: "menu", role: "menu", "aria-label": label, style: "opacity:0" }, items);
  document.body.append(box);
  const r = trigger.getBoundingClientRect();
  const w = Math.min(360, innerWidth - 24);
  box.style.maxWidth = w + "px";
  const bw = Math.min(box.offsetWidth, w);
  let left = r.left, top = r.bottom + 6;
  if (left + bw > innerWidth - 12) left = Math.max(12, r.right - bw);
  const bh = Math.min(box.offsetHeight, innerHeight - 24);
  if (top + bh > innerHeight - 12 && r.top - bh - 6 > 12) top = r.top - bh - 6;
  box.style.left = left + "px"; box.style.top = top + "px";
  box.style.maxHeight = Math.max(160, innerHeight - top - 16) + "px";
  trigger.setAttribute("aria-expanded", "true");
  presence(box, true, { origin: `${r.left + r.width / 2 - left}px ${r.top < top ? -6 : bh}px`, scale: 0.94 });
  const enabled = () => items.filter(b => !b.disabled);
  const focusAt = i => { const e = enabled(); e[(i + e.length) % e.length]?.focus(); };
  const close = (refocus = true) => {
    document.removeEventListener("pointerdown", outside, true);
    trigger.setAttribute("aria-expanded", "false");
    presence(box, false, { onHidden: () => box.remove() });
    if (refocus) trigger.focus({ preventScroll: true });
    openMenu = null;
  };
  const outside = e => { if (!box.contains(e.target) && !trigger.contains(e.target)) close(false); };
  document.addEventListener("pointerdown", outside, true);
  box.addEventListener("keydown", e => {
    const i = enabled().indexOf(document.activeElement);
    if (e.key === "ArrowDown") { e.preventDefault(); focusAt(i + 1); }
    else if (e.key === "ArrowUp") { e.preventDefault(); focusAt(i - 1); }
    else if (e.key === "Home") { e.preventDefault(); focusAt(0); }
    else if (e.key === "End") { e.preventDefault(); focusAt(-1); }
    else if (e.key === "Escape") { e.preventDefault(); close(); }
    else if (e.key === "Tab") close(false);
  });
  items.forEach((b, i) => b.addEventListener("click", () => { close(); onPick(options[i].value); }));
  (items.find(b => b.getAttribute("aria-checked") === "true" && !b.disabled) || enabled()[0])?.focus({ preventScroll: true });
  openMenu = { trigger, close };
}
// 一个筛选按钮：显示"类型"和已选的值
export function facetButton(items, f, facet, cls = "facet") {
  const cur = filterLabel(items, f, facet.key);
  const b = el("button", { type: "button", class: cls + (cur ? " on" : ""), "aria-haspopup": "menu", "aria-expanded": "false" },
    el("span", { class: "facet-name", text: facet.name }), cur ? el("span", { class: "facet-val", text: cur }) : null, icon("down", "ic sm"));
  b.addEventListener("click", () => menu(b, facetOptions(items, f, facet.key).map(o => ({ ...o, checked: (f[facet.key] || "") === o.value })),
    v => setFilter(facet.key, v), { label: facet.name }));
  return b;
}

// ---------- 抽屉（窄屏的侧栏）：跟手拖动，松手按速度决定关还是弹回 ----------
export function drawer(panel, scrim) {
  let p = 0, anim = null;
  const apply = v => {
    p = v;
    const over = v > 1 ? 1 + (v - 1) * 0.15 : v;  // 拉过头有阻力
    panel.style.transform = `translateX(${(over - 1) * 100}%)`;
    scrim.style.opacity = String(Math.max(0, Math.min(1, v)));
  };
  const setOpen = on => { panel.inert = narrow.matches && !on; panel.classList.toggle("drawer-open", on); };
  const to = (target, velocity = 0) => {
    anim?.stop(); scrim.hidden = false;
    if (target === 1) { setOpen(true); panel.querySelector("button, a")?.focus({ preventScroll: true }); }
    anim = spring({ from: p, to: target, velocity, response: reduced.matches ? 0.15 : 0.32, onUpdate: apply,
      onDone: () => { if (target === 0) { setOpen(false); scrim.hidden = true; } } });
  };
  const reset = () => {
    anim?.stop();
    if (narrow.matches) { apply(0); setOpen(false); } else { panel.style.transform = ""; panel.inert = false; }
    scrim.hidden = true;
  };
  narrow.addEventListener("change", reset);
  reset();
  scrim.addEventListener("click", () => to(0));
  panel.addEventListener("keydown", e => { if (e.key === "Escape" && narrow.matches && p > 0.5) { to(0); document.querySelector("[data-drawer-btn]")?.focus(); } });
  // 拖动：先过 10px 的门槛确认是横向，再 1:1 跟手
  let drag = null;
  panel.addEventListener("pointerdown", e => {
    if (!narrow.matches || e.button !== 0) return;
    drag = { x0: e.clientX, y0: e.clientY, p0: p, w: panel.offsetWidth, hist: [[e.timeStamp, e.clientX]], on: false, id: e.pointerId };
  });
  panel.addEventListener("pointermove", e => {
    if (!drag || e.pointerId !== drag.id) return;
    const dx = e.clientX - drag.x0, dy = e.clientY - drag.y0;
    if (!drag.on) {
      if (Math.abs(dx) < 10 && Math.abs(dy) < 10) return;
      if (Math.abs(dy) > Math.abs(dx)) { drag = null; return; }  // 竖着滑是滚动
      drag.on = true; anim?.stop(); panel.setPointerCapture(e.pointerId);
    }
    drag.hist.push([e.timeStamp, e.clientX]); if (drag.hist.length > 6) drag.hist.shift();
    apply(drag.p0 + dx / drag.w);
  });
  const end = e => {
    if (!drag || e.pointerId !== drag.id) return;
    const d = drag; drag = null;
    if (!d.on) return;
    const [t0, x0] = d.hist[0], [t1, x1] = d.hist[d.hist.length - 1];
    const vx = t1 > t0 ? (x1 - x0) / ((t1 - t0) / 1000) : 0;  // px/s
    to(p + project(vx) / d.w > 0.5 ? 1 : 0, vx / d.w);
  };
  panel.addEventListener("pointerup", end);
  panel.addEventListener("pointercancel", end);
  return { open: () => to(1), close: () => to(0), get isOpen() { return p > 0.5; } };
}

// ---------- 目录跟着滚动高亮 ----------
let spyIO = null;
export function spy(sections, cb, root = null) {
  spyIO?.disconnect();
  const vis = new Set();
  spyIO = new IntersectionObserver(entries => {
    for (const e of entries) e.isIntersecting ? vis.add(e.target) : vis.delete(e.target);
    const cur = sections.find(s => vis.has(s.node));
    if (cur) cb(cur.id);
  }, { root, rootMargin: "-25% 0px -65% 0px" });
  sections.forEach(s => s.node && spyIO.observe(s.node));
}
export function stopSpy() { spyIO?.disconnect(); spyIO = null; }
export function flash(node) {
  if (!node) return;
  node.scrollIntoView({ block: "center", behavior: reduced.matches ? "auto" : "smooth" });
  node.classList.remove("flash"); void node.offsetWidth; node.classList.add("flash");
}

// ---------- 搜索面板：从搜索框展开，结果按日期分组 ----------
let pal = null;
const KIND_KEY = Object.fromEntries(Object.entries(KINDS).map(([k, v]) => [v, k]));
function highlight(text, terms) {
  if (!terms?.length || !text) return [text];
  const low = text.toLowerCase(), out = [];
  let i = 0;
  while (i < text.length) {
    let best = -1, len = 0;
    for (const t of terms) { const j = low.indexOf(t.toLowerCase(), i); if (j >= 0 && (best < 0 || j < best)) { best = j; len = t.length; } }
    if (best < 0) { out.push(text.slice(i)); break; }
    if (best > i) out.push(text.slice(i, best));
    out.push(el("mark", { text: text.slice(best, best + len) }));
    i = best + len;
  }
  return out;
}
export function goTo(date, id) {
  const r = route();
  if (r.view === "day" && S.day?.date === date && (r.date || S.dates[0]) === date) {
    history.replaceState(null, "", hrefDay(date, new URLSearchParams({ focus: id })));
    window.dispatchEvent(new Event("filters"));
    return;
  }
  location.hash = hrefDay(date, new URLSearchParams({ focus: id }));
}
// instant：用 / 或 ⌘K 打开的，直接出现（键盘操作不带动画）
export function openSearch(anchor, { instant = false } = {}) {
  if (pal) { pal.input.focus(); return; }
  const back = document.activeElement;
  let scope = store.get("brief-scope", "all");
  const input = el("input", { type: "text", class: "pal-input", role: "combobox", "aria-expanded": "true", "aria-controls": "pal-list",
    "aria-autocomplete": "list", placeholder: "搜索所有日期的简报", "aria-label": "搜索简报", autocomplete: "off", spellcheck: "false", enterkeyhint: "search" });
  const scopes = [["all", "全部"], ["title", "标题"], ["body", "正文"]].map(([v, l]) =>
    el("button", { type: "button", class: "pal-scope-b", "aria-pressed": String(v === scope), "data-v": v }, l));
  const list = el("div", { class: "pal-list", id: "pal-list", role: "listbox", "aria-label": "搜索结果" });
  const foot = el("div", { class: "pal-foot", "aria-live": "polite" });
  const esc = el("button", { type: "button", class: "pal-esc", "aria-label": "关闭搜索" }, el("span", { class: "pal-esc-k", text: "esc" }), el("span", { class: "pal-esc-t", text: "取消" }));
  const box = el("div", { class: "palette", role: "dialog", "aria-modal": "true", "aria-label": "搜索简报", style: "opacity:0" },
    el("div", { class: "pal-field" }, icon("search"), input, esc),
    el("div", { class: "pal-scope", role: "group", "aria-label": "搜索范围" }, el("span", { class: "pal-scope-l", text: "范围" }), scopes),
    list, foot);
  const scrim = el("div", { class: "pal-scrim", style: "opacity:0" });
  document.body.append(scrim, box);
  const ar = (anchor || input).getBoundingClientRect(), br = box.getBoundingClientRect();
  presence(scrim, true, { scale: 1, instant });
  presence(box, true, { origin: anchor ? `${ar.left + ar.width / 2 - br.left}px ${ar.top + ar.height / 2 - br.top}px` : "50% 0", scale: 0.92, instant });
  input.focus();
  let results = [], active = -1, ctrl = null, terms = [];
  const opts = () => [...list.querySelectorAll("[role=option]")];
  const setActive = i => {
    const o = opts(); if (!o.length) { active = -1; input.removeAttribute("aria-activedescendant"); return; }
    active = (i + o.length) % o.length;
    o.forEach((n, j) => n.setAttribute("aria-selected", String(j === active)));
    input.setAttribute("aria-activedescendant", o[active].id);
    o[active].scrollIntoView({ block: "nearest" });
  };
  const hint = () => {
    fill(list, el("div", { class: "pal-empty" },
      el("p", { text: "搜标题、要点、数字和原文正文。" }), el("p", { text: "空格隔开多个词，要同时出现才算命中。" })));
    foot.textContent = ""; results = []; active = -1;
  };
  const paint = r => {
    results = r.results; terms = r.terms || [];
    if (!results.length) {
      fill(list, el("div", { class: "pal-empty" }, el("p", {}, "没找到「", el("b", { text: r.q }), "」。"),
        el("p", { text: scope === "body" ? "正文只搜读到了原文的条目。" : "换个词，或者把范围切到「正文」试试。" })));
      foot.textContent = "0 条"; active = -1; return;
    }
    const groups = new Map();
    results.forEach((x, i) => { if (!groups.has(x.date)) groups.set(x.date, []); groups.get(x.date).push([x, i]); });
    fill(list, [...groups].map(([date, xs]) => el("div", { class: "pal-group", role: "group", "aria-label": fmtShort(date) },
      el("div", { class: "pal-date", "aria-hidden": "true", text: `${fmtShort(date)} · ${weekday(date)}` }),
      xs.map(([x, i]) => {
        const o = el("div", { class: "pal-item", role: "option", id: `pal-o-${i}`, "aria-selected": "false" },
          el("div", { class: "pal-top" }, el("span", { class: `pal-kind kind k-${KIND_KEY[x.kind_name] || "legacy"}`, text: x.kind_name }),
            el("span", { class: "pal-title" }, highlight(x.title, terms)), el("span", { class: "pal-where", text: x.where })),
          x.snippet ? el("div", { class: "pal-snip" }, highlight(x.snippet, terms)) : null);
        o.addEventListener("pointermove", () => { if (active !== i) setActive(i); });
        o.addEventListener("click", () => pick(x));
        return o;
      }))));
    foot.textContent = r.total > results.length ? `显示前 ${results.length} 条，共 ${r.total} 条` : `${r.total} 条`;
    setActive(0);
  };
  const run = async () => {
    const q = input.value.trim();
    ctrl?.abort();
    if (!q) return hint();
    ctrl = new AbortController();
    try {
      paint(await fetch(`/api/search?${new URLSearchParams({ q, scope })}`, { signal: ctrl.signal }).then(x => x.json()));
    } catch (e) { if (e.name !== "AbortError") foot.textContent = "搜索失败：本机服务可能没开"; }
  };
  const close = (instant = false) => {
    ctrl?.abort();
    presence(box, false, { onHidden: () => box.remove(), instant });
    presence(scrim, false, { scale: 1, onHidden: () => scrim.remove(), instant });
    pal = null;
    back?.focus?.({ preventScroll: true });
  };
  const pick = (x, instant = false) => { close(instant); goTo(x.date, x.id || "cut"); };
  scopes.forEach(b => b.addEventListener("click", () => {
    scope = b.dataset.v; store.set("brief-scope", scope);
    scopes.forEach(s => s.setAttribute("aria-pressed", String(s === b)));
    input.focus(); run();
  }));
  input.addEventListener("input", run);
  box.addEventListener("keydown", e => {
    if (e.key === "Escape") { e.preventDefault(); close(true); }
    else if (e.key === "ArrowDown" && e.target === input) { e.preventDefault(); setActive(active + 1); }
    else if (e.key === "ArrowUp" && e.target === input) { e.preventDefault(); setActive(active - 1); }
    else if (e.key === "Enter" && e.target === input && results[active]) { e.preventDefault(); pick(results[active], true); }
    else if (e.key === "Tab") {  // 焦点只在面板里转
      const f = [input, ...scopes, esc];
      const i = f.indexOf(document.activeElement);
      e.preventDefault(); f[(i + (e.shiftKey ? -1 : 1) + f.length) % f.length].focus();
    }
  });
  esc.addEventListener("click", () => close());
  scrim.addEventListener("click", () => close());
  hint();
  pal = { input, close };
}
document.addEventListener("keydown", e => {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
    e.preventDefault();
    // 窄屏时侧栏里的搜索框在屏幕外，改用工具栏上的搜索按钮当展开的起点
    const a = [...document.querySelectorAll("[data-search-anchor]")].find(n => { const r = n.getBoundingClientRect(); return r.width && r.left >= 0; });
    openSearch(a, { instant: true });
  }
});
