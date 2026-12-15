// 页面骨架：左侧栏（窄屏变抽屉）+ 半透明工具栏 + 大标题（滚动后收进工具栏）。所有页面共用。
import { el, icon, fill, S, fmtMD, weekday, applyFilters, FACETS, clearFilters, setRead, spring, reduced } from "./core.js";
import { drawer, facetButton, openSearch } from "./widgets.js";

const app = document.getElementById("app");
export const $ = { side: null, content: null, secLinks: {} };
let dr = null;

function sideRow(label, { count, href, onclick, ic, cls = "", current = false }) {
  const a = el(href ? "a" : "button", { class: "srow " + cls, href, type: href ? null : "button", "aria-current": current ? "page" : null },
    ic ? icon(ic) : el("span", { class: "dot", "aria-hidden": "true" }), el("span", { class: "srow-l", text: label }),
    count != null ? el("span", { class: "srow-c" }, count) : null);
  if (onclick) a.addEventListener("click", onclick);
  return a;
}
export function goSection(id) {
  closeDrawer();
  document.getElementById(`s-${id}`)?.scrollIntoView({ behavior: reduced.matches ? "auto" : "smooth", block: "start" });
}
function sidebar(active, day, f) {
  const search = el("button", { type: "button", class: "s-search", "data-search-anchor": "" }, icon("search", "ic sm"), el("span", { text: "搜索" }), el("kbd", { text: "⌘K" }));
  search.addEventListener("click", () => { closeDrawer(); openSearch(search); });
  $.secLinks = {};
  const groups = [el("div", { class: "s-top" }, search)];
  if (day) {
    const b = day.brief;
    const rows = [["headlines", "要闻"], ["ai", "AI"], ["world", "世界"], ["deep_reads", b.bluf ? "导读" : "深读"], ["judg", "判断变化"], ["cut", "落选"]].map(([id, t]) => {
      const n = id === "judg" ? (b.assessment_updates || []).length : id === "cut" ? (b.cut || []).length : applyFilters(day.sec[id], f).length;
      if (!n) return null;
      const r = sideRow(t, { count: n, onclick: () => goSection(id) });
      $.secLinks[id] = r;
      return r;
    });
    const allRead = sideRow("全部标为已读", { ic: "checks", cls: "only-narrow", onclick: () => { setRead(day.date, day.items.map(i => i.id)); closeDrawer(); } });
    groups.push(el("div", { class: "s-group" }, el("p", { class: "s-h", text: `${fmtMD(day.date)} · ${weekday(day.date)}` }), rows, allRead));
    groups.push(el("div", { class: "s-group" },
      el("p", { class: "s-h" }, el("span", { text: "筛选" }), Object.keys(f).length ? el("button", { type: "button", class: "s-clear", onclick: clearFilters }, "清除") : null),
      FACETS.map(x => facetButton(day.items, f, x, "facet s-facet"))));
  }
  const curDate = active === "day" && day ? day.date : null;
  groups.push(el("div", { class: "s-group" }, el("p", { class: "s-h", text: "日报" }),
    sideRow("收藏", { href: "#/stars", ic: "bookmark", current: active === "stars", count: el("span", { "data-stars-count": "" }) }),
    (S.dates || []).slice(0, 10).map(d => sideRow(`${fmtMD(d)} ${weekday(d).replace("星期", "周")}`, { href: `#/d/${d}`, ic: "news", current: d === curDate }))));
  groups.push(el("div", { class: "s-group" }, el("p", { class: "s-h", text: "更多" }),
    sideRow("周报", { href: "#/weekly", ic: "calendar", current: active === "weekly" }),
    sideRow("判断", { href: "#/judgments", ic: "scale", current: active === "judgments" }),
    sideRow("信源", { href: "#/sources", ic: "antenna", current: active === "sources" })));
  return groups;
}
export function refreshSidebar(active, day, f) { fill($.side, sidebar(active, day, f)); }
export function closeDrawer() { if (dr?.isOpen) dr.close(); }

// 分段控件：白色滑块用弹簧滑过去，中途再点从当前位置接着走
export function segmented(options, value, onChange) {
  const thumb = el("span", { class: "seg-thumb", "aria-hidden": "true" });
  const btns = options.map(([v, t, ic]) => el("button", { type: "button", "aria-pressed": String(value === v), "aria-label": t }, icon(ic, "ic sm"), el("span", { class: "seg-t", text: t })));
  const box = el("div", { class: "seg", role: "group", "aria-label": "显示方式" }, thumb, btns);
  let anim = null, x = Math.max(0, options.findIndex(o => o[0] === value));
  const place = v => { x = v; thumb.style.transform = `translateX(${v * 100}%)`; };
  place(x);
  btns.forEach((b, i) => b.addEventListener("click", () => {
    btns.forEach(o => o.setAttribute("aria-pressed", String(o === b)));
    anim?.stop();
    anim = spring({ from: x, to: i, velocity: anim ? anim.velocity : 0, response: reduced.matches ? 0.12 : 0.32, onUpdate: place });
    onChange(options[i][0]);
  }));
  return box;
}

// 搭起整页；返回放内容的容器
export function shell({ active, title, eyebrow = "", day = null, f = {}, tools = [], extra = null }) {
  $.side = el("aside", { class: "side", "aria-label": "侧栏" });
  refreshSidebar(active, day, f);
  const scrim = el("div", { class: "drawer-scrim", hidden: true });
  const menuBtn = el("button", { type: "button", class: "tb-ic only-narrow", "aria-label": "打开侧栏", "data-drawer-btn": "" }, icon("sidebar"));
  menuBtn.addEventListener("click", () => dr.open());
  const searchBtn = el("button", { type: "button", class: "tb-ic only-narrow", "aria-label": "搜索", "data-search-anchor": "" }, icon("search"));
  searchBtn.addEventListener("click", () => openSearch(searchBtn));
  const tb = el("header", { class: "tb" }, menuBtn, el("span", { class: "tb-title", "aria-hidden": "true", text: title }),
    el("div", { class: "tb-r" }, tools, searchBtn));
  const large = el("div", { class: "large" }, el("p", { class: "eyebrow", text: eyebrow }), el("h1", { text: title }), extra);
  $.content = el("div", { class: "content" });
  app.replaceChildren(el("div", { class: "shell" }, scrim, $.side,
    el("main", { class: "main", id: "main", tabindex: "-1" }, tb, el("div", { class: "inner" }, large, $.content))));
  dr = drawer($.side, scrim);
  new IntersectionObserver(([e]) => tb.classList.toggle("collapsed", !e.isIntersecting), { rootMargin: "-56px 0px 0px 0px" }).observe(large.querySelector("h1"));
  document.title = active === "day" ? "每日简报" : `${title} · 每日简报`;
  window.scrollTo(0, 0);
  return $.content;
}
export function notice(text) { return el("div", { class: "group pad notice" }, el("p", { text })); }
