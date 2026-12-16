// 卡片：第一层只有类型、标题、一句结论、一个关键数字、读原文；其余进抽屉。另有反馈、结论框、判断变化、落选清单。
import { el, icon, safeUrl, ago, presence, post, S, isRead, isStar, setRead, toggleStar } from "./core.js";

function sourceSummary(sources) {
  return `${[...new Set(sources.map(s => s.type))].join(" + ")} · ${sources.length} 个来源`;
}
const srcName = s => String(s.name || "").split("（")[0];
// 读原文旁边的"信息气味"：原文是谁的、什么类型、多长、要不要付费
export function scent(it) {
  const o = it.original;
  if (o) return [o.source, o.label, o.lang === "zh" ? "中文" : "英文", `约 ${o.minutes} 分钟`, o.paywall ? "可能要付费" : null, o.partial ? "只抓到开头" : null].filter(Boolean);
  if (!it.sources.length) return [];
  return [it.sources.length > 1 ? `${srcName(it.sources[0])} 等 ${it.sources.length} 个来源` : srcName(it.sources[0]), sourceSummary(it.sources).split(" · ")[0]];
}
export function originLine(o) {
  if (!o) return "没读到原文，以上来自候选摘要";
  return [o.label, o.lang === "zh" ? "中文" : "英文", `约 ${o.minutes} 分钟`, o.paywall ? "可能要付费" : null, o.partial ? "只抓到开头" : null].filter(Boolean).join(" · ");
}
export const lede = it => it.guide ? (it.conclusion || it.summary || "") : (it.points[0] || "");
const restPoints = it => it.guide ? (it.conclusion ? it.points : []) : it.points.slice(1);
export const goUrl = it => safeUrl(it.original ? it.original.url : (it.sources[0] || {}).url);
// 点了原文或来源链接就算已读（中键点开也算）
function readOnClick(a, it) {
  const mark = () => { if (!isRead(it)) setRead(it.date, [it.id]); };
  a.addEventListener("click", mark);
  a.addEventListener("auxclick", e => { if (e.button === 1) mark(); });
  return a;
}
export function goLink(it, cls = "go") {
  const u = goUrl(it);
  if (!u) return null;
  return readOnClick(el("a", { class: cls, href: u, target: "_blank", rel: "noopener noreferrer" },
    el("span", { text: it.original ? "读原文" : "看来源" }), icon("out", "ic sm")), it);
}
function sourcesRow(it) {
  if (!it.sources.length) return null;
  return el("div", { class: "cd-row" }, el("span", { class: "cd-k", text: `${it.sources.length} 个来源` }),
    el("ul", { class: "cd-list" }, it.sources.map(s => {
      const u = safeUrl(s.url);
      return el("li", {},
        u ? readOnClick(el("a", { href: u, target: "_blank", rel: "noopener noreferrer" }, srcName(s)), it) : srcName(s),
        el("span", { class: "srcs-m", text: ` · ${s.type} · ${s.lang === "zh" ? "中文" : "英文"}${s.published ? " · " + ago(s.published) : ""}` }),
        s.original_title ? el("span", { class: "srcs-m", text: ` · 原标题：${s.original_title}` }) : null);
    })));
}
function whyPicked(r) {
  if (!r || !r.dims) return null;
  const fb = r.feedback ? `，你的反馈 ${r.feedback > 0 ? "+" : ""}${(r.total - r.raw).toFixed(2)}` : "";
  return el("div", { class: "cd-row" }, el("span", { class: "cd-k", text: "为什么入选" }),
    el("div", {},
      el("p", { text: `${r.role}，总分 ${r.total.toFixed(2)} / 5。按"${r.group_name}"的权重，6 项分（每项 1–5）加权平均${fb}；可信度 ${r.credibility} / 5 只当门槛。` }),
      el("div", { class: "dims" }, r.dims.map(d => el("span", { class: "dim" },
        el("span", { class: "dim-n", text: d.name }), el("b", { text: d.score }), el("span", { class: "dim-w", text: `权重 ${d.weight}%` }))))));
}
export function starButton(it) {
  const b = el("button", { type: "button", class: "tool star", "data-star-btn": it.key, "aria-pressed": String(isStar(it)), "aria-label": isStar(it) ? "取消收藏" : "收藏", title: "收藏（s）" }, icon("bookmark"));
  b.addEventListener("click", e => { e.stopPropagation(); toggleStar(it); });
  return b;
}
export function readBadge(it) {
  const b = el("button", { type: "button", class: "tool readmark", "data-read-btn": it.key, "aria-pressed": String(isRead(it)), "aria-label": isRead(it) ? "标为未读" : "标为已读", title: "已读（e）" }, icon("check"));
  b.addEventListener("click", e => { e.stopPropagation(); setRead(it.date, [it.id], !isRead(it)); });
  return b;
}
export function feedbackView(it) {
  const date = it.date;
  const cur = S.votes[it.id] || {};
  const up = el("button", { type: "button", class: "fb-b", "aria-pressed": String(cur.vote === "up") }, "多来点");
  const down = el("button", { type: "button", class: "fb-b", "aria-pressed": String(cur.vote === "down") }, "少来点");
  const saved = el("span", { class: "fb-saved", "aria-live": "polite", text: cur.vote ? reasonText(cur) : "" });
  const panel = el("div", { class: "fb-panel", hidden: true, role: "group", "aria-label": "反馈原因" });
  const send = (vote, reasons = [], note = "") => post("/api/feedback", { date, item_id: it.id, vote, reasons, note })
    .then(() => { S.votes[it.id] = { vote, reasons, note }; });
  const paint = v => { up.setAttribute("aria-pressed", String(v === "up")); down.setAttribute("aria-pressed", String(v === "down")); };
  const openPanel = vote => {
    const prev = S.votes[it.id] || {};
    const chosen = new Set(prev.vote === vote ? prev.reasons || [] : []);
    const chips = (S.reasons[vote] || []).map(r => {
      const b = el("button", { type: "button", class: "fb-r", "aria-pressed": String(chosen.has(r)) }, r);
      b.addEventListener("click", () => { chosen.has(r) ? chosen.delete(r) : chosen.add(r); b.setAttribute("aria-pressed", String(chosen.has(r))); });
      return b;
    });
    const own = el("input", { type: "text", maxlength: 40, placeholder: "自己写一个原因（下次可以直接点）", "aria-label": "自己写的原因" });
    const ok = el("button", { type: "button", class: "fb-save" }, "保存");
    const close = el("button", { type: "button", class: "fb-close", "aria-label": "关闭" }, "×");
    const hide = () => { presence(panel, false); (vote === "up" ? up : down).focus(); };
    const save = () => {
      const mine = own.value.trim();
      const reasons = [...chosen, ...(mine && !chosen.has(mine) ? [mine] : [])];
      send(vote, reasons, prev.vote === vote ? prev.note || "" : "").then(() => {
        if (mine && !S.reasons[vote].includes(mine)) S.reasons[vote].push(mine);
        saved.textContent = reasonText(S.votes[it.id]); presence(panel, false);
      }).catch(() => { saved.textContent = "没记上：本机服务可能没开"; });
    };
    ok.addEventListener("click", save);
    close.addEventListener("click", hide);
    own.addEventListener("keydown", e => { if (e.key === "Enter") save(); });
    panel.onkeydown = e => { if (e.key === "Escape") hide(); };
    panel.replaceChildren(el("div", { class: "fb-q" }, el("span", { text: vote === "up" ? "为什么想多看？可多选，也可以不选" : "为什么想少看？可多选，也可以不选" }), close),
      el("div", { class: "fb-chips" }, chips), el("div", { class: "fb-own" }, own, ok));
    panel.hidden = false;
    const pr = panel.getBoundingClientRect(), br = (vote === "up" ? up : down).getBoundingClientRect();
    presence(panel, true, { origin: `${br.left + br.width / 2 - pr.left}px 0`, scale: 0.97, y: -4 });
    (chips[0] || own).focus({ preventScroll: true });
  };
  const click = vote => {
    const nv = (S.votes[it.id] || {}).vote === vote ? "none" : vote;
    send(nv).then(() => {  // 先把投票记下，原因在弹出来的框里补
      paint(nv);
      if (nv === "none") { presence(panel, false); saved.textContent = "已取消"; }
      else { saved.textContent = "已记下，选个原因更准"; openPanel(nv); }
    }).catch(() => { saved.textContent = "没记上：本机服务可能没开"; });
  };
  up.addEventListener("click", () => click("up"));
  down.addEventListener("click", () => click("down"));
  return el("div", { class: "fb" }, el("div", { class: "fb-row" }, up, down, saved), panel);
}
function reasonText(v) {
  const r = [...(v.reasons || []), ...(v.note ? [v.note] : [])];
  return r.length ? `已记下：${r.join("、")}` : "已记下";
}

