// 周报、判断、信源三页，套用同一个骨架。
import { el, icon, fill, api, post, S, fmtShort, ago } from "./core.js";
import { judgmentsView } from "./cards.js";
import { shell, notice } from "./shell.js";

const sec = (title, note, ...body) => el("section", { class: "sec" },
  el("h2", { class: "sec-h" }, title, note != null ? el("span", { class: "sec-n", text: note }) : null), body);
const list = items => el("ul", { class: "plain" }, items.map(x => el("li", {}, x)));

// ---------- 周报 ----------
export async function renderWeekly(r) {
  if (!S.weekly.length) { fill(shell({ active: "weekly", title: "周报" }), notice("还没有周报。每周一下午生成第一份。")); return; }
  const id = r.id && S.weekly.includes(r.id) ? r.id : S.weekly[0];
  const w = await api(`/api/weekly/${id}`);
  const pick = el("select", { class: "tb-select", "aria-label": "选择周" }, S.weekly.map(x => el("option", { value: x, selected: x === id }, x)));
  pick.addEventListener("change", () => { location.hash = `#/w/${pick.value}`; });
  const [a, z] = w.range || [];
  const c = shell({ active: "weekly", title: `${id} 周报`, eyebrow: a ? `${fmtShort(a)} — ${fmtShort(z)}` : "", tools: [pick] });
  const st = w.feedback_stats || {};
  const v = w.validation, h = w.source_health;
  const ju = judgmentsView(w.assessment_updates);
  fill(c,
    w.summary ? el("p", { class: "lede", text: w.summary }) : null,
    sec("本周趋势", w.trends.length, el("div", { class: "cards" }, w.trends.map(t => el("article", { class: "card trend" },
      el("h3", { class: "title", text: t.title }), (t.body || "").split(/\n+/).filter(Boolean).map(p => el("p", { class: "body-p", text: p })),
      t.refs?.length ? el("ul", { class: "refs" }, t.refs.map(x => el("li", {}, el("a", { href: `#/d/${x.date}` }, `${fmtShort(x.date)}：${x.title || x.item_id}`)))) : null)))),
    ju ? sec("这周复核后改了的判断", w.assessment_updates.length, el("div", { class: "group pad" }, ju)) : null,
    sec("漏报复盘", (w.misses || []).length, el("div", { class: "group pad" }, (w.misses || []).length
      ? list(w.misses.map(m => [`${m.date ? fmtShort(m.date) + "：" : ""}${m.event} `, el("span", { class: "chip", text: m.verdict }), m.fix ? `　下次：${m.fix}` : ""]))
      : el("p", { text: "这周没发现重要的漏报。" }))),
    v ? sec("验证数据", "不靠我们自己判断的检查", el("div", { class: "group pad" }, list(validation(v)))) : null,
    w.read_rate?.length ? sec("你点开了哪些", "只展示，不会自动改比例", el("div", { class: "group pad" }, list(readRate(w.read_rate)))) : null,
    h ? sec("信源健康", `这周有记录的 ${h.sources} 个信源`, el("div", { class: "group pad" }, list(health(h)))) : null,
    sec("根据你的反馈调了什么", `本周 ${st.up ?? 0} 次多来点、${st.down ?? 0} 次少来点`, el("div", { class: "group pad" },
      w.changes?.length ? list(w.changes.map(x => `${x.bucket_name}：占${x.section === "ai" ? " AI " : "世界"}的 ${x.old}% → ${x.new}%${x.reason ? `（${x.reason}）` : ""}`))
        : el("p", { text: "这周没有调整比例。" }),
      el("p", { class: "note", text: "下周一起生效。不满意的话，跟 Claude 说一句就能撤回。" }))));
}
function validation(v) {
  const wk = v.wiki || {}, p = v.prescreen || {};
  return [
    `对照维基百科时事门户：这周记了 ${wk.events ?? "?"} 件大事（不含体育），按标题粗配，简报里有 ${wk.in_brief ?? "?"} 件，候选里有但没选 ${wk.in_candidates ?? "?"} 件，${wk.title_only != null ? `抓到了但没列全文 ${wk.title_only} 件，` : ""}哪里都没有 ${wk.not_in_candidates ?? "?"} 件。${wk.error ? "（维基百科没抓全）" : ""}`,
    `AI 官方发布没进简报的：${v.official_missed ?? 0} 条。`,
    v.aihot?.seen ? `对照 AIHOT 的精选：它选的 ${v.aihot.seen} 条里，简报有 ${v.aihot.in_brief} 条（按链接和标题粗配）。` : null,
    p.picked ? `预筛命中率：选用的 ${p.picked} 条候选里，${p.in_focus} 条在粗分前 150 条里（${Math.round(p.in_focus / p.picked * 100)}%）。` : "预筛命中率：还没有数据。",
  ].filter(Boolean);
}
function readRate(rows) {  // 各块点开了多少，从高到低
  const pct = x => Math.round(x.read / x.total * 100);
  return [...rows].sort((a, b) => pct(b) - pct(a)).map(x => `${x.name}（${x.section === "ai" ? "AI" : "世界"}）：${x.total} 条里点开 ${x.read} 条，${pct(x)}%`);
}
function health(h) {
  const broken = h.broken || [], silent = h.silent || [];
  return [
    ...(broken.length ? broken.map(x => `经常抓不到：${x.name}（${x.runs} 次里失败 ${x.fails} 次）`) : ["没有经常抓不到的信源。"]),
    `整周没有新内容的：${silent.length} 个${silent.length ? "（" + silent.slice(0, 20).map(x => x.name).join("、") + "）" : ""}。更新慢的博客出现在这里是正常的。`,
  ];
}

