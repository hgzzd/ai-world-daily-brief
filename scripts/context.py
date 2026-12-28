#!/usr/bin/env python3
"""给写作模型准备上下文（比例、反馈、最近报过什么）。

  python3 scripts/context.py               日报用：今天的比例目标、近 14 天反馈、近 3 天已报标题
  python3 scripts/context.py --weekly W    周报用：W 周（如 2026-W51）的全部条目和反馈；不给 W 就是上一周
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (  # noqa: E402
    ASSESSMENTS, BRIEFS, BUCKETS, CANDIDATES, FEEDBACK, STYLE_REASONS, WEIGHTS, WEP, load_json, load_pirs,
    now, read_jsonl,
)
import click_weights  # noqa: E402

WEEKDAYS = "一二三四五六日"


def latest_votes(since: str, until: str | None = None) -> list[dict]:
    """每个条目只取最后一次投票（取消的不算）。"""
    last: dict = {}
    for r in read_jsonl(FEEDBACK):
        if r.get("date", "") < since or (until and r.get("date", "") > until):
            continue
        last[(r["date"], r["item_id"])] = r
    return [r for r in last.values() if r.get("vote") in ("up", "down")]


def feedback_block(votes: list[dict]) -> list[str]:
    if not votes:
        return ["（这段时间还没有反馈）"]
    by_bucket = collections.defaultdict(lambda: [0, 0])
    by_source = collections.defaultdict(lambda: [0, 0])
    style = 0
    for r in votes:
        k = 0 if r["vote"] == "up" else 1
        reasons = set(r.get("reasons") or [])
        if reasons and reasons <= STYLE_REASONS:  # 只说写法好坏、重复，不算对话题的偏好
            style += 1
        elif not r.get("wildcard"):  # 破圈条目不影响偏好
            by_bucket[r.get("bucket")][k] += 1
        for s in r.get("sources") or []:
            by_source[s][k] += 1
    lines = ["按领域（多来点 / 少来点，不含破圈条目）："]
    for b, (u, d) in sorted(by_bucket.items(), key=lambda x: -(x[1][0] - x[1][1])):
        name = BUCKETS.get(b, ("", b))[1]
        lines.append(f"- {name}（{b}）：{u} / {d}，净 {u - d:+d}")
    lines.append("按信源（只列有少来点的）：")
    for s, (u, d) in sorted(by_source.items(), key=lambda x: -x[1][1]):
        if d:
            lines.append(f"- {s}：{u} / {d}")
    if style:
        lines.append(f"另有 {style} 次反馈只关于写法或重复（没算进领域偏好），照着改写法。")
    notes = [r for r in votes if r.get("note") or r.get("reasons")]
    if notes:
        lines.append("用户选的原因和写的话（最近的在前）：")
        for r in sorted(notes, key=lambda r: r.get("at", ""), reverse=True)[:25]:
            why = "；".join(list(r.get("reasons") or []) + ([r["note"]] if r.get("note") else []))
            lines.append(f"- [{'多来点' if r['vote'] == 'up' else '少来点'}] {r.get('title', '')} —— {why}")
    return lines


def brief_items(b: dict):
    for key in ("headlines", "ai", "world"):
        for it in b.get(key) or []:
            yield key, it


def daily():
    t = now()
    date = t.date().isoformat()
    w = load_json(WEIGHTS, {})
    total = w.get("daily_items", 20)
    out = [f"# 今天：{date}（星期{WEEKDAYS[t.weekday()]}），达拉斯时间 {t:%H:%M}", ""]
    sel = w.get("selection") or {}
    out.append(f"## 各块比例（选哪几条由 pick.py 按比例和总分决定，你只管打分）")
    out.append(f"全部约 {total} 条（含 3 条要闻）。打分清单每块至少 {sel.get('min_per_bucket', 3)} 个事件"
               f"（候选里有的话），一共 35–50 个；比例高的块多挑几个。")
    for sec, name in (("ai", "AI"), ("world", "世界")):
        n = total * w["sections"][sec] / 100
        out.append(f"- {name} 占 {w['sections'][sec]}%，约 {n:.0f} 条：")
        for b, (s_, bn) in BUCKETS.items():
            if s_ == sec:
                pct = w["buckets"][b]
                out.append(f"  - {bn}（{b}）{pct}% ≈ {n * pct / 100:.1f} 条")
    out.append(f"- 破圈最多 {sel.get('wildcard_max', 2)} 条，按任务说明里的定义标 wildcard；没有合格的就一个都不标。")
    pirs = load_pirs()
    if pirs:
        out += ["", "## 关注问题（PIR）和当前判断",
                "用户要持续回答的问题。打分时\"贴合\"一项看事件跟这些问题的关系；pirs 只写最主要的 1–2 个编号。",
                "每个问题下面是目前的判断。今天的事改变了哪个判断（或者够写第一版了），按任务说明里的"
                "\"判断更新\"写进草稿的 assessments。"]
        out += judgments_block(pirs)
    out += ["", "## 近 14 天的反馈"]
    since = (t.date() - dt.timedelta(days=14)).isoformat()
    out += feedback_block(latest_votes(since))
    out += ["", "## 最近 3 天已经报过的（不要重复，除非有重大新进展）"]
    for p in sorted(BRIEFS.glob("*.json"), reverse=True):
        if p.stem >= date:
            continue
        b = load_json(p, {})
        out.append(f"### {p.stem}")
        out += [f"- {it['title']}" for _, it in brief_items(b)]
        out += [f"- [导读] {d['title']}" for d in b.get("deep_reads", [])]
        if p.stem < (t.date() - dt.timedelta(days=3)).isoformat():
            break
    # 本周（周一到周日）有没有思想与文化的导读（旧简报叫深读）
    monday = t.date() - dt.timedelta(days=t.weekday())
    has_ideas = False
    for p in BRIEFS.glob("*.json"):
        if monday.isoformat() <= p.stem < date:
            if any(d.get("bucket") == "w_ideas" for d in load_json(p, {}).get("deep_reads", [])):
                has_ideas = True
    out += ["", "## 本周的思想与文化导读",
            "本周已经有了。" if has_ideas else
            f"本周（{monday} 起）还没有。今天有合适的候选就安排一篇；今天是星期{WEEKDAYS[t.weekday()]}，"
            + ("这周只剩今天了，必须安排。" if t.weekday() == 6 else "周日前必须有一篇。")]
    cand = load_json(CANDIDATES / f"{date}.json")
    out += ["", "## 候选清单"]
    if cand:
        zh = sum(1 for i in cand["items"] if i["lang"] == "zh")
        out.append(f"{CANDIDATES / (date + '.md')}：{len(cand['items'])} 条（中文 {zh} 条），"
                   f"{cand['sources_ok']}/{cand['sources_total']} 个信源能用。")
    else:
        out.append("还没有今天的候选清单，先运行 python3 scripts/fetch.py。")
    print("\n".join(out))


def week_range(week: str) -> tuple[dt.date, dt.date]:
    y, wk = week.split("-W")
    start = dt.date.fromisocalendar(int(y), int(wk), 1)
    return start, start + dt.timedelta(days=6)


def weekly(week: str | None):
    if not week:
        y, wk, _ = (now().date() - dt.timedelta(days=7)).isocalendar()
        week = f"{y}-W{wk:02d}"
    a, z = week_range(week)
    w = load_json(WEIGHTS, {})
    out = [f"# 周报：{week}（{a} 到 {z}）", "", "## 当前比例（占所在板块的 %）"]
    for b, (s, bn) in BUCKETS.items():
        out.append(f"- {bn}（{b}，{'AI' if s == 'ai' else '世界'}）：{w['buckets'][b]}%")
    out += ["", "## 本周反馈"]
    votes = latest_votes(a.isoformat(), z.isoformat())
    out.append(f"共 {sum(r['vote'] == 'up' for r in votes)} 次多来点、{sum(r['vote'] == 'down' for r in votes)} 次少来点。")
    out += feedback_block(votes)
    out += [""] + click_weights.report_lines(click_weights.plan(z.isoformat()), w["buckets"])
    out += ["", "## 本周每天的条目（引用时用 日期 + 编号）"]
    n = 0
    for p in sorted(BRIEFS.glob("*.json")):
        if not (a.isoformat() <= p.stem <= z.isoformat()):
            continue
        b = load_json(p, {})
        out.append(f"### {p.stem}")
        for _, it in brief_items(b):
            n += 1
            gist = it.get("why") or "；".join(it.get("points") or [])  # 旧简报有 why，新卡片用要点
            out.append(f"- {it['id']} [{it.get('bucket_name')}] {it['title']} —— {gist}")
        for d in b.get("deep_reads", []):
            out.append(f"- {d['id']} [导读·{d.get('bucket_name')}] {d['title']} —— {d.get('summary') or d.get('conclusion', '')}")
    if not n:
        out.append("（这一周没有日报）")
    else:
        out += pir_coverage(a.isoformat(), z.isoformat())
        out += ["", "## 关注问题的当前判断（复核用）"] + judgments_block(load_pirs())
        import validate  # 延迟导入：要联网抓维基百科
        out += validate.report_lines(validate.check_week(a, z))
    print("\n".join(out))


def judgments_block(pirs: dict) -> list[str]:
    judg = load_json(ASSESSMENTS, {}) or {}
    out = [f"估计性用语只能用：" + "、".join(f"{k}（{v}）" for k, v in WEP.items()) + "。"]
    for b, (_, bn) in BUCKETS.items():
        if not pirs.get(b):
            continue
        out.append(f"### {bn}（{b}）")
        for q in pirs[b]:
            j = judg.get(q["id"])
            cur = (f"当前判断（{j['wep']}，{j['updated']} 更新）：{j['judgment']}" if j else "当前判断：还没有")
            out.append(f"- {q['id']} {q['q']}")
            out.append(f"  {cur}")
    return out


def pir_coverage(since: str, until: str) -> list[str]:
    """本周每个关注问题被几条快讯回答；0 条的就是搜集缺口。"""
    pirs = load_pirs()
    if not pirs:
        return []
    hits = collections.Counter()
    for p in BRIEFS.glob("*.json"):
        if since <= p.stem <= until:
            for _, it in brief_items(load_json(p, {})):
                for q in it.get("pirs") or []:
                    hits[q["id"] if isinstance(q, dict) else q] += 1
    out = ["", "## 关注问题覆盖（本周回答了每个问题的快讯条数）"]
    gaps = []
    for b, (_, bn) in BUCKETS.items():
        qs = pirs.get(b) or []
        if qs:
            out.append(f"- {bn}：" + "；".join(f"{q['id']} {hits[q['id']]} 条" for q in qs))
            gaps += [f"{q['id']} {q['q']}" for q in qs if not hits[q["id"]]]
    out.append("整周没有答案的问题（搜集缺口）：" + ("无" if not gaps else ""))
    out += [f"- {g}" for g in gaps]
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--weekly", nargs="?", const="", default=None)
    a = ap.parse_args()
    if a.weekly is None:
        daily()
    else:
        weekly(a.weekly or None)
