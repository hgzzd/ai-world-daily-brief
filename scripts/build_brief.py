#!/usr/bin/env python3
"""校验模型写的草稿，补上原文链接，生成当天的日报。

  python3 scripts/build_brief.py [日期]      默认今天；读 data/drafts/<日期>.json，写 data/briefs/<日期>.json

先要有 scripts/pick.py 选好的入选清单（data/drafts/<日期>.picked.json）。草稿里每条只写事件 key、卡片类型和内容；
候选编号、块、分数、关注问题、破圈从打分清单带入，链接、信源名、来源类型从候选清单里填，
原文的阅读时长、是否付费从 fetch_article.py 的记录里填，避免编错。
数字块的 evidence 和引句都要能在候选或读过的原文里逐字找到。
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

KINDS = {"release": "产品发布", "research": "研究", "data": "数据", "policy": "政策规则",
         "event": "事件", "opinion": "观点长文", "market": "预测市场"}
FLUFF = ("值得关注", "有待观察", "意义重大", "引发关注", "影响深远", "不容忽视", "拭目以待", "备受关注",
         "具有重要意义", "令人瞩目")
ORIGINAL_LABEL = {"一手": "一手来源", "独立分析": "分析长文", "精选": "新闻报道", "社媒": "帖子", "前瞻": "预测市场"}
ORIGINAL_KINDS = ("官方发布", "新闻报道", "分析长文", "论文", "法规原文", "数据发布", "帖子")  # 模型可以用 original_kind 指定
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

    read_info = {}  # 网址 → fetch_article.py 记下的阅读时长、语言、是否付费、是否抓全
    for r in read_rows:
        info = dict(r)
        if "minutes" not in info:  # 旧记录没有阅读时长，按字数粗估
            info.update(minutes=max(1, round(r.get("chars", 0) / 1300)), partial=r.get("chars", 0) < 800,
                        paywall=False, lang="en")
        read_info[r["url"]] = info

    def find_text(s, ids):
        """s 能在这些候选（标题、摘要）或今天读过的原文里原样找到，就返回出处，否则返回空串。"""
        ns = norm(s)
        for cid in ids:
            c = by_id.get(cid)
            ex = (c or {}).get("extra") or {}
            # AIHOT 的标题和摘要是模型写的，不是原话，只认它带的原标题
            if c and ns in norm(ex.get("original_title", "") if ex.get("ai_text") else c["title"] + " " + c["summary"]):
                return c["source"]
        for url, t in read_texts:
            if ns in t:
                return url
        return ""

    def check_quote(raw, ids, where):
        """引句必须能在这条引用的候选（标题、摘要）或今天读过的原文里原样找到。"""
        q = (raw.get("quote") or "").strip().strip('"“”「」『』\'')
        if not q:
            errors.append(f"{where}：缺 quote，要从这条引用的候选或读过的原文里原样摘一句")
            return "", ""
        if not 6 <= len(q) <= 220:
            errors.append(f"{where}：quote {len(q)} 字，要在 6–220 字之间")
        found = find_text(q, ids)
        if not found:
            errors.append(f"{where}：引句「{q[:40]}」在它引用的候选和今天读过的原文里都找不到，要原样摘录，不能改写或翻译")
        return q, found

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
            url = ex_["original_url"] if (ex_ := c.get("extra") or {}).get("direct") else c["link"]
            out.append({"source_id": c["source_id"], "name": c["source"], "url": url,
                        "type": c["type"], "lang": c["lang"],
                        "original_title": (c.get("extra") or {}).get("original_title") or c["title"],
                        "published": c.get("published")})
            disc = (c.get("extra") or {}).get("discussion")
            if disc and disc != c["link"]:
                out.append({"source_id": c["source_id"], "name": "Hacker News 讨论页", "url": disc,
                            "type": "社媒", "lang": "en", "original_title": None, "published": None})
        return out

    def text(v, where, field, lo, hi, hard):
        s = (v or "").strip() if isinstance(v, str) else ""
        if not s:
            errors.append(f"{where}：缺 {field}")
        elif len(s) > hard:
            errors.append(f"{where}：{field} 太长（{len(s)} 字，上限 {hard}）")
        elif len(s) > hi or len(s) < lo:
            warns.append(f"{where}：{field} {len(s)} 字，建议 {lo}–{hi} 字")
        for w in FLUFF:
            if w in s:
                errors.append(f"{where}：{field}里有空话「{w}」，换成具体的事实或数字")
        return s

    def text_list(v, where, field, lo_n, hi_n, hard):
        items = v if isinstance(v, list) else []
        if not lo_n <= len(items) <= hi_n:
            errors.append(f"{where}：{field} 要 {lo_n}–{hi_n} 条，现在 {len(items)} 条")
        return [text(x, where, f"{field}第{i}条", 6, 60, hard) for i, x in enumerate(items[:hi_n], 1)]

    def source_of(url, ids):
        """原文网址对应的候选（链接相同，或汇总信源里带的原文链接相同）。"""
        for cid in ids:
            c = by_id.get(cid) or {}
            if url and url in (c.get("link"), (c.get("extra") or {}).get("original_url")):
                return c
        return None

    def original_info(url, ids, where, kind_override=None):
        """原文行：类型、语言、阅读时长、是否付费、是否抓全。没读过原文返回 None。"""
        if not url:
            return None
        info = read_info.get(url)
        if not info:
            errors.append(f"{where}：read_url {url} 没用 fetch_article.py 读过，不能当原文")
            return None
        c = source_of(url, ids)
        host = url.split("/")[2] if "//" in url else ""
        via_aggregator = bool(c) and c.get("link") != url and not (c.get("extra") or {}).get("direct")  # 原文链接是从 Techmeme 这类汇总里取出来的
        if kind_override:
            if kind_override not in ORIGINAL_KINDS:
                errors.append(f"{where}：original_kind 只能是 {'、'.join(ORIGINAL_KINDS)}")
            label = kind_override
        elif "federalregister.gov" in host:
            label = "法规原文"
        elif any(h in host for h in ("arxiv.org", "openreview.net")) or "huggingface.co/papers" in url:
            label = "论文"
        elif via_aggregator:
            label = "原文"
        else:
            label = ORIGINAL_LABEL.get((c or {}).get("type"), "原文")
        source = (c or {}).get("source") or host
        if via_aggregator:  # Techmeme 标题末尾括号里是出处，如 "…(Anthropic)"
            m = re.search(r"\(([^()]{2,40})\)\s*$", c.get("title") or "")
            source = m.group(1) if m else host.removeprefix("www.")
        return {"url": url, "label": label, "lang": info.get("lang", "en"), "minutes": info.get("minutes", 1),
                "paywall": bool(info.get("paywall")), "partial": bool(info.get("partial")), "source": source}

    def market_metrics(ids, where):
        for cid in ids:
            c = by_id.get(cid) or {}
            ex = c.get("extra") or {}
            if "prob" in ex and "change_24h" in ex:
                p1, ch = ex["prob"] * 100, ex["change_24h"] * 100
                vol = ex.get("volume_24h") or 0
                return [{"label": "市场认为的概率", "value": f"{p1 - ch:.0f}% → {p1:.0f}%"},
                        {"label": "一天变化", "value": f"{ch:+.0f} 点"},
                        {"label": "24 小时成交", "value": f"{vol / 10000:.0f} 万美元" if vol < 1e8 else f"{vol / 1e8:.1f} 亿美元",
                         "note": "偏少，信号弱" if vol < 300000 else ""}]
        errors.append(f"{where}：预测市场卡片要引用 Polymarket 的候选")
        return []

    def metric_list(raw, ids, where):
        out = []
        ms = raw.get("metrics") or []
        if not isinstance(ms, list) or len(ms) > 3:
            errors.append(f"{where}：metrics 最多 3 个")
            ms = ms[:3] if isinstance(ms, list) else []
        for i, m in enumerate(ms, 1):
            w = f"{where} 数字块{i}"
            label = text(m.get("label"), w, "label", 2, 14, 20)
            value = text(m.get("value"), w, "value", 1, 18, 24)
            note_ = (m.get("note") or "").strip()
            if len(note_) > 24:
                errors.append(f"{w}：note 太长（{len(note_)} 字，上限 24）")
            ev_ = (m.get("evidence") or "").strip()
            if not ev_:
                errors.append(f"{w}：缺 evidence，要从原文或候选里原样摘一小段，证明这个数字有出处")
            elif not find_text(ev_, ids):
                errors.append(f"{w}：evidence「{ev_[:40]}」在候选和读过的原文里都找不到，要原样摘录")
            out.append({"label": label, "value": value, "note": note_})
        return out

    pir_text = {q["id"]: q["q"] for qs in load_pirs().values() for q in qs}

    def build_item(raw, key, where, new_id):
        ev, pi = events[key], pinfo[key]
        b = ev["bucket"]
        ids = ev["ids"]
        srcs = src_list(ids, where)
        types = {s["type"] for s in srcs}
        cred = ev["scores"][CREDIBILITY]
        # 未证实：模型标的、可信度只有 2、或者只有社媒来源
        unverified = bool(raw.get("unverified") or ev.get("unverified")) or cred <= 2 or (bool(srcs) and types == {"社媒"})
        quote, quote_from = check_quote(raw, ids, where)
        kind = raw.get("kind")
        if kind not in KINDS:
            errors.append(f"{where}：kind 只能是 {', '.join(KINDS)}")
            kind = "event"
        points = text_list(raw.get("points"), where, "points", 2 if kind == "opinion" else (0 if kind == "market" else 1), 3, 90)
        metrics = market_metrics(ids, where) if kind == "market" else metric_list(raw, ids, where)
        if kind == "data" and not metrics:
            errors.append(f"{where}：数据卡片至少要 1 个数字块")
        author = ""
        if kind == "opinion":
            author = text(raw.get("author"), where, "author（作者是谁）", 4, 30, 40)
        orig = original_info((raw.get("read_url") or "").strip(), ids, where, raw.get("original_kind"))
        more = (raw.get("more") or "").strip()
        if more:
            if not orig or orig["partial"]:
                warns.append(f"{where}：没读到完整原文，more（原文里还有）已去掉")
                more = ""
            else:
                more = text(more, where, "more", 6, 40, 60)
        c0 = (orig and source_of(orig["url"], ids)) or by_id.get(ids[0]) or {}
        return {
            "id": new_id, "event": key, "section": BUCKETS[b][0], "bucket": b, "bucket_name": BUCKETS[b][1],
            "kind": kind, "kind_name": KINDS[kind],
            "title": text(raw.get("title"), where, "标题", 8, 40, 80),
            "original_title": c0.get("title") if c0.get("lang") == "en" else None,
            "points": points, "metrics": metrics, "author": author, "more": more, "original": orig,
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

    bluf = text_list(draft.get("bluf"), "今天的结论", "bluf", 2, 3, 70)

    # 导读：挑 1–2 篇最值得读的原文，告诉用户读什么、读哪部分
    deeps = []
    for i, r in enumerate(draft.get("deep_reads") or [], 1):
        where = f"导读{i}"
        b = r.get("bucket")
        if b not in BUCKETS:
            errors.append(f"{where}：bucket「{b}」不对")
            b = None
        url = (r.get("url") or "").strip()
        ids = r.get("ids") or []
        orig = original_info(url, ids, where, r.get("original_kind")) if url else None
        if not url:
            errors.append(f"{where}：缺 url（要导读的那篇原文，必须用 fetch_article.py 读过）")
        elif orig and orig["partial"]:
            errors.append(f"{where}：{url} 只抓到开头，换一篇读到全文的")
        deeps.append({"id": f"d{i}", "format": "guide", "bucket": b, "bucket_name": BUCKETS.get(b, ("", ""))[1],
                      "title": text(r.get("title"), where, "标题", 8, 40, 80),
                      "conclusion": text(r.get("conclusion"), where, "conclusion（一句结论）", 10, 70, 110),
                      "points": text_list(r.get("points"), where, "points（核心论点）", 3, 5, 110),
                      "best_part": text(r.get("best_part"), where, "best_part（原文最值得看的部分）", 8, 60, 90),
                      "original": orig, "sources": src_list(ids, where) if ids else []})
    if not 1 <= len(deeps) <= 2:
        errors.append(f"导读要 1–2 篇，现在 {len(deeps)} 篇")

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
                  "read_items": sum(1 for x in allq if x["original"] and not x["original"]["partial"]),
                  "prescreen": {"picked": len(picked_c), "in_focus": sum(1 for c in picked_c if c.get("focus")),
                                "cut_enabled": bool((cand.get("prescreen") or {}).get("cut"))}},
        "bluf": bluf, "headlines": heads, "ai": ai, "world": world, "deep_reads": deeps,
        "assessment_updates": updates, "cut": cut,
    }
    save_json(BRIEFS / f"{date}.json", brief)
    set_run_status("brief", {"ok": True, "items": len(allq), "deep_reads": len(deeps), "warns": len(warns)})
    print(f"完成：{BRIEFS / (date + '.json')}，快讯 {len(allq)} 条（AI {n_ai}、世界 {len(allq) - n_ai}、"
          f"破圈 {n_wild}；读到原文 {sum(1 for x in allq if x['original'] and not x['original']['partial'])} 条），导读 {len(deeps)} 篇。网页：http://127.0.0.1:8765/#/d/{date}")


if __name__ == "__main__":
    main()