function metricView(m) {
  return el("div", { class: "metric" }, el("b", { class: "m-v", text: m.value }), el("span", { class: "m-l", text: m.label }), m.note ? el("span", { class: "m-n", text: m.note }) : null);
}
// 卡片元素 → 它的条目，快速查看用
export const itemOf = new WeakMap();
// 一张卡片。role：lead（要闻头条）、second（要闻另两条）或空。抽屉里的内容只在快速查看里显示
export function cardView(it, role = "") {
  const o = it.original, m0 = it.metrics[0], sc = scent(it), first = lede(it), rest = restPoints(it);
  const pirFull = it.pirs.map(q => `${q.id}：${q.q}`).join("；");
  const go = goLink(it);
  const drawer = el("div", { class: "c-drawer" }, el("div", { class: "c-drawer-in" },
    rest.length ? el(it.guide ? "ol" : "ul", { class: "points" }, rest.map(x => el("li", { text: x }))) : null,
    it.best_part ? el("p", { class: "best" }, el("b", { text: "最值得看：" }), it.best_part) : null,
    it.metrics.length > 1 && !it.guide ? el("div", { class: "metrics" }, it.metrics.slice(1).map(metricView)) : null,
    it.more ? el("p", { class: "dr-more" }, el("b", { text: "原文里还有：" }), it.more) : null,
    it.detail ? el("p", { class: "detail", text: it.detail }) : null,
    (it.sections || []).map(s => [el("h4", { text: s.heading }), String(s.body).split(/\n+/).filter(Boolean).map(t => el("p", { text: t }))]),
    it.quote ? el("blockquote", { class: "quote" }, el("p", { text: it.quote }),
      it.quote_from && !/^https?:/.test(it.quote_from) ? el("cite", { text: it.quote_from }) : null) : null,
    it.original_title ? el("div", { class: "cd-row" }, el("span", { class: "cd-k", text: "原标题" }), el("p", { lang: "en", text: it.original_title })) : null,
    it.pirs.length ? el("div", { class: "cd-row" }, el("span", { class: "cd-k", text: "关注问题" }),
      el("ul", { class: "cd-list" }, it.pirs.map(q => el("li", {}, el("b", { text: q.id }), " ", q.q)))) : null,
    sourcesRow(it), whyPicked(it.rank)));
  const node = el("article", { class: "card" + (role ? " " + role : "") + (it.guide ? " guide" : ""), "data-key": it.key, "data-url": goUrl(it) || "", id: `c-${it.id}`,
    tabindex: "-1" },
    el("div", { class: "c-meta" },
      el("span", { class: `kind k-${it.kind}`, text: it.kind_name }), it.bucket_name ? el("span", { class: "bucket", text: it.bucket_name }) : null,
      it.unverified ? el("span", { class: "flag warn", text: "未证实" }) : null, it.wildcard ? el("span", { class: "flag wild", text: "破圈" }) : null,
      el("span", { class: "c-tools" }, readBadge(it), starButton(it))),
    el("h3", { class: "c-title", text: it.title }),
    it.author ? el("p", { class: "author", text: `作者：${it.author}` }) : null,
    first ? el("p", { class: "c-lede", text: first }) : null,
    m0 && !it.guide ? metricView(m0) : null,
    el("div", { class: "c-foot" },
      go, sc.length ? el("span", { class: "scent", title: pirFull ? `对应关注问题 ${pirFull}` : null }, sc.map(x => el("span", { text: x }))) : null,
      el("span", { class: "c-hover" }, feedbackView(it),
        el("button", { type: "button", class: "more-b", "data-expand": "", "aria-haspopup": "dialog", "aria-label": "快速查看", title: "快速查看（空格）" }, el("span", { text: "更多" })))),
    drawer);
  itemOf.set(node, it);
  return node;
}

