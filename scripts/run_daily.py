#!/usr/bin/env python3
"""从头到尾跑一遍今天的日报，不需要 Claude 桌面 App。

  python3 scripts/run_daily.py           接着今天的进度往下跑（跑完的步骤不重来）
  python3 scripts/run_daily.py --force   不管今天试过几次，再试一次

步骤：抓取 → 打分（模型，同时独立打两遍、取平均）→ 挑选 → 读原文 → 写卡片（模型）→ 核对并生成网页。
模型一共调用三次；脚本查出错误，才把错误退给模型改，每步最多改 2 次。
卡住时把原因写进 data/run_status.json（网页顶部会显示），并弹一条系统通知；下一次定时器会从卡住的那步接着跑。
"""
from __future__ import annotations

import concurrent.futures as cf
import hashlib
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fetch_article  # noqa: E402
import merge_scores  # noqa: E402
from common import (  # noqa: E402
    BRIEFS, BUCKETS, CANDIDATES, CREDIBILITY, DRAFTS, ROOT, RUN_STATUS, SCORE_DIMS, WEIGHTS, WEP, load_json,
    now, save_json, set_run_status, today,
)
from llm import MODEL, LLMError, ask, login_expires, material  # noqa: E402

TASKS = ROOT / "tasks"
FIX_ROUNDS = 2      # 脚本查出错误后，最多让模型改几次
MAX_TRIES = 3       # 同一步因为内容不合格失败这么多次，今天就不再自动试（登录、额度、断网不算）
MIN_SOURCES = 0.5   # 抓到的信源不到一半，多半是断网，等下一轮再抓
LONG_READS = 4      # 给几篇长一些的正文，供挑导读
KIND_NAME = {"auth": "Claude 登录过期了，要重新登录", "limit": "Claude 额度用完了，恢复后会自动接着跑",
             "offline": "连不上 Claude，多半是断网，恢复后会自动接着跑"}

_INT = {"type": "integer", "minimum": 1, "maximum": 5}
_STR = {"type": "string"}
_STRS = {"type": "array", "items": _STR}


def _obj(props: dict, optional: tuple = ()) -> dict:
    return {"type": "object", "properties": props, "required": [k for k in props if k not in optional],
            "additionalProperties": False}


def _list(item: dict) -> dict:
    return {"type": "array", "items": item}


SCORES_SCHEMA = _obj({"events": _list(_obj({
    "key": _STR, "ids": _STRS, "bucket": {"type": "string", "enum": list(BUCKETS)}, "label": _STR,
    "scores": _obj({k: _INT for k in (*SCORE_DIMS, CREDIBILITY)}), "pirs": _STRS,
    "feedback": {"type": "integer", "enum": [-1, 0, 1]}, "feedback_why": _STR,
    "wildcard": {"type": "boolean"}, "wildcard_why": _STR, "unverified": {"type": "boolean"}}))})
_CARD = _obj({
    "event": _STR, "kind": {"type": "string", "enum": ["release", "research", "data", "policy", "event", "opinion", "market"]},
    "title": _STR, "points": _STRS,
    "metrics": _list(_obj({"label": _STR, "value": _STR, "note": _STR, "evidence": _STR}, ("note",))),
    "read_url": _STR, "original_kind": _STR, "more": _STR, "quote": _STR, "author": _STR,
    "unverified": {"type": "boolean"}}, ("metrics", "read_url", "original_kind", "more", "author"))
DRAFT_SCHEMA = _obj({
    "bluf": _STRS, "headlines": _list(_CARD), "ai": _list(_CARD), "world": _list(_CARD),
    "deep_reads": _list(_obj({"url": _STR, "ids": _STRS, "bucket": {"type": "string", "enum": list(BUCKETS)},
                              "title": _STR, "conclusion": _STR, "points": _STRS, "best_part": _STR,
                              "original_kind": _STR}, ("original_kind",))),
    "assessments": _list(_obj({"pir": _STR, "judgment": _STR, "wep": {"type": "string", "enum": list(WEP)},
                               "because": _STRS}))})


