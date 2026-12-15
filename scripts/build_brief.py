#!/usr/bin/env python3
"""校验模型写的草稿，补上原文链接，生成当天的日报。

  python3 scripts/build_brief.py [日期]      默认今天；读 data/drafts/<日期>.json，写 data/briefs/<日期>.json

先要有 scripts/pick.py 选好的入选清单（data/drafts/<日期>.picked.json）。草稿里每条只写事件 key 和文字；
候选编号、块、分数、关注问题、破圈都从打分清单带入，链接、信源名、来源类型从候选清单里填，避免编错。
校验不过时打印"错误"并以非 0 退出，改完草稿再跑一次。
"""
from __future__ import annotations

import hashlib
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (  # noqa: E402
    ARTICLES, BRIEFS, BUCKETS, CANDIDATES, CREDIBILITY, DRAFTS, SCORE_DIMS, WEP, apply_assessments,
    load_json, load_pirs, now, read_jsonl, save_json, set_run_status, today,
)

DEEP_HEADINGS = ("来龙去脉", "各方观点", "会影响什么")
CUT_LIST = 15  # 落选清单留几条（评过分的事件）
UNSCORED_LIST = 5  # 再加几条没进打分清单的候选
ROLE_NAME = {"headline": "要闻", "wildcard": "破圈", "regular": "快讯"}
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
    scores_path = DRAFTS / f"{date}.scores.json"
    picked = load_json(DRAFTS / f"{date}.picked.json")
    if not scores_path.is_file() or not picked:
        fail("没有打分清单或入选清单：先写 data/drafts/<日期>.scores.json，再运行 python3 scripts/pick.py")
    if hashlib.sha1(scores_path.read_bytes()).hexdigest() != picked.get("scores_sha"):
        fail("打分清单在运行 pick.py 之后改过了：先重跑 python3 scripts/pick.py，再按它的新清单改草稿")
    events = {e["key"]: e for e in load_json(scores_path, {}).get("events") or []}
    pinfo = picked["events"]
    by_id = {c["id"]: c for c in cand["items"]}
    read_rows = read_jsonl(ARTICLES / f"{date}.jsonl")
    read_urls = {r["url"] for r in read_rows}
    read_texts = []  # (网址, 规范化后的正文)
    for r in read_rows:
        f = ARTICLES / r["file"] if r.get("file") else None
        if f and f.is_file():
            read_texts.append((r["url"], norm(f.read_text("utf-8", errors="replace"))))

    def check_quote(raw, ids, where):
        """引句必须能在这条引用的候选（标题、摘要）或今天读过的原文里原样找到。"""
        q = (raw.get("quote") or "").strip().strip('"“”「」『』\'')
        if not q:
            errors.append(f"{where}：缺 quote，要从这条引用的候选或读过的原文里原样摘一句")
            return "", ""
        if not 6 <= len(q) <= 220:
            errors.append(f"{where}：quote {len(q)} 字，要在 6–220 字之间")
        nq = norm(q)
        for cid in ids:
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

    pir_text = {q["id"]: q["q"] for qs in load_pirs().values() for q in qs}

    def build_item(raw, key, where, new_id):
        ev, pi = events[key], pinfo[key]
        b = ev["bucket"]
        srcs = src_list(ev["ids"], where)
        types = {s["type"] for s in srcs}
        cred = ev["scores"][CREDIBILITY]
        # 未证实：模型标的、可信度只有 2、或者只有社媒来源
        unverified = bool(raw.get("unverified") or ev.get("unverified")) or cred <= 2 or (bool(srcs) and types == {"社媒"})
        quote, quote_from = check_quote(raw, ev["ids"], where)
        return {
            "id": new_id, "event": key, "section": BUCKETS[b][0], "bucket": b, "bucket_name": BUCKETS[b][1],
            "title": text(raw.get("title"), where, "标题", 8, 40, 80),
            "why": text(raw.get("why"), where, "为什么重要", 10, 60, 120),
            "detail": text(raw.get("detail"), where, "详情", 40, 220, 400),
            "unverified": unverified, "wildcard": pi["role"] == "wildcard",
            "scores": ev["scores"], "score": pi["total"],
            "rank": {"role": ROLE_NAME[pi["role"]], "total": pi["total"], "raw": pi["raw"],
                     "feedback": pi["feedback"], "group_name": pi["group_name"], "credibility": cred,
                     "dims": [{"name": n, "score": ev["scores"][d], "weight": pi["weights"][d]}
                              for d, n in SCORE_DIMS.items()]},
            "pirs": [{"id": q, "q": pir_text[q]} for q in ev.get("pirs") or [] if q in pir_text],
            "quote": quote, "quote_from": quote_from,
            "sources": srcs,
        }

    built = {}
    for sec, label, prefix in (("headlines", "要闻", "h"), ("ai", "AI 快讯", "a"), ("world", "世界快讯", "w")):
        want = picked.get(sec) or []
        rows = draft.get(sec) or []
        got = [r.get("event") for r in rows]
        missing = [k for k in want if k not in got]
        extra = [k for k in got if k not in want]
        dup = sorted({k for k in got if got.count(k) > 1})
        if missing or extra or dup:
            errors.append(f"草稿的 {sec} 要和入选清单一致（{', '.join(want)}）："
                          + "；".join(x for x in (missing and "缺 " + ", ".join(missing),
                                                  extra and "多了 " + ", ".join(map(str, extra)),
                                                  dup and "重复 " + ", ".join(dup)) if x))
        by_key = {r.get("event"): r for r in rows}
        built[sec] = [build_item(by_key[k], k, f"{label}{i}（{k}）", f"{prefix}{i}")
                      for i, k in enumerate((k for k in want if k in by_key), 1)]
    heads, ai, world = built["headlines"], built["ai"], built["world"]
    allq = heads + ai + world
    n_ai = len(ai) + sum(1 for x in heads if x["section"] == "ai")
    n_wild = sum(1 for x in allq if x["wildcard"])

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

    # 落选清单：评过分、但没入选的事件，按总分排
    cut = []
    for k in picked.get("not_picked") or []:
        ev, pi = events[k], pinfo[k]
        c = by_id.get(ev["ids"][0]) or {}
        cut.append({"event": k, "title": ev["label"], "bucket_name": BUCKETS[ev["bucket"]][1],
                    "total": pi["total"], "why_not": pi["why_not"], "url": c.get("link"),
                    "source": c.get("source"), "n_sources": len(ev["ids"])})
        if len(cut) >= CUT_LIST:
            break
    # 再补几条连打分清单都没进的候选（按预筛粗分），防止模型在打分前就漏掉大事
    scored_ids = {cid for e in events.values() for cid in e["ids"]}
    rest = sorted((c for c in cand["items"] if c["id"] not in scored_ids), key=lambda c: -(c.get("score") or 0))
    cut += [{"title": c["title"], "source": c["source"], "url": c["link"], "unscored": True,
             "score": c.get("score"), "bucket_hint": c.get("bucket_hint")} for c in rest[:UNSCORED_LIST]]
    # 预筛命中率：选用的候选里，有多少在粗分前 focus_max 条
    used = {cid for x in heads + ai + world for cid in events[x["event"]]["ids"]}
    used |= {cid for r in draft.get("deep_reads") or [] for cid in r.get("ids") or []}
    picked_c = [by_id[c] for c in used if c in by_id]
    updates = apply_assessments(ups, date)

    brief = {
        "date": date, "generated_at": now().isoformat(timespec="seconds"),
        "model": draft.get("model") or "",
        "stats": {"candidates": len(cand["items"]), "sources_ok": cand["sources_ok"],
                  "sources_total": cand["sources_total"], "items": len(allq), "ai": n_ai,
                  "world": len(allq) - n_ai, "wildcards": n_wild, "scored_events": len(events),
                  "pir_items": sum(1 for x in allq if x["pirs"]),
                  "prescreen": {"picked": len(picked_c), "in_focus": sum(1 for c in picked_c if c.get("focus")),
                                "cut_enabled": bool((cand.get("prescreen") or {}).get("cut"))}},
        "headlines": heads, "ai": ai, "world": world, "deep_reads": deeps,
        "assessment_updates": updates, "cut": cut,
    }
    save_json(BRIEFS / f"{date}.json", brief)
    set_run_status("brief", {"ok": True, "items": len(allq), "deep_reads": len(deeps), "warns": len(warns)})
    print(f"完成：{BRIEFS / (date + '.json')}，快讯 {len(allq)} 条（AI {n_ai}、世界 {len(allq) - n_ai}、"
          f"破圈 {n_wild}），深读 {len(deeps)} 篇。网页：http://127.0.0.1:8765/#/d/{date}")


if __name__ == "__main__":
    main()
