// 快速查看：点卡片或按空格，详情浮在页面上方，从卡片原来的位置长出来；后面的卡片一张都不动。
// 鼠标打开、关闭有动画（卡片长大成浮层、再缩回去），键盘打开、关闭直接出现和消失。
// 打开时 j / k 直接换成下一条 / 上一条（keys.js 里换当前条，再调 showInLook）。点开的每一条都自动标为已读。
import { el, icon, fill, reduced, isRead, setRead } from "./core.js";
import { cardView, feedbackView, itemOf } from "./cards.js";

let box = null, frame = null, sheet = null, scrim = null, card = null, back = null, anims = [];
const app = () => document.getElementById("app");
export const lookCard = () => (card?.isConnected ? card : null);

function build() {
  scrim = el("div", { class: "look-scrim" });
  sheet = el("div", { class: "look-sheet", role: "dialog", "aria-modal": "true", tabindex: "-1" });
  frame = el("div", { class: "look-frame" }, sheet);
  box = el("div", { class: "look", hidden: true }, scrim, frame);
  scrim.addEventListener("click", () => closeLook("mouse"));
  frame.addEventListener("click", e => { if (e.target === frame) closeLook("mouse"); });
  document.body.append(box);
}
const step = dir => () => window.dispatchEvent(new CustomEvent("look-step", { detail: dir }));
function paint(c) {
  const it = itemOf.get(c);
  // 点开就算读过；卡片右上角的勾仍可手动改回未读
  if (!isRead(it)) setRead(it.date, [it.id]);
  const d = cardView(it);
  d.removeAttribute("id");
  fill(sheet, d, el("div", { class: "look-bar" },
    el("span", { class: "look-keys" }, el("kbd", { text: "j" }), " ", el("kbd", { text: "k" }), " 下一条 / 上一条　", el("kbd", { text: "Esc" }), " 关闭"),
    el("span", { class: "look-nav" },
      el("button", { type: "button", class: "tb-btn", title: "上一条（k）", onclick: step(-1) }, icon("prev", "ic sm"), el("span", { text: "上一条" })),
      el("button", { type: "button", class: "tb-btn", title: "下一条（j）", onclick: step(1) }, el("span", { text: "下一条" }), icon("next", "ic sm")),
      el("button", { type: "button", class: "tb-btn look-done", onclick: () => closeLook("mouse") }, "完成"))));
  sheet.setAttribute("aria-label", it.title);
  sheet.scrollTop = 0;
}
// 浮层里投过票，卡片上的反馈按钮跟着更新
function syncBack(c) {
  const fb = c?.isConnected && c.querySelector(".c-foot .fb");
  if (fb) fb.replaceWith(feedbackView(itemOf.get(c)));
}
function stop() { anims.forEach(a => a.cancel()); anims = []; sheet?.classList.remove("morph"); }
// 卡片的位置 → 浮层的起点：等宽缩放 + 顶边对齐 + clip-path 裁成卡片的高度和圆角，看起来像卡片自己长大
function fromCard(c) {
  const a = c.getBoundingClientRect(), b = sheet.getBoundingClientRect();
  if (!a.width || a.bottom < 0 || a.top > innerHeight) return null;
  const s = a.width / b.width, dx = a.left + a.width / 2 - (b.left + b.width / 2), dy = a.top - b.top;
  const r = parseFloat(getComputedStyle(c).borderTopLeftRadius) || 20, R = parseFloat(getComputedStyle(sheet).borderTopLeftRadius) || 24;
  return {
    from: { transform: `translate(${dx}px, ${dy}px) scale(${s})`, clipPath: `inset(0 0 ${Math.max(0, b.height - a.height / s)}px 0 round ${r / s}px)` },
    to: { transform: "none", clipPath: `inset(0 0 0 0 round ${R}px)` },
  };
}

export function openLook(c, how = "key") {
  if (!itemOf.has(c)) return;
  if (!box) build();
  stop();  // 正在收回去时又打开：打断收回，从这张卡重新长出来
  if (card) syncBack(card); else back = document.activeElement;
  document.querySelectorAll(".card.ghost").forEach(n => n.classList.remove("ghost"));
  card = c; c.classList.add("ghost");
  paint(c);
  box.hidden = false;
  app().inert = true;
  document.documentElement.classList.add("look-on");
  sheet.focus({ preventScroll: true });
  if (how !== "mouse") return;  // 键盘打开：直接出现
  const f = reduced.matches ? null : fromCard(c);
  if (!f) { anims = [frame.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 150, easing: "ease-out" })]; return; }
  sheet.classList.add("morph");  // 长大的时候先不带阴影，到位后阴影再淡入（clip-path 会把阴影裁掉）
  const grow = sheet.animate([{ ...f.from, opacity: .6 }, { ...f.to, opacity: 1 }], { duration: 300, easing: "cubic-bezier(.32, .72, 0, 1)" });
  anims = [grow, scrim.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 240, easing: "ease-out" })];
  grow.finished.then(() => sheet.classList.remove("morph"), () => {});
}
// 打开时换一条：内容直接换，不带动画
export function showInLook(c) {
  if (!card || c === card || !itemOf.has(c)) return;
  stop();
  card.classList.remove("ghost"); syncBack(card);
  card = c; c.classList.add("ghost");
  paint(c);
}
export function closeLook(how = "key") {
  if (!card) return;
  const c = card; card = null;
  stop();
  app().inert = false;
  syncBack(c);
  (c.isConnected ? c : back)?.focus?.({ preventScroll: true });
  const done = () => { stop(); box.hidden = true; sheet.replaceChildren(); c.classList.remove("ghost"); document.documentElement.classList.remove("look-on"); };
  if (how !== "mouse" || !c.isConnected) return done();  // 键盘关闭：直接消失
  const f = reduced.matches ? null : fromCard(c);
  // 收回去比打开快：200ms；fill: forwards 停在终点，等 done 一起清掉，避免最后一帧闪回
  const opt = { duration: f ? 200 : 120, easing: "cubic-bezier(.23, 1, .32, 1)", fill: "forwards" };
  if (f) sheet.classList.add("morph");
  const shrink = f ? sheet.animate([{ ...f.to, opacity: 1 }, { ...f.from, opacity: .5 }], opt) : frame.animate([{ opacity: 1 }, { opacity: 0 }], opt);
  anims = [shrink, scrim.animate([{ opacity: 1 }, { opacity: 0 }], opt)];
  shrink.finished.then(done, () => {});
}
// 换页面、换筛选时卡片会重画，浮层直接关掉
addEventListener("hashchange", () => closeLook());
addEventListener("filters", () => closeLook());
