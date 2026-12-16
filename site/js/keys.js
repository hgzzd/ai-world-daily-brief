// 键盘分拣：j / k 上下切换，o 读原文，s 收藏，e 已读，x 或回车展开，/ 搜索，? 快捷键表。
import { el, isRead, setRead, toggleStar, route, reduced } from "./core.js";
import { expandCard } from "./daily.js";
import { openSearch } from "./widgets.js";

let cur = null;
const KEYS = [["j / k", "下一条 / 上一条"], ["o", "打开原文（同时标为已读）"], ["s", "收藏 / 取消收藏"], ["e", "标为已读 / 未读"],
  ["x 或回车", "展开 / 收起"], ["Esc", "收起，取消选中"], ["/ 或 ⌘K", "搜索"], ["?", "这张表"]];
// 当前页上能选的条目：所有卡片
const nodes = () => [...document.querySelectorAll("#main .card[data-key]")].filter(n => n.offsetParent);
const keyOf = n => { const [date, id] = n.dataset.key.split("/"); return { date, id, key: n.dataset.key }; };

export function setCur(n, { scroll = true } = {}) {
  if (cur === n) return;
  cur?.classList.remove("cur");
  cur = n || null;
  if (!cur) return;
  cur.classList.add("cur");
  cur.focus({ preventScroll: true });
  if (!scroll) return;
  const r = cur.getBoundingClientRect(), tb = document.querySelector(".tb")?.offsetHeight || 0;
  if (r.top < tb + 12 || r.bottom > innerHeight - 12)
    scrollBy({ top: r.top - tb - Math.max(16, (innerHeight - tb - r.height) / 3), behavior: reduced.matches ? "auto" : "smooth" });
}
function open(n) {
  const u = n.dataset.url;
  if (!u) return;
  window.open(u, "_blank", "noopener,noreferrer");
  const k = keyOf(n);
  if (!isRead(k)) setRead(k.date, [k.id]);
}
let help = null;
function showHelp() {
  if (help) return;
  const back = document.activeElement;
  help = el("div", { class: "keys", role: "dialog", "aria-modal": "true", "aria-label": "快捷键" },
    el("div", { class: "keys-card", tabindex: "-1" }, el("p", { class: "keys-h", text: "快捷键" }),
      el("dl", {}, KEYS.map(([k, t]) => [el("dt", {}, el("kbd", { text: k })), el("dd", { text: t })])),
      el("p", { class: "keys-f", text: "按任意键或点空白处关闭" })));
  const close = () => { help?.remove(); help = null; back?.focus?.({ preventScroll: true }); };
  help.addEventListener("click", close);
  help.addEventListener("keydown", e => { e.preventDefault(); e.stopPropagation(); close(); });
  document.body.append(help);
  help.firstChild.focus();
}
export { showHelp };

// 鼠标点了哪张卡，哪张就是当前条
window.addEventListener("card-pick", e => setCur(e.detail, { scroll: false }));
// 换页面时清掉
window.addEventListener("hashchange", () => { cur = null; });

document.addEventListener("keydown", e => {
  if (e.metaKey || e.ctrlKey || e.altKey || e.isComposing) return;
  if (e.target.closest?.("input, textarea, select, .palette, .menu, .fb-panel, [contenteditable]")) return;
  const k = e.key;
  if (k === "?") { e.preventDefault(); return showHelp(); }
  if (k === "/") { e.preventDefault(); return openSearch(document.querySelector("[data-search-anchor]")); }
  const view = route().view;
  if (view !== "day" && view !== "stars") return;
  if (cur && !cur.isConnected) cur = null;
  const list = nodes(), i = list.indexOf(cur);
  if (k === "j" || k === "k") {
    e.preventDefault();
    setCur(list[k === "j" ? Math.min(list.length - 1, i + 1) : Math.max(0, i < 0 ? 0 : i - 1)]);
  } else if (!cur) {
    return;
  } else if (k === "o") { e.preventDefault(); open(cur); }
  else if (k === "s") { e.preventDefault(); const it = keyOf(cur); toggleStar(it); }
  else if (k === "e") { e.preventDefault(); const it = keyOf(cur); setRead(it.date, [it.id], !isRead(it)); }
  else if (k === "x" || (k === "Enter" && e.target === cur)) { e.preventDefault(); expandCard(cur); }
  else if (k === "Escape") {
    expandCard(cur, false);
    cur.classList.remove("cur"); cur = null;
  }
});