class Stop(Exception):
    """这一轮到此为止：step 是卡在哪一步，kind 是原因的类别。"""

    def __init__(self, step: str, kind: str, errors: list[str]):
        super().__init__(errors[0] if errors else kind)
        self.step, self.kind, self.errors = step, kind, errors


def run(*args: str) -> tuple[bool, str]:
    """跑一个脚本，返回（成不成功，它打印的全部内容）。"""
    r = subprocess.run([sys.executable, *args], cwd=ROOT, capture_output=True, text=True)
    out = r.stdout + (("\n" + r.stderr) if r.returncode else "")
    return r.returncode == 0, out


def errors_in(out: str) -> list[str]:
    return [ln for ln in out.splitlines() if ln.startswith("错误：")] or [out.strip()[-400:] or "没有任何输出"]


def notify(msg: str) -> None:
    subprocess.run(["/usr/bin/osascript", "-e", "on run argv", "-e",
                    'display notification (item 1 of argv) with title "每日简报"', "-e", "end run", msg],
                   capture_output=True)


def report_stop(job: str, e: Stop) -> None:
    """记下卡在哪一步；同一个原因一天只通知一次。"""
    st = load_json(RUN_STATUS, {}) or {}
    old = (st.get(job) or {}) if st.get("date") == today() else {}
    tries = dict(old.get("tries") or {})
    if e.kind == "content":
        tries[e.step] = tries.get(e.step, 0) + 1
    seen = list(old.get("notified") or [])
    why = KIND_NAME.get(e.kind) or e.errors[0]
    key = f"{e.step}:{e.kind}"
    if key not in seen:
        notify(f"卡在“{e.step}”：{why}"[:180])
        seen.append(key)
    set_run_status(job, {"ok": False, "step": e.step, "kind": e.kind, "why": why[:300], "errors": e.errors[:6],
                         "tries": tries, "notified": seen})
    print(f"卡在“{e.step}”：{why}")


def tries_left(job: str, step: str) -> bool:
    st = load_json(RUN_STATUS, {}) or {}
    n = ((st.get(job) or {}).get("tries") or {}).get(step, 0) if st.get("date") == today() else 0
    return n < MAX_TRIES or "--force" in sys.argv


def ask_checked(job: str, step: str, system: str, user: str, schema: dict, save, check, merge, first=None) -> str:
    """让模型写一份 JSON → 存下 → 脚本检查；有错就把错误退给它改。返回检查脚本的输出。
    first：第一版怎么来，不给就是问一次模型。"""
    if not tries_left(job, step):
        raise Stop(step, "gave_up", [f"今天已经试了 {MAX_TRIES} 次都不合格，不再自动试。要再试：python3 scripts/run_{job}.py --force"])
    try:
        data = first() if first else ask(step, system, user, schema)
        for left in range(FIX_ROUNDS, -1, -1):
            save(data)
            ok, out = check()
            if ok:
                return out
            errs = errors_in(out)
            if not left:
                raise Stop(step, "content", errs)
            fix = (f"{user}\n\n## 你上一版交的 JSON\n{json.dumps(data, ensure_ascii=False)}\n\n"
                   "## 脚本检查出的错误\n" + "\n".join(errs) + "\n\n"
                   "只改出错的地方。列表里只交回要改的那几项（写完整的一项，会按编号替换原来的），不用改的列表交空列表。")
            data = merge(data, ask(step + "·改错", system, fix, schema))
    except LLMError as e:
        raise Stop(step, e.kind, [str(e)]) from None
    raise AssertionError("走不到这里")


def merge_rows(old: list, new: list, key: str) -> list:
    """按编号替换；编号对不上的加在后面。"""
    fresh = {r.get(key): r for r in new}
    return [fresh.pop(r.get(key), r) for r in old] + list(fresh.values())


# ---------- 各步 ----------

def step_fetch(date: str) -> None:
    st = load_json(RUN_STATUS, {}) or {}
    f = (st.get("fetch") or {}) if st.get("date") == date else {}
    good = lambda x: x.get("ok") and x.get("sources_ok", 0) >= MIN_SOURCES * (x.get("sources_total") or 1)  # noqa: E731
    if good(f) and (CANDIDATES / f"{date}.json").exists():
        return
    ok, out = run("scripts/fetch.py")
    if not ok:
        raise Stop("抓取", "other", errors_in(out))
    f = (load_json(RUN_STATUS, {}) or {}).get("fetch") or {}
    if not good(f):
        raise Stop("抓取", "network", [f"只抓到 {f.get('sources_ok', 0)}/{f.get('sources_total', 0)} 个信源，多半是断网，半小时后再抓"])
    print(out.strip().splitlines()[-2])


