#!/usr/bin/env python3
"""按你点开了什么，给各块比例提调整建议。只算数，不写文件；周报按它调（build_weekly.py 落盘）。

  python3 scripts/click_weights.py    看看按现在的点开记录会怎么调

- 只算上次调比例之后的简报（同一批点开不会算两次），最多往前看 28 天
- 整天没点开过的不算：那天是没看，不是不喜欢。破圈条目也不算
- 某块点开率比所在板块平均高 10 个百分点就加 3，高 25 个就加 5；低的照样减
- 出现次数少的块往平均靠（当它多了 5 条平均水平的），免得两三条就把比例带跑
- 一个板块里加多少就减多少；每块 5%–35%：再不爱看也留一点，再爱看也不占满
"""
from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import BRIEFS, BUCKETS, MARKS, SECTIONS, WEIGHTS, load_json, now  # noqa: E402

DAYS = 28
MIN_CARDS, MIN_READ = 5, 5   # 一块至少出现几条、一个板块至少点开几条，才够下判断
PRIOR = 5
STEPS = ((0.25, 5), (0.10, 3))
LOW, HIGH = 5, 35


def click_rates(since: str, until: str) -> dict[str, list[int]]:
    """块 -> [点开几条, 出现几条]。"""
    read = (load_json(MARKS, {}) or {}).get("read") or {}
    out: dict[str, list[int]] = {}
    for p in sorted(BRIEFS.glob("*.json")):
        if not since <= p.stem <= until or not read.get(p.stem):
            continue
        b = load_json(p, {})
        for it in (it for k in ("headlines", "ai", "world") for it in b.get(k) or []):
            if it.get("bucket") in BUCKETS and not it.get("wildcard"):
                n = out.setdefault(it["bucket"], [0, 0])
                n[0] += it["id"] in read[p.stem]
                n[1] += 1
    return out


def suggest(buckets: dict[str, int], rates: dict[str, list[int]]) -> tuple[dict[str, int], dict[str, str]]:
    """(要改的块 -> 新比例, 块 -> 原因)。数据不够、或者没有该加又有该减的，就是空的。"""
    new, why = {}, {}
    for sec, name in SECTIONS.items():
        mine = {b: rates[b] for b in BUCKETS if BUCKETS[b][0] == sec and b in rates}
        read, total = sum(r for r, _ in mine.values()), sum(n for _, n in mine.values())
        if read < MIN_READ:
            continue
        avg = read / total
        up, down = [], []
        for b, (r, n) in mine.items():
            diff = (r + PRIOR * avg) / (n + PRIOR) - avg
            step = next((s for edge, s in STEPS if abs(diff) >= edge), 0)
            room = min(step, HIGH - buckets[b] if diff > 0 else buckets[b] - LOW)
            if n >= MIN_CARDS and room > 0:
                (up if diff > 0 else down).append((abs(diff), b, room))
        move = min(sum(x[2] for x in up), sum(x[2] for x in down))
        for side, sign in ((up, 1), (down, -1)):
            left = move
            for _, b, room in sorted(side, reverse=True):  # 差得最多的先调
                k = min(room, left)
                if k:
                    new[b] = buckets[b] + sign * k
                    r, n = mine[b]
                    why[b] = f"{n} 条里点开 {r} 条（{r * 100 // n}%），{name}板块平均 {read * 100 // total}%"
                left -= k
    return new, why


def plan(until: str) -> dict:
    """给周报用：从上次调比例那天算到 until。"""
    w = load_json(WEIGHTS, {})
    since = max(w.get("updated_at") or "", (dt.date.fromisoformat(until) - dt.timedelta(days=DAYS - 1)).isoformat())
    rates = click_rates(since, until)
    new, why = suggest(w["buckets"], rates)
    return {"since": since, "until": until, "rates": rates, "weights": new, "reasons": why}


def report_lines(p: dict, buckets: dict[str, int]) -> list[str]:
    out = [f"## 按点开率算的比例建议（{p['since']} 到 {p['until']} 的简报）"]
    if p["since"] > p["until"]:
        return out + ["上次调比例之后还没有新的点开记录，这周不按点开率调。"]
    out += [f"- {BUCKETS[b][1]}（{b}）：{n} 条里点开 {r} 条" for b, (r, n) in p["rates"].items()] or ["（没有点开记录）"]
    out += [f"- 建议：{BUCKETS[b][1]}（{b}）{buckets[b]}% → {v}%，{p['reasons'][b]}" for b, v in p["weights"].items()] \
        or ["建议：不用调。"]
    return out


if __name__ == "__main__":
    print("\n".join(report_lines(plan(now().date().isoformat()), load_json(WEIGHTS, {})["buckets"])))
