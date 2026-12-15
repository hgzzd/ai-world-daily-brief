#!/usr/bin/env python3
"""校验模型写的草稿，补上原文链接，生成当天的日报。

  python3 scripts/build_brief.py [日期]      默认今天；读 data/drafts/<日期>.json，写 data/briefs/<日期>.json

草稿里每条只写候选编号（ids），链接、信源名、来源类型都由本脚本从候选清单里填，避免编错链接。
校验不过时打印"错误"并以非 0 退出，改完草稿再跑一次。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (  # noqa: E402
    ARTICLES, BRIEFS, BUCKETS, CANDIDATES, DRAFTS, WEP, apply_assessments, load_json, load_pirs, now,
    read_jsonl, save_json, set_run_status, today,
)

SCORE_KEYS = ("impact", "novelty", "credibility", "durability")
DEEP_HEADINGS = ("来龙去脉", "各方观点", "会影响什么")
CUT_LIST = 20  # 落选清单留几条
_PUNCT = str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'", "—": "-", "–": "-", "…": " ", " ": " "})


def norm(s: str) -> str:
    """核对引句用：统一引号、破折号、空白和大小写。"""
    return re.sub(r"\s+", " ", (s or "").lower().translate(_PUNCT)).strip()


def fail(msg: str) -> None:
    set_run_status("brief", {"ok": False, "errors": [msg]})
    sys.exit("错误：" + msg)


def main():
    date = sys.argv[1] if len(sys.argv) > 1 else today()
    errors: list[str] = []
    warns: list[str] = []
    cand = load_json(CANDIDATES / f"{date}.json")
    draft = load_json(DRAFTS / f"{date}.json")
    if not cand:
        fail(f"没有候选清单 {CANDIDATES / (date + '.json')}")
    if not draft:
        fail(f"没有草稿 {DRAFTS / (date + '.json')}")
    by_id = {c["id"]: c for c in cand["items"]}
    read_rows = read_jsonl(ARTICLES / f"{date}.jsonl")
    read_urls = {r["url"] for r in read_rows}
    read_texts = []  # (网址, 规范化后的正文)
    for r in read_rows:
        f = ARTICLES / r["file"] if r.get("file") else None
        if f and f.is_file():
            read_texts.append((r["url"], norm(f.read_text("utf-8", errors="replace"))))

    def check_quote(raw, where):
        """引句必须能在这条引用的候选（标题、摘要）或今天读过的原文里原样找到。"""
        q = (raw.get("quote") or "").strip().strip('"“”「」『』\'')
        if not q:
            errors.append(f"{where}：缺 quote，要从这条引用的候选或读过的原文里原样摘一句")
            return "", ""
        if not 6 <= len(q) <= 220:
            errors.append(f"{where}：quote {len(q)} 字，要在 6–220 字之间")
        nq = norm(q)
        for cid in raw.get("ids") or []:
            c = by_id.get(cid)
            if c and nq in norm(c["title"] + " " + c["summary"]):
                return q, c["source"]
        for url, t in read_texts:
            if nq in t:
                return q, url
        errors.append(f"{where}：引句「{q[:40]}」在它引用的候选和今天读过的原文里都找不到，要原样摘录，不能改写或翻译")
        return q, ""

    def src_list(ids, where):
        out, seen_links = [], set()
        if not ids:
            errors.append(f"{where}：ids 是空的，至少要引用 1 个候选编号")
        for cid in ids or []:
            c = by_id.get(cid)
            if not c:
                errors.append(f"{where}：候选编号 {cid} 不存在")
                continue
            if c["link"] in seen_links:
                continue
            seen_links.add(c["link"])
            out.append({"source_id": c["source_id"], "name": c["source"], "url": c["link"],
                        "type": c["type"], "lang": c["lang"], "original_title": c["title"],
                        "published": c.get("published")})
            disc = (c.get("extra") or {}).get("discussion")
            if disc and disc != c["link"]:
                out.append({"source_id": c["source_id"], "name": "Hacker News 讨论页", "url": disc,
                            "type": "社媒", "lang": "en", "original_title": None, "published": None})
        return out

    def text(v, where, field, lo, hi, hard):
        s = (v or "").strip()
        if not s:
            errors.append(f"{where}：缺 {field}")
        elif len(s) > hard:
            errors.append(f"{where}：{field} 太长（{len(s)} 字，上限 {hard}）")
        elif len(s) > hi or len(s) < lo:
            warns.append(f"{where}：{field} {len(s)} 字，建议 {lo}–{hi} 字")
        return s

    used: dict[str, str] = {}
    pir_text = {q["id"]: q["q"] for qs in load_pirs().values() for q in qs}

    def pir_list(raw, where):
        out = []
        for q in raw.get("pirs") or []:
            if q in pir_text:
                out.append({"id": q, "q": pir_text[q]})
            else:
                warns.append(f"{where}：关注问题编号 {q} 不存在，已忽略")
        return out

    def build_item(raw, where, new_id, want_section=None):
        b = raw.get("bucket")
        if b not in BUCKETS:
            errors.append(f"{where}：bucket「{b}」不对，只能是 {', '.join(BUCKETS)}")
            b = None
        sec = BUCKETS[b][0] if b else None
        if want_section and sec and sec != want_section:
            errors.append(f"{where}：放在{'AI' if want_section == 'ai' else '世界'}快讯里，但 bucket 是 {b}")
        sc = raw.get("scores") or {}
        if not all(isinstance(sc.get(k), int) and 1 <= sc[k] <= 5 for k in SCORE_KEYS):
            errors.append(f"{where}：scores 要有 {'/'.join(SCORE_KEYS)} 四项，每项 1–5 的整数")
            sc = {k: 0 for k in SCORE_KEYS}
        for cid in raw.get("ids") or []:
            if cid in used and used[cid] != where:
                warns.append(f"{where}：候选 {cid} 也用在了 {used[cid]}，同一件事应该合并")
            used.setdefault(cid, where)
        srcs = src_list(raw.get("ids"), where)
        types = {s["type"] for s in srcs}
        auto_unverified = bool(srcs) and types == {"社媒"}  # 只有社媒来源；传闻类由模型在草稿里标
        quote, quote_from = check_quote(raw, where)
        return {
            "id": new_id, "section": sec, "bucket": b, "bucket_name": BUCKETS[b][1] if b else "",
            "title": text(raw.get("title"), where, "标题", 8, 40, 80),
            "why": text(raw.get("why"), where, "为什么重要", 10, 60, 120),
            "detail": text(raw.get("detail"), where, "详情", 40, 220, 400),
            "unverified": bool(raw.get("unverified")) or auto_unverified,
            "wildcard": bool(raw.get("wildcard")),
            "scores": sc, "score": round(sum(sc.values()) / 4, 2),
            "pirs": pir_list(raw, where),
            "quote": quote, "quote_from": quote_from,
            "sources": srcs,
        }

    heads = [build_item(r, f"要闻{i}", f"h{i}") for i, r in enumerate(draft.get("headlines") or [], 1)]
    ai = [build_item(r, f"AI 第{i}条", f"a{i}", "ai") for i, r in enumerate(draft.get("ai") or [], 1)]
    world = [build_item(r, f"世界第{i}条", f"w{i}", "world") for i, r in enumerate(draft.get("world") or [], 1)]
    allq = heads + ai + world
    if len(heads) != 3:
        errors.append(f"要闻要正好 3 条，现在 {len(heads)} 条")
    if not 17 <= len(allq) <= 23:
        errors.append(f"快讯（含要闻）一共要 17–23 条，现在 {len(allq)} 条")
    n_ai = sum(1 for x in allq if x["section"] == "ai")
    share = n_ai / len(allq) if allq else 0
    if not 0.45 <= share <= 0.75:
        errors.append(f"AI 占比 {share:.0%}，要在 45%–75% 之间（目标 60%）")
    elif not 0.55 <= share <= 0.65:
        warns.append(f"AI 占比 {share:.0%}，目标 60%")
    n_wild = sum(1 for x in allq if x["wildcard"])
    if not 1 <= n_wild <= 3:
        errors.append(f"破圈（wildcard）要 1–3 条，目标 2 条，现在 {n_wild} 条")

    deeps = []
    for i, r in enumerate(draft.get("deep_reads") or [], 1):
        where = f"深读{i}"
        b = r.get("bucket")
        if b not in BUCKETS:
            errors.append(f"{where}：bucket「{b}」不对")
        secs = r.get("sections") or []
        if [s.get("heading") for s in secs] != list(DEEP_HEADINGS):
            errors.append(f"{where}：sections 要正好 3 段，标题依次是 {'、'.join(DEEP_HEADINGS)}")
        for s in secs:
            text(s.get("body"), where, f"「{s.get('heading')}」正文", 150, 900, 2000)
        srcs = src_list(r.get("ids"), where)
        for link in r.get("extra_links") or []:
            url = (link or {}).get("url", "")
            if url not in read_urls:
                errors.append(f"{where}：extra_links 里的 {url} 没用 fetch_article.py 读过，不能引用")
            elif url not in {s["url"] for s in srcs}:
                srcs.append({"source_id": "article", "name": (link.get("name") or url)[:80], "url": url,
                             "type": link.get("type") if link.get("type") in ("一手", "精选", "社媒", "独立分析", "前瞻") else "精选",
                             "lang": "zh" if link.get("lang") == "zh" else "en", "original_title": None, "published": None})
        deeps.append({"id": f"d{i}", "bucket": b, "bucket_name": BUCKETS.get(b, ("", ""))[1],
                      "title": text(r.get("title"), where, "标题", 8, 40, 80),
                      "summary": text(r.get("summary"), where, "摘要", 40, 160, 300),
                      "sections": [{"heading": s.get("heading"), "body": (s.get("body") or "").strip()} for s in secs],
                      "sources": srcs})
    if not 1 <= len(deeps) <= 2:
        errors.append(f"深读要 1–2 篇，现在 {len(deeps)} 篇")

    zh_items = sum(1 for x in allq if any(s["lang"] == "zh" for s in x["sources"]))
    if allq and not 0.15 <= zh_items / len(allq) <= 0.40:
        warns.append(f"带中文来源的条目 {zh_items}/{len(allq)}，目标占 20–30%（质量优先，可以低一点）")

    # 关注问题的判断更新
    titles = {x["id"]: x["title"] for x in allq + deeps}
    ups = []
    for i, a in enumerate(draft.get("assessments") or [], 1):
        where = f"判断{i}"
        pid = a.get("pir")
        if pid not in pir_text:
            errors.append(f"{where}：关注问题编号 {pid} 不存在")
            continue
        if a.get("wep") not in WEP:
            errors.append(f"{where}：wep 只能是 {'、'.join(WEP)} 之一")
        j = text(a.get("judgment"), where, "judgment", 10, 100, 160)
        because = a.get("because") or []
        bad = [x for x in because if x not in titles]
        if bad or not because:
            errors.append(f"{where}：because 要写今天简报里的条目编号（如 h1、a3、w2、d1）"
                          + (f"，{', '.join(map(str, bad))} 不存在" if bad else "，不能为空"))
        ups.append({"pir": pid, "q": pir_text[pid], "judgment": j, "wep": a.get("wep"),
                    "because": [{"date": date, "item_id": x, "title": titles[x]} for x in because if x in titles]})
    if len({u["pir"] for u in ups}) != len(ups):
        errors.append("同一个关注问题的判断写了不止一次，合成一条")
    if len(ups) > 8:
        warns.append(f"今天改了 {len(ups)} 个判断，偏多：只写真被今天的事改变了的")

    for w in warns:
        print("提醒：" + w)
    if errors:
        for e in errors:
            print("错误：" + e)
        set_run_status("brief", {"ok": False, "errors": errors[:6], "warns": len(warns)})
        sys.exit(1)

    # 落选清单和预筛命中率
    used = {cid for key in ("headlines", "ai", "world", "deep_reads")
            for r in draft.get(key) or [] for cid in r.get("ids") or []}
    picked = [by_id[c] for c in used if c in by_id]
    used_clusters = {c.get("cluster") for c in picked if c.get("cluster")}
    rest = [c for c in cand["items"] if c["id"] not in used and c.get("cluster") not in used_clusters]
    cut = [{"id": c["id"], "title": c["title"], "source": c["source"], "url": c["link"], "type": c["type"],
            "lang": c["lang"], "bucket_hint": c["bucket_hint"], "score": c.get("score"),
            "cluster_size": c.get("cluster_size", 1)}
           for c in sorted(rest, key=lambda c: -(c.get("score") or 0))[:CUT_LIST]]
    updates = apply_assessments(ups, date)

    brief = {
        "date": date, "generated_at": now().isoformat(timespec="seconds"),
        "model": draft.get("model") or "",
        "stats": {"candidates": len(cand["items"]), "sources_ok": cand["sources_ok"],
                  "sources_total": cand["sources_total"], "items": len(allq), "ai": n_ai,
                  "world": len(allq) - n_ai, "zh_items": zh_items, "wildcards": n_wild,
                  "pir_items": sum(1 for x in allq if x["pirs"]),
                  "prescreen": {"picked": len(picked), "in_focus": sum(1 for c in picked if c.get("focus")),
                                "cut_enabled": bool((cand.get("prescreen") or {}).get("cut"))}},
        "headlines": heads, "ai": ai, "world": world, "deep_reads": deeps,
        "assessment_updates": updates, "cut": cut,
    }
    save_json(BRIEFS / f"{date}.json", brief)
    set_run_status("brief", {"ok": True, "items": len(allq), "deep_reads": len(deeps), "warns": len(warns)})
    print(f"完成：{BRIEFS / (date + '.json')}，快讯 {len(allq)} 条（AI {n_ai}、世界 {len(allq) - n_ai}、"
          f"破圈 {n_wild}、带中文来源 {zh_items}），深读 {len(deeps)} 篇。网页：http://127.0.0.1:8765/#/d/{date}")


if __name__ == "__main__":
    main()