def picked_ok(date: str) -> bool:
    scores, picked = DRAFTS / f"{date}.scores.json", load_json(DRAFTS / f"{date}.picked.json", {}) or {}
    return scores.is_file() and hashlib.sha1(scores.read_bytes()).hexdigest() == picked.get("scores_sha")


def score_events(system: str, user: str, valid: set[str]) -> dict:
    """独立打两遍分，同时跑，互相看不见。有一遍没成（多半是额度），就用成了的那一遍，不耽误出简报。
    只打一遍：把 config/weights.json 里 selection.score_runs 改成 1。"""
    runs = ((load_json(WEIGHTS, {}) or {}).get("selection") or {}).get("score_runs", 2)

    def once(n: int):
        try:
            return ask(f"打分{n}", system, user, SCORES_SCHEMA)["events"]
        except LLMError as e:
            return e

    with cf.ThreadPoolExecutor(2) as ex:
        got = list(ex.map(once, (1, 2) if runs == 2 else (1,)))
    good = [g for g in got if not isinstance(g, LLMError)]
    if not good:
        raise got[0]
    if len(good) == 1:
        for g in got:
            if isinstance(g, LLMError):
                print(f"提醒：有一遍打分没成（{g}），今天只用一遍的分")
        return {"runs": 1, "events": merge_scores.tidy(good[0], valid)}
    return {"runs": 2, "events": merge_scores.merge(good[0], good[1], valid)}


def step_score(date: str, context: str) -> None:
    if picked_ok(date):
        return
    valid = {c["id"] for c in load_json(CANDIDATES / f"{date}.json")["items"]}
    system = (TASKS / "score.md").read_text("utf-8")
    user = (f"{context}\n\n{material('候选清单', (CANDIDATES / f'{date}.md').read_text('utf-8'))}\n\n"
            "读完上面全部候选，按说明交回打分清单。")
    out = ask_checked("daily", "打分", system, user, SCORES_SCHEMA,
                      save=lambda d: save_json(DRAFTS / f"{date}.scores.json", dict(d, model=MODEL)),
                      check=lambda: run("scripts/pick.py", date),
                      merge=lambda old, new: dict(old, events=merge_rows(old["events"], new["events"], "key")),
                      first=lambda: score_events(system, user, valid))
    print(next((ln for ln in out.splitlines() if ln.startswith("入选")), "挑选完成"))