// ---------- 结论框、判断变化、落选清单 ----------
export function blufChanges(b) {
  return (b.assessment_updates || []).map(u => el("span", { class: "jchg" }, el("b", { text: u.pir }), " ", u.prev_wep ? `${u.prev_wep} → ${u.wep}` : `新判断：${u.wep}`));
}
export function judgmentsView(ups) {
  if (!ups || !ups.length) return null;
  return el("ul", { class: "judg" }, ups.map(u => el("li", {},
    el("p", { class: "judg-q", text: `${u.pir} ${u.q}` }),
    el("p", { class: "judg-j" }, el("span", { class: "wep", text: u.wep }), " ", u.judgment),
    u.prev_judgment ? el("p", { class: "judg-p", text: `之前（${u.prev_wep}）：${u.prev_judgment}` }) : null,
    el("p", { class: "judg-b", text: "依据：" + (u.because || []).map(x => `${x.item_id} ${x.title}`).join("；") }))));
}
export function cutView(cut) {
  if (!cut || !cut.length) return null;
  const scored = cut.some(c => c.total !== undefined);
  const n = cut.filter(c => c.unscored).length;
  return el("details", { class: "cut", "data-cut": "" },
    el("summary", {}, el("span", { class: "cut-t", text: "没选上的" }),
      el("span", { class: "cut-n", text: scored ? `${cut.length - n} 个评过分的事件按总分（满分 5）排，最后 ${n} 条连打分都没进；抽查有没有漏掉大事` : `粗分最高的 ${cut.length} 条，抽查有没有漏掉大事` })),
    el("ol", { class: "cut-l" }, cut.map(c => {
      const u = safeUrl(c.url);
      return el("li", {}, u ? el("a", { href: u, target: "_blank", rel: "noopener noreferrer", text: c.title }) : c.title,
        el("span", { class: "cut-m", text: c.total !== undefined ? ` · ${c.bucket_name} · ${c.total.toFixed(2)} 分 · ${c.why_not}`
          : c.unscored ? ` · ${c.source} · 没进打分` : ` · ${c.source}${c.cluster_size > 1 ? ` · ${c.cluster_size} 家报道` : ""}` }));
    })));
}
export function statLine(b) {
  const s = b.stats || {};
  const n = (b.headlines || []).length + (b.ai || []).length + (b.world || []).length;
  return `${s.sources_ok ?? "?"} 个信源 · ${s.candidates ?? "?"} 条候选 · 选出 ${n} 条${s.read_items != null ? ` · ${s.read_items} 条读了原文` : ""}`;
}
