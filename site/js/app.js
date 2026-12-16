// 入口：按网址分页面，处理筛选变化和"跳到某条"。
import { el, S, boot, route, hrefDay, syncMarks } from "./core.js";
import { stopSpy } from "./widgets.js";
import { renderDay, renderStars, refresh, focus, wireCards } from "./daily.js";
import "./keys.js";
import { renderWeekly, renderJudgments, renderSources } from "./pages.js";

const VIEWS = { day: renderDay, stars: renderStars, weekly: renderWeekly, judgments: renderJudgments, sources: renderSources };

async function go() {
  try {
    if (!S.dates) await boot();
    const r = route();
    stopSpy();
    await VIEWS[r.view](r);
    after();
  } catch (e) {
    console.error(e);
    document.getElementById("app").replaceChildren(el("div", { class: "fail" },
      el("p", { text: `加载失败：${e.message}。` }), el("p", { text: "如果是直接打开的文件，请改用 http://127.0.0.1:8765 打开。" })));
  }
}
// 搜索结果跳过来时网址带 ?focus=条目，滚到那条后把它从网址里去掉
function after() {
  syncMarks();
  const r = route(), id = r.params.get("focus");
  if (!id || r.view !== "day") return;
  r.params.delete("focus");
  history.replaceState(null, "", hrefDay(S.day.date, r.params));
  requestAnimationFrame(() => focus(id));
}
wireCards(document.getElementById("app"));
window.addEventListener("hashchange", go);
window.addEventListener("filters", () => { const r = route(); if (r.view === "day") { refresh(r); after(); } });
go();
