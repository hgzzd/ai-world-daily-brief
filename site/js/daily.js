// 日报页和收藏页：结论框 → 要闻 → AI → 世界 → 导读 → 判断变化 → 落选。
import { el, icon, fill, api, S, store, fmtMD, weekday, loadDay, loadStars, applyFilters, getFilters, filterLabel, clearFilters,
  setRead, syncMarks, route } from "./core.js";
import { spy, flash } from "./widgets.js";
import { parts, firstMetric, blufChanges, judgmentsView, cutView, statLine } from "./cards.js";
import { $, shell, segmented, refreshSidebar, notice } from "./shell.js";

let mode = store.get("brief-mode", "cards");

function card(it, big) {
  const p = parts(it);
  return el("article", { class: "card" + (big ? " big" : "") + (it.guide ? " guide" : ""), "data-key": it.key, id: `c-${it.id}` },
    el("div", { class: "c-top" }, el("div", { class: "tag" }, p.kind, p.bucket, p.via, p.flags), el("div", { class: "c-act" }, p.read, p.star)),
    p.title, p.orig, p.author, p.concl, p.metrics, p.points, p.best, p.quote, p.pir,
    el("div", { class: "foot" }, p.origin, p.go),
    el("div", { class: "c-bottom" }, p.more, p.fb));
}
// 标题模式：一行一条，点开就地展开整张卡片
function row(it) {
  const x = el("div", { class: "x" }, el("div", { class: "x-in" }));
  const head = el("button", { type: "button", class: "row-h", "aria-expanded": "false" },
    el("span", { class: `rdot k-${it.kind}`, "aria-hidden": "true" }),
    el("span", { class: "row-t" }, el("span", { class: "row-title", text: it.title }),
      el("span", { class: "row-sub" }, el("span", { class: `kind k-${it.kind}`, text: it.kind_name }), " · ", it.original ? it.original.source : it.bucket_name || "")),
    firstMetric(it) ? el("span", { class: "row-m", text: firstMetric(it) }) : null, icon("chevron", "ic sm chev"));
  head.addEventListener("click", () => toggleRow(head, x, it));
  return el("div", { class: "row", "data-key": it.key, id: `c-${it.id}` }, head, x);
}
function toggleRow(head, x, it, force) {
  const open = force ?? head.getAttribute("aria-expanded") !== "true";
  head.setAttribute("aria-expanded", String(open));
  const inner = x.firstChild;
  if (open && !inner.firstChild) { const c = card(it); c.querySelector(".title").remove(); inner.append(c); syncMarks(); }
  x.classList.toggle("open", open);
}
function section(id, title, items, big) {
  if (!items.length) return null;
  return el("section", { class: "sec", id: `s-${id}`, "aria-labelledby": `h-${id}` },
    el("h2", { class: "sec-h", id: `h-${id}` }, title, el("span", { class: "sec-n", text: items.length })),
    mode === "list" ? el("div", { class: "group rows" }, items.map(row))
      : el("div", { class: "cards" + (id === "headlines" ? " heads" : "") }, items.map((it, i) => card(it, big && i === 0))));
}
function blufView(b) {
  if (!b.bluf) return null;
  const ch = blufChanges(b);
  return el("section", { class: "bluf", "aria-label": "今天的结论" },
    el("p", { class: "bluf-h", text: "今天的结论" }),
    el("ol", {}, b.bluf.map((x, i) => el("li", {}, el("span", { class: "n", "aria-hidden": "true", text: i + 1 }), el("span", { text: x })))),
    ch.length ? el("div", { class: "bluf-j" }, el("span", { class: "bluf-jl", text: "判断变化" }), ch) : null);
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
function paint(day, f) {
  const items = applyFilters(day.items, f), keep = new Set(items.map(i => i.key));
  const pick = k => day.sec[k].filter(i => keep.has(i.key));
  const b = day.brief;
  const j = judgmentsView(b.assessment_updates), cut = cutView(b.cut);
  fill($.content,
    Object.keys(f).length ? el("div", { class: "fsum" }, el("span", { text: `筛选后 ${items.length} / ${day.items.length} 条` }),
      Object.keys(f).map(k => el("span", { class: "fchip", text: filterLabel(day.items, f, k) })),
      el("button", { type: "button", class: "tb-btn", onclick: clearFilters }, "清除")) : null,
    section("headlines", "要闻", pick("headlines"), true), section("ai", "AI", pick("ai")), section("world", "世界", pick("world")),
    section("deep_reads", b.bluf ? "导读" : "深读", pick("deep_reads")),
    !items.length ? el("p", { class: "empty", text: "没有符合筛选条件的条目。" }) : null,
    j ? el("section", { class: "sec", id: "s-judg" }, el("h2", { class: "sec-h" }, "今天改变的判断", el("span", { class: "sec-n", text: b.assessment_updates.length })), el("div", { class: "group pad" }, j)) : null,
    cut ? el("section", { class: "sec", id: "s-cut" }, el("div", { class: "group pad" }, cut)) : null,
    el("footer", { class: "colo" },
      el("p", { text: `生成于 ${new Date(b.generated_at).toLocaleString("zh-CN", { hour12: false })}${b.model ? "，由 " + b.model + " 写作" : ""}。` }),
      el("p", { text: "一手＝官方发布、论文、通讯社原始报道；精选＝媒体和汇总简报；社媒＝X、Hacker News 等社区；独立分析＝个人作者和研究机构；前瞻＝预测市场。" }),
      el("p", { text: "未证实＝只有社媒来源，或属于传闻、单方说法。破圈＝不在你偏好里、但全世界都在关注的大事，不受反馈影响。" })));
  refreshSidebar("day", day, f);
  spy(Object.keys($.secLinks).map(id => ({ id, node: document.getElementById(`s-${id}`) })), id => {
    Object.entries($.secLinks).forEach(([k, a]) => a.classList.toggle("on", k === id));
  });
}
export async function renderDay(r) {
  if (!S.dates.length) { shell({ active: "day", title: "每日简报" }); fill($.content, notice("还没有简报。第一期生成后会出现在这里。")); return; }
  const [day, st] = await Promise.all([loadDay(r.date), api("/api/status").catch(() => null)]);
  const f = getFilters(r.params);
  const older = S.dates[day.i + 1], newer = S.dates[day.i - 1];
  const tools = [
    segmented([["cards", "卡片", "cards"], ["list", "标题", "list"]], mode, v => { mode = v; store.set("brief-mode", v); paint(S.day, getFilters(route().params)); syncMarks(); }),
    el("span", { class: "tb-prog", title: "已看 / 全部" }, el("span", { class: "ring", "data-progress-bar": "", "aria-hidden": "true" }), el("span", { class: "sr", text: "已看" }), el("span", { "data-progress": "" })),
    el("button", { type: "button", class: "tb-btn hide-narrow", onclick: () => setRead(day.date, day.items.map(i => i.id)) }, "全部已读"),
  ];
  const nav = el("nav", { class: "daynav", "aria-label": "换一天" },
    older ? el("a", { href: `#/d/${older}`, class: "tb-btn", "aria-label": `前一天 ${fmtMD(older)}` }, icon("prev", "ic sm"), el("span", { text: fmtMD(older) })) : null,
    newer ? el("a", { href: `#/d/${newer}`, class: "tb-btn", "aria-label": `后一天 ${fmtMD(newer)}` }, el("span", { text: fmtMD(newer) }), icon("next", "ic sm")) : null);
  const c = shell({ active: "day", title: fmtMD(day.date), eyebrow: `${weekday(day.date)} · 第 ${S.dates.length - day.i} 期`, day, f, tools, extra: nav });
  c.before(el("div", { class: "lead" }, day.i === 0 ? statusBanner(st) : null, el("p", { class: "stat", text: statLine(day.brief) }), blufView(day.brief)));
  paint(day, f);
}
export async function renderStars() {
  const items = await loadStars();
  const c = shell({ active: "stars", title: "收藏", eyebrow: `${items.length} 条 · 所有日期，新收藏的在前` });
  fill(c, items.length ? el("div", { class: "cards" }, items.map(it => {
    const n = card(it); n.querySelector(".tag").prepend(el("a", { class: "c-date", href: `#/d/${it.date}`, text: fmtMD(it.date) })); return n;
  })) : notice("还没有收藏。点卡片右上角的书签图标，就会出现在这里。收藏只是书签，不影响以后挑什么。"));
}
export function refresh(r) { if (S.day) paint(S.day, getFilters(r.params)); }
export function focus(id) {
  if (id === "cut") { const d = document.querySelector("[data-cut]"); if (d) { d.open = true; flash(d); } return; }
  const n = document.getElementById(`c-${id}`);
  if (!n) return;
  if (n.classList.contains("row")) toggleRow(n.querySelector(".row-h"), n.querySelector(".x"), S.day.items.find(i => i.id === id), true);
  flash(n);
}
