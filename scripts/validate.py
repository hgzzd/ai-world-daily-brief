#!/usr/bin/env python3
"""外部验证和信源健康，给周报用。只用 Python 标准库。

  python3 scripts/validate.py --week 2026-W51     打印这一周的检查结果（context.py --weekly 也会调用）

- 漏报检查：拿维基百科"时事"门户（人工整理的每日世界大事）对照这一周的简报和候选。
  按标题用词粗配，只是提示；哪些算真漏报，由写周报的模型判断。
- 官方发布漏报：AI 一手信源（实验室官方博客、更新日志等）这一周的候选里，没进任何一期简报的。
- 预筛命中率：简报选用的候选里，有多少落在粗分前 150 条里（决定要不要打开预筛裁剪）。
- 信源健康：这一周每个信源抓了几次、失败几次、出了几条新内容。
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (  # noqa: E402
    BRIEFS, BUCKETS, CANDIDATES, MARKS, POOL, SOURCE_HISTORY, SOURCES, VALIDATION, load_json, read_jsonl, save_json,
    today,
)
from prescreen import title_tokens  # noqa: E402

WIKI_API = ("https://en.wikipedia.org/w/api.php?action=parse&format=json&formatversion=2"
            "&prop=wikitext&page=")
SKIP_CATEGORIES = {"sports"}


def clean_wiki(s: str) -> str:
    s = re.sub(r"(?s)<ref[^>]*>.*?</ref>|<ref[^>]*/>|<!--.*?-->", "", s)
    for _ in range(3):
        s = re.sub(r"\{\{[^{}]*\}\}", "", s)
    s = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]+)\]\]", r"\1", s)
    s = re.sub(r"\(\s*\[https?://[^\]]*\]\s*\)", "", s)  # 句末的（[链接 媒体名]）
    s = re.sub(r"\[https?://\S+\s*([^\]]*)\]", "", s)
    s = re.sub(r"'{2,}|<[^>]+>", "", s)
    return re.sub(r"\s+", " ", s).strip(" ;:")


def parse_current_events(wikitext: str) -> list[dict]:
    """维基百科时事页：'''分类''' 下面是 * 话题 / ** 事件。只取最底层的条目，前面接上话题。"""
    rows, cat = [], ""
    for line in wikitext.splitlines():
        line = line.rstrip()
        m = re.match(r"^'''(.+?)'''\s*$", line) or re.match(r"^;\s*(.+)$", line)
        if m:
            cat = clean_wiki(m.group(1))
            continue
        m = re.match(r"^(\*+)\s*(.*)$", line)
        if m and cat:
            rows.append((len(m.group(1)), clean_wiki(m.group(2)), cat))
    out, stack = [], []
    for i, (depth, txt, cat) in enumerate(rows):
        stack = stack[: depth - 1] + [txt]
        is_leaf = i + 1 >= len(rows) or rows[i + 1][0] <= depth
        if is_leaf and len(txt) > 25 and cat.lower() not in SKIP_CATEGORIES:
            out.append({"category": cat, "text": " / ".join(x for x in stack if x)})
    return out


def wiki_events(day: dt.date) -> list[dict]:
    """某一天的维基百科时事条目。过去的日子缓存到 data/validation/，不重复抓。"""
    from fetch import get  # 延迟导入：fetch.py 体积大，只有要联网时才用
    f = VALIDATION / f"wiki-{day.isoformat()}.json"
    if f.exists():
        return load_json(f, [])
    page = f"Portal:Current_events/{day.year}_{day.strftime('%B')}_{day.day}"
    data = json.loads(get(WIKI_API + urllib.parse.quote(page), timeout=25))
    events = parse_current_events((data.get("parse") or {}).get("wikitext") or "")
    if day.isoformat() < today():
        save_json(f, events)
    return events


def _match(tokens: set[str], titles: list[tuple[set[str], str]]) -> str | None:
    best, best_title = 0.0, None
    for tt, title in titles:
        if len(tt) < 3:
            continue
        inter = len(tokens & tt)
        if inter >= 3 and inter / len(tt) > best:
            best, best_title = inter / len(tt), title
    return best_title if best >= 0.5 else None


def week_data(a: dt.date, z: dt.date):
    briefs = {p.stem: load_json(p, {}) for p in BRIEFS.glob("*.json") if a.isoformat() <= p.stem <= z.isoformat()}
    cands = {p.stem: load_json(p, {}) for p in CANDIDATES.glob("*.json") if a.isoformat() <= p.stem <= z.isoformat()}
    return briefs, cands


def brief_items(b: dict):
    for key in ("headlines", "ai", "world", "deep_reads"):
        yield from b.get(key) or []


def check_week(a: dt.date, z: dt.date, fetch_wiki: bool = True) -> dict:
    briefs, cands = week_data(a, z)
    used_urls = {s["url"] for b in briefs.values() for it in brief_items(b) for s in it.get("sources", [])}
    brief_titles = [(title_tokens(s.get("original_title") or ""), it["title"])
                    for b in briefs.values() for it in brief_items(b) for s in it.get("sources", [])
                    if s.get("original_title")]
    all_c = [(d, c) for d, cd in sorted(cands.items()) for c in cd.get("items", [])]
    cand_titles = [(title_tokens(c["title"]), c["title"]) for _, c in all_c if not c.get("title_only")]
    # 抓到了、但模型只看到标题，或者只在白天收集到、没进候选
    dim_titles = [(title_tokens(c["title"]), c["title"]) for _, c in all_c if c.get("title_only")]
    dim_titles += [(title_tokens(r["title"]), r["title"]) for f in POOL.glob("*.jsonl")
                   if a.isoformat() <= f.stem <= z.isoformat() for r in read_jsonl(f)]

    # 1) 维基百科时事对照
    wiki = {"days": [], "events": 0, "in_brief": 0, "in_candidates": 0, "title_only": 0, "not_in_candidates": 0, "error": ""}
    if fetch_wiki:
        day = a
        while day <= z and day.isoformat() < today():
            try:
                evs = wiki_events(day)
            except Exception as e:  # noqa: BLE001
                wiki["error"] = f"{type(e).__name__}: {str(e)[:120]}"
                break
            rows = []
            for ev in evs:
                tk = title_tokens(ev["text"])
                hit = _match(tk, brief_titles)
                if hit:
                    wiki["in_brief"] += 1
                    continue
                cand_hit = _match(tk, cand_titles)
                dim_hit = None if cand_hit else _match(tk, dim_titles)
                wiki["in_candidates" if cand_hit else "title_only" if dim_hit else "not_in_candidates"] += 1
                rows.append(dict(ev, candidate=cand_hit, title_only=dim_hit))
            wiki["events"] += len(evs)
            wiki["days"].append({"date": day.isoformat(), "missed": rows})
            day += dt.timedelta(days=1)

    # 2) AI 官方发布没进简报的
    official = {s["id"] for s in (load_json(SOURCES, {}) or {}).get("sources", [])
                if s.get("type") == "一手" and str(s.get("bucket", "")).startswith("ai_")}
    official_missed = [{"date": d, "source": c["source"], "title": c["title"], "url": c["link"]}
                       for d, cd in sorted(cands.items()) for c in cd.get("items", [])
                       if c["source_id"] in official and c["link"] not in used_urls
                       and "有更新" not in c["title"]]

    # AIHOT 选了、简报没有的：按链接和中文标题粗配
    zh_titles = [(title_tokens(it["title"]), it["title"]) for b in briefs.values() for it in brief_items(b)]
    picks = {c["link"]: (d, c) for d, c in all_c if c["source_id"] == "aihot" or (c.get("extra") or {}).get("aihot_url")}
    missed = [{"date": d, "source": c["source"], "title": c["title"], "url": u} for u, (d, c) in picks.items()
              if u not in used_urls and not _match(title_tokens(c["title"]), zh_titles + brief_titles)]
    aihot = {"seen": len(picks), "in_brief": len(picks) - len(missed), "missed": missed}

    # 各块点开率：打开过快速查看、原文或来源的都算
    marks = (load_json(MARKS, {}) or {}).get("read") or {}
    rate: dict[str, list[int]] = {}
    for d, b in briefs.items():
        for key in ("headlines", "ai", "world"):
            for it in b.get(key) or []:
                n = rate.setdefault(it.get("bucket") or "", [0, 0])
                n[0] += it["id"] in (marks.get(d) or [])
                n[1] += 1
    read_rate = [{"bucket": k, "name": BUCKETS[k][1], "section": BUCKETS[k][0], "read": rate[k][0], "total": rate[k][1]}
                 for k in BUCKETS if k in rate]

    # 3) 预筛命中率
    picked = sum((b.get("stats") or {}).get("prescreen", {}).get("picked", 0) for b in briefs.values())
    in_focus = sum((b.get("stats") or {}).get("prescreen", {}).get("in_focus", 0) for b in briefs.values())

    # 4) 信源健康
    hist: dict[str, dict] = {}
    for r in read_jsonl(SOURCE_HISTORY):
        if a.isoformat() <= r.get("date", "") <= z.isoformat():
            h = hist.setdefault(r["id"], {"runs": 0, "fails": 0, "items": 0, "error": ""})
            h["runs"] += 1
            h["items"] += r.get("items", 0)
            if not r.get("ok"):
                h["fails"] += 1
                h["error"] = r.get("error", "")
    names = {s["id"]: s["name"] for s in (load_json(SOURCES, {}) or {}).get("sources", [])}
    broken = [{"id": k, "name": names.get(k, k), **v} for k, v in hist.items() if v["fails"] >= max(2, v["runs"] / 2)]
    silent = [{"id": k, "name": names.get(k, k), **v} for k, v in hist.items()
              if v["runs"] >= 3 and v["items"] == 0 and v["fails"] == 0]
    return {"wiki": wiki, "official_missed": official_missed, "aihot": aihot, "read_rate": read_rate,
            "prescreen": {"picked": picked, "in_focus": in_focus},
            "source_health": {"sources": len(hist), "broken": broken, "silent": silent}}


def report_lines(r: dict, max_events: int = 80) -> list[str]:
    w = r["wiki"]
    out = ["", "## 漏报检查：对照维基百科时事门户",
           f"维基百科这一周记了 {w['events']} 件大事（不含体育）：按标题粗配，简报里有 {w['in_brief']} 件；"
           f"候选里有但没选 {w['in_candidates']} 件；抓到了但没列全文 {w['title_only']} 件；"
           f"哪里都没有 {w['not_in_candidates']} 件。粗配会有错，以你的判断为准。"]
    if w["error"]:
        out.append(f"（维基百科没抓全：{w['error']}）")
    n = 0
    for d in w["days"]:
        if not d["missed"]:
            continue
        out.append(f"### {d['date']}")
        for ev in d["missed"]:
            if n >= max_events:
                break
            tag = (f"候选里有：{ev['candidate'][:60]}" if ev.get("candidate")
                   else f"抓到了但没列全文：{ev['title_only'][:60]}" if ev.get("title_only") else "哪里都没有")
            out.append(f"- [{ev['category']}] {ev['text'][:220]}（{tag}）")
            n += 1
    om = r["official_missed"]
    out += ["", f"## AI 官方发布没进简报的（{len(om)} 条）"]
    out += [f"- {x['date']} {x['source']}：{x['title'][:100]}" for x in om[:40]] or ["（没有）"]
    h = r["aihot"]
    out += ["", f"## AIHOT 选了、简报没有的（它选的 {h['seen']} 条里，简报有 {h['in_brief']} 条）"]
    out += [f"- {x['date']} {x['source']}：{x['title'][:100]}" for x in h["missed"][:40]] or ["（没有）"]
    out += ["", "## 各块点开率（这一周；怎么调看前面的比例建议）"]
    out += [f"- {x['name']}：{x['total']} 条里点开 {x['read']} 条" for x in r["read_rate"]] or ["（没有数据）"]
    p = r["prescreen"]
    rate = f"{p['in_focus']}/{p['picked']}（{p['in_focus'] * 100 // p['picked']}%）" if p["picked"] else "还没有数据"
    out += ["", "## 预筛命中率", f"简报选用的候选里，落在粗分前 150 条的：{rate}。"]
    h = r["source_health"]
    out += ["", f"## 信源健康（这一周有记录的 {h['sources']} 个信源）"]
    out += [f"- 经常抓不到：{x['name']}（{x['runs']} 次里失败 {x['fails']} 次；{x['error'][:80]}）" for x in h["broken"]] \
        or ["- 没有经常抓不到的信源"]
    out.append(f"- 整周没有新内容的：{len(h['silent'])} 个" + (
        "（" + "、".join(x["name"] for x in h["silent"][:30]) + "）" if h["silent"] else ""))
    return out


if __name__ == "__main__":
    from context import week_range  # noqa: E402
    ap = argparse.ArgumentParser()
    ap.add_argument("--week", required=True)
    ap.add_argument("--no-wiki", action="store_true")
    args = ap.parse_args()
    a, z = week_range(args.week)
    print("\n".join(report_lines(check_week(a, z, not args.no_wiki))))