// ---------- 判断 ----------
function drawerRow(name, note, open, body) {
  return el("details", { class: "drawer", open },
    el("summary", {}, el("span", { class: "dr-name", text: name }), note ? el("span", { class: "dr-note", text: note }) : null, icon("chevron", "ic sm chev")),
    el("div", { class: "dr-body" }, body));
}
function judgmentRow(q, j) {
  return el("div", { class: "jrow" },
    el("p", { class: "jrow-q" }, el("b", { text: q.id }), " ", q.q),
    j ? [el("p", { class: "jrow-j" }, el("span", { class: "wep", text: j.wep }), " ", j.judgment),
      el("p", { class: "meta-s" }, `${j.updated} 更新 · 依据：`,
        (j.because || []).map((x, i) => [i ? "；" : "", el("a", { href: `#/d/${x.date}` }, `${fmtShort(x.date)} ${x.title}`)])),
      (j.history || []).length ? el("details", { class: "hist" }, el("summary", { text: `以前的判断 ${j.history.length} 条` }),
        el("ul", {}, j.history.slice().reverse().map(x => el("li", { text: `${x.updated}（${x.wep}）：${x.judgment}` })))) : null]
      : el("p", { class: "meta-s", text: "还没有判断：等简报里出现能回答它的事。" }));
}
export async function renderJudgments() {
  const d = await api("/api/assessments");
  const A = d.assessments || {};
  const all = Object.values(d.pirs).flat();
  const have = all.filter(q => A[q.id]).length;
  const c = shell({ active: "judgments", title: "判断", eyebrow: `${all.length} 个关注问题 · ${have} 个已经有判断` });
  const part = (key, title) => sec(title, null, el("div", { class: "group" },
    Object.entries(d.buckets).filter(([, v]) => v.section === key).map(([bk, bv]) => {
      const qs = d.pirs[bk] || [];
      const n = qs.filter(q => A[q.id]).length;
      return drawerRow(bv.name, `${qs.length} 个问题 · ${n} 个有判断`, n > 0, qs.map(q => judgmentRow(q, A[q.id])));
    })));
  fill(c,
    el("div", { class: "group pad notice" },
      el("p", { text: "每天的简报和每周的周报会更新这些判断。" }),
      el("p", { class: "meta-s", text: "把握大小只用 5 个词：" + Object.entries(d.wep).map(([k, v]) => `${k}（${v}）`).join("、") + "。" })),
    part("ai", "AI"), part("world", "世界"));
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
  const input = el("input", { type: "checkbox", role: "switch", "aria-label": `启用 ${s.name}` });
  input.checked = s.enabled !== false;
  const row = el("div", { class: "srcrow" + (input.checked ? "" : " off") },
    el("div", { class: "srcrow-t" }, el("span", { class: "nm", text: s.name }), el("span", { class: "srcrow-m", text: ` · ${s.type} · ${s.lang === "zh" ? "中文" : "英文"}` }),
      el("span", { class: "st" + (bad ? " bad" : ""), text: txt })),
    el("label", { class: "switch" }, input, el("span", { "aria-hidden": "true" })));
  input.addEventListener("change", () => {
    post(`/api/sources/${s.id}`, { enabled: input.checked })
      .then(() => { s.enabled = input.checked; row.classList.toggle("off", !input.checked); })
      .catch(() => { input.checked = !input.checked; });
  });
  return row;
}
export async function renderSources() {
  const d = await api("/api/sources");
  const w = d.weights || {}, srcs = d.sources;
  const zh = srcs.filter(s => s.lang === "zh").length, on = srcs.filter(s => s.enabled !== false).length;
  const c = shell({ active: "sources", title: "信源", eyebrow: `${srcs.length} 个信源 · 启用 ${on} 个 · 中文 ${zh} 个（${Math.round(zh / srcs.length * 100)}%）` });
  const part = (key, title) => sec(title, `占全部的 ${w.sections?.[key] ?? "?"}%`, el("div", { class: "group" },
    Object.entries(d.buckets).filter(([, v]) => v.section === key).map(([bk, bv]) => {
      const ls = srcs.filter(s => s.bucket === bk);
      return drawerRow(bv.name, `占${key === "ai" ? " AI " : "世界"}的 ${w.buckets?.[bk] ?? "?"}% · ${ls.length} 个信源`, false,
        ls.length ? ls.map(sourceRow) : el("p", { class: "meta-s pad-s", text: "这一块没有专门的信源，靠汇总和社区热帖补。" }));
    })));
  const auto = srcs.filter(s => s.bucket === "auto"), x = d.x_status;
  fill(c,
    notice("点开每一块可以停用信源，停用后下次抓取就不再抓它。要加新的信源，跟 Claude 说一声。"),
    part("ai", "AI"), part("world", "世界"),
    sec("不固定领域", `${auto.length} 个信源`, el("div", { class: "group" }, drawerRow("汇总简报和社区热帖", "由模型判断归哪块", true, [
      auto.map(sourceRow),
      x ? el("div", { class: "srcrow" }, el("div", { class: "srcrow-t" }, el("span", { class: "nm", text: "X 推文（经 FxTwitter）" }), el("span", { class: "srcrow-m", text: " · 社媒 · 自动" }),
        el("span", { class: "st", text: `${x.note || ""}；补全 ${x.total} 条，留下 ${x.in_window} 条热门的${x.error ? "；" + x.error : ""}` }))) : null]))));
}
