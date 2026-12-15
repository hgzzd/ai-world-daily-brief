"""候选预筛：把讲同一件事的候选按标题归成一组，标出必看条目，给每条打粗分。只用 Python 标准库。

默认只排序、不裁剪：全部候选都给模型全文，必看的排在每块前面。
config/weights.json 里 prescreen.cut 设为 true 时才裁剪：粗分前 focus_max 条给全文，其余只给标题。
2026-12-14 的实测：只留 150 条的话，模型实际选用的 58 条里有 29 条会被藏成只剩标题，所以默认不裁。
每天 build_brief.py 会记下"选用的候选有多少在前 150 条里"（命中率），攒够数据再决定要不要开。
"""
from __future__ import annotations

import math
import re

FOCUS_MAX = 150       # 重点候选上限（必看的条目超过时照样全留）
PER_BUCKET_MIN = 6    # 每块至少留几条进重点，保证冷门块也有得挑
TYPE_WEIGHT = {"一手": 1.0, "独立分析": 0.8, "精选": 0.7, "前瞻": 0.6, "社媒": 0.5}
STOP = set("""a an the of to in for on with and or is are was were be been by as at from into over after
about than that this these those it its his her their our your we you they he she i new how why what when who
will can could would should may might more most says said say report reports update updates launch launches
launched announces announced introduces introducing via vs just now first one two three ai not no do does has
have had up out off amid against under""".split())
SUFFIX = re.compile(r"\s+[-–—|]\s+[^-–—|]{1,40}$")  # Google 新闻标题末尾的" - 媒体名"
WORD = re.compile(r"[a-z0-9][a-z0-9.+\-]*[a-z0-9]|[a-z0-9]")
HAN = re.compile(r"[一-鿿]+")


def title_tokens(title: str) -> set[str]:
    t = SUFFIX.sub("", title or "").lower()
    toks = {w for w in WORD.findall(t) if w not in STOP and len(w) > 1}
    for run in HAN.findall(t):  # 中文按相邻两个字切
        toks |= {run[i:i + 2] for i in range(len(run) - 1)}
    return toks


def cluster(items: list[dict]) -> list[list[int]]:
    """标题相似（共享 ≥3 个词、重合度 ≥0.4）且来自不同信源的条目归成一组。返回 2 条以上的组。"""
    toks = [title_tokens(it["title"]) for it in items]
    parent = list(range(len(items)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(items)):
        if len(toks[i]) < 3:
            continue
        for j in range(i + 1, len(items)):
            if items[i]["source_id"] == items[j]["source_id"] or len(toks[j]) < 3:
                continue
            inter = len(toks[i] & toks[j])
            if inter >= 3 and inter / len(toks[i] | toks[j]) >= 0.4:
                parent[find(i)] = find(j)
    groups: dict[int, list[int]] = {}
    for i in range(len(items)):
        groups.setdefault(find(i), []).append(i)
    return sorted((g for g in groups.values() if len(g) > 1), key=len, reverse=True)


def engagement(extra: dict) -> float:
    n = 0.0
    for k in ("points", "likes", "stars_today", "upvotes", "volume_24h"):
        v = extra.get(k)
        if isinstance(v, (int, float)):
            n = max(n, float(v) / (1000 if k == "volume_24h" else 1))
    return min(1.0, math.log10(1 + n) / 4)


def must_read(it: dict) -> bool:
    ex = it.get("extra") or {}
    return (it["type"] == "一手" or ex.get("watchlist") or "page" in ex
            or (it.get("cluster_size") or 1) >= 2)


def annotate(items: list[dict], focus_max: int = FOCUS_MAX) -> dict:
    """给每条候选加 cluster、cluster_size、must（必看）、score、focus（粗分前 focus_max）。返回统计。"""
    for it in items:
        it["cluster"], it["cluster_size"] = None, 1
    for n, g in enumerate(cluster(items), 1):
        for i in g:
            items[i]["cluster"], items[i]["cluster_size"] = f"e{n}", len(g)
    for it in items:
        ex = it.get("extra") or {}
        s = TYPE_WEIGHT.get(it["type"], 0.6) + engagement(ex)
        s += 0.5 * min(it["cluster_size"] - 1, 3)
        if ex.get("watchlist"):
            s += 1.0
        if "page" in ex:
            s += 0.5
        if it.get("age_h") is not None:
            s += 0.5 * max(0.0, 1 - it["age_h"] / 48)
        it["score"] = round(s, 3)
        it["must"] = bool(must_read(it))
        it["focus"] = False
    focus = {id(it) for it in items if it["must"]}
    by_bucket: dict[str, list[dict]] = {}
    for it in items:
        by_bucket.setdefault(it["bucket_hint"], []).append(it)
    for lst in by_bucket.values():
        for it in sorted(lst, key=lambda x: -x["score"])[:PER_BUCKET_MIN]:
            focus.add(id(it))
    for it in sorted(items, key=lambda x: -x["score"]):
        if len(focus) >= focus_max:
            break
        focus.add(id(it))
    for it in items:
        it["focus"] = id(it) in focus
    return {"must": sum(it["must"] for it in items), "focus": sum(it["focus"] for it in items),
            "total": len(items), "clusters": len({it["cluster"] for it in items if it["cluster"]})}