def step_read(date: str) -> str:
    """读全部入选事件的原文，整理成写卡片用的材料。读过的存成文件，重跑不再读。"""
    path = DRAFTS / f"{date}.material.md"
    picked_path = DRAFTS / f"{date}.picked.json"
    if path.exists() and path.stat().st_mtime > picked_path.stat().st_mtime:
        return path.read_text("utf-8")
    picked, by_id = load_json(picked_path), {c["id"]: c for c in load_json(CANDIDATES / f"{date}.json")["items"]}
    events = {e["key"]: e for e in load_json(DRAFTS / f"{date}.scores.json")["events"]}
    keys = picked["headlines"] + picked["ai"] + picked["world"]
    # 导读可以选没入选的思想与文化事件，给两篇备用
    spare = [k for k in picked["not_picked"] if events[k]["bucket"] == "w_ideas"][:2]
    got = fetch_article.read_events(date, keys + spare, events, by_id)
    depth = lambda k: events[k]["scores"]["depth"] + events[k]["scores"]["breakthrough"]  # noqa: E731
    long = set(sorted((k for k in keys if got[k][0] and not got[k][0]["partial"]), key=depth, reverse=True)[:LONG_READS])
    long |= {k for k in spare if got[k][0] and not got[k][0]["partial"]}

    def block(k: str, no: str) -> list[str]:
        e, (r, _) = events[k], got[k]
        s = e["scores"]
        out = [f"\n### {k}（{no}）{e['label']}",
               f"块 {e['bucket']}；深度 {s['depth']}、突破 {s['breakthrough']}、可信度 {s[CREDIBILITY]}"
               + ("；未证实" if e.get("unverified") or s[CREDIBILITY] == 2 else "")]
        for cid in e["ids"]:
            c = by_id.get(cid)
            if not c:
                continue
            ex = c.get("extra") or {}
            out.append(f"- 候选 {cid} | {c['source']} | {c['type']} | {c['title']}")
            if ex.get("ai_text"):
                out.append(f"  （标题和摘要是模型写的，不能摘作 quote 或 evidence；能摘的只有原标题：{ex.get('original_title') or '无'}）")
            if c["summary"]:
                out.append(f"  > {c['summary']}")
        if r:
            out += [f"原文：{r['url']}（{fetch_article.note(r)}）", f"原文标题：{r['title']}",
                    r["body"][:12000 if k in long else 3000]]
        else:
            out.append("原文：没读到。不写 read_url，quote 和 evidence 从上面的候选里摘。")
        return out

    lines = []
    for name, sec, prefix in (("要闻", "headlines", "h"), ("AI 快讯", "ai", "a"), ("世界快讯", "world", "w")):
        lines.append(f"\n## {name}（草稿的 {sec}，{len(picked[sec])} 条）")
        for i, k in enumerate(picked[sec], 1):
            lines += block(k, f"{prefix}{i}")
    if any(got[k][0] for k in spare):
        lines.append("\n## 没入选、但可以做思想与文化导读的（不写卡片）")
        for k in spare:
            if got[k][0]:
                lines += block(k, "备用")
    path.write_text("\n".join(lines), encoding="utf-8")
    print(f"读到 {sum(1 for k in keys if got[k][0] and not got[k][0]['partial'])}/{len(keys)} 条原文")
    return "\n".join(lines)


def step_write(date: str, context: str, text: str) -> None:
    picked = load_json(DRAFTS / f"{date}.picked.json")
    lists = "\n".join(f"- {sec}：{', '.join(picked[sec])}" for sec in ("headlines", "ai", "world"))
    user = (f"{context}\n\n{material('入选事件和原文', text)}\n\n"
            f"给下面每个事件写一张卡片，三个列表里的 event 要和这里一一对应、顺序一样：\n{lists}\n"
            "没有内容的可选字段就不写，不要写空字符串。")

    def clean(d: dict) -> dict:
        for sec in ("headlines", "ai", "world", "deep_reads"):
            d[sec] = [{k: v for k, v in c.items() if v not in ("", None)} for c in d[sec]]
        return dict(d, model=MODEL)

    def merge(old: dict, new: dict) -> dict:
        d = {sec: merge_rows(old[sec], new[sec], "event") for sec in ("headlines", "ai", "world")}
        return dict(d, bluf=new["bluf"] or old["bluf"], deep_reads=new["deep_reads"] or old["deep_reads"],
                    assessments=merge_rows(old["assessments"], new["assessments"], "pir"))

    out = ask_checked("daily", "写卡片", (TASKS / "write.md").read_text("utf-8"), user, DRAFT_SCHEMA,
                      save=lambda d: save_json(DRAFTS / f"{date}.json", clean(d)),
                      check=lambda: run("scripts/build_brief.py", date), merge=merge)
    print("\n".join(ln for ln in out.splitlines() if ln.startswith(("提醒：", "完成："))))


def main() -> int:
    date = today()
    if (BRIEFS / f"{date}.json").exists() and "--force" not in sys.argv:
        print(f"{date} 的日报已经有了。")
        return 0
    try:
        step_fetch(date)
        ok, context = run("scripts/context.py")
        if not ok:
            raise Stop("准备上下文", "other", errors_in(context))
        step_score(date, context)
        step_write(date, context, step_read(date))
    except Stop as e:
        report_stop("daily", e)
        return 1
    set_run_status("daily", {"ok": True, "model": MODEL, "login_expires": login_expires()})
    return 0


if __name__ == "__main__":
    sys.exit(main())
