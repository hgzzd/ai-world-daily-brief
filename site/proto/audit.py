#!/usr/bin/env python3
"""审计 data/briefs 和 data/drafts 下长得像日报的 JSON（含 headlines/ai/world/deep_reads）。

只用标准库。按来源（briefs / drafts）、按版块、以及总体，输出：
条数、标题字数、首行文字字数、各字段覆盖率、来源数、pirs 数、bluf 有无、bucket_name 分布。
"""
import json
import math
import statistics
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SECTIONS = ("headlines", "ai", "world", "deep_reads")
FIELDS = ("kind", "metrics", "points", "quote", "conclusion", "original", "author")
FLAGS = ("unverified", "wildcard")
ORIGINS = ("briefs", "drafts")


def is_brief(d):
    return isinstance(d, dict) and all(k in d for k in SECTIONS)


def present(v):
    return v not in (None, "", [], {})


def fmt(x):
    if isinstance(x, float) and x.is_integer():
        return int(x)
    if isinstance(x, float):
        return round(x, 1)
    return x


def dist(vals, with_p90):
    if not vals:
        return "无数据"
    s = sorted(vals)
    n = len(s)
    out = f"min {s[0]} / median {fmt(statistics.median(s))}"
    if with_p90:
        out += f" / p90 {s[math.ceil(0.9 * n) - 1]}"
    return out + f" / max {s[-1]}"


def pct(k, n):
    return f"{k}/{n} ({100 * k / n:.0f}%)" if n else "0/0"


def first_line(it):
    pts = it.get("points")
    if isinstance(pts, list) and pts:
        return str(pts[0])
    return str(it.get("why") or "")


def aggregate(items):
    n = len(items)
    titles = [(len(str(it.get("title") or "")), str(it.get("title") or "")) for it in items]
    res = {"n": n}
    res["title_len"] = [t[0] for t in titles]
    res["top3"] = sorted(titles, reverse=True)[:3]
    res["first_len"] = [len(first_line(it)) for it in items if first_line(it)]
    res["first_missing"] = n - len(res["first_len"])
    res["field_share"] = {f: sum(present(it.get(f)) for it in items) for f in FIELDS}
    res["flag_share"] = {f: sum(it.get(f) is True for it in items) for f in FLAGS}
    res["sources"] = [len(it["sources"]) for it in items if isinstance(it.get("sources"), list)]
    res["pirs"] = [len(it["pirs"]) for it in items if isinstance(it.get("pirs"), list)]
    return res


def print_agg(label, a, has_sources):
    n = a["n"]
    print(f"### {label}")
    print(f"- 条数：{n}")
    if not n:
        return
    print(f"- 标题字数：{dist(a['title_len'], True)}")
    print("- 最长 3 个标题：")
    for ln, t in a["top3"]:
        print(f"  - {ln} 字：{t}")
    missing = a["first_missing"]
    print(f"- 首行文字字数（points[0] 或 why）：{dist(a['first_len'], False)}"
          + (f"；{missing} 条没有 why/points，未计入" if missing else ""))
    print("- 字段覆盖率：")
    for f in FIELDS:
        print(f"  - {f}：{pct(a['field_share'][f], n)}")
    for f in FLAGS:
        print(f"  - {f}=true：{pct(a['flag_share'][f], n)}")
    if has_sources and a["sources"]:
        print(f"- 每条来源数：{dist(a['sources'], False)}")
    elif has_sources:
        print("- 每条来源数：无 sources 字段")
    else:
        print("- 每条来源数：该来源无 sources 字段（drafts 只存候选 id）")
    if a["pirs"]:
        print(f"- 每条 pirs 数：{dist(a['pirs'], False)}")
    else:
        print("- 每条 pirs 数：无 pirs 字段")
    print()


def main():
    files = {o: sorted((ROOT / "data" / o).glob("*.json")) for o in ORIGINS}
    by_origin = {o: {} for o in ORIGINS}
    bluf_rows = []
    bucket_names = Counter()
    no_bucket_name = 0
    file_count = {o: 0 for o in ORIGINS}

    for origin in ORIGINS:
        for path in files[origin]:
            try:
                d = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as e:
                print(f"跳过 {path}: {e}", file=sys.stderr)
                continue
            if not is_brief(d):
                continue
            file_count[origin] += 1
            bluf_rows.append((origin, path.name, "bluf" in d))
            for sec in SECTIONS:
                for it in d.get(sec) or []:
                    if not isinstance(it, dict):
                        continue
                    by_origin[origin].setdefault(sec, []).append(it)
                    if "bucket_name" in it:
                        bucket_names[str(it["bucket_name"])] += 1
                    else:
                        no_bucket_name += 1

    print(f"扫描根目录：{ROOT}")
    print("识别为日报的文件：" + "，".join(f"{o} {file_count[o]} 个" for o in ORIGINS))
    print()

    for origin in ORIGINS:
        groups = by_origin[origin]
        has_sources = any("sources" in it for items in groups.values() for it in items)
        print(f"## 来源：{origin}")
        print()
        all_items = []
        for sec in SECTIONS:
            items = groups.get(sec, [])
            all_items.extend(items)
            print_agg(f"版块 {sec}", aggregate(items), has_sources)
        print_agg("总体", aggregate(all_items), has_sources)

    print("## bluf（每个文件顶层是否有 bluf）")
    for origin, name, has in bluf_rows:
        print(f"- {origin}/{name}：{'有' if has else '无'}")
    print()

    print("## bucket_name 分布")
    total = sum(bucket_names.values())
    print(f"- 带 bucket_name 的条目：{total} 条")
    for name, cnt in bucket_names.most_common():
        print(f"  - {name}：{cnt}")
    if no_bucket_name:
        print(f"- 不带 bucket_name 的条目：{no_bucket_name} 条（多为 drafts，只有 bucket 英文键）")


if __name__ == "__main__":
    main()
