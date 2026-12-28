#!/usr/bin/env python3
"""校验周报草稿，按反馈调整比例，生成周报。

  python3 scripts/build_weekly.py 2026-W51        读 data/drafts/weekly-2026-W51.json，写 data/weekly/2026-W51.json
  python3 scripts/build_weekly.py --revert        撤回最近一次比例调整（恢复调整前的比例）

比例规则：每个板块内各块加起来 100；每块不低于 5%；每周每块最多变 5 个百分点。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (  # noqa: E402
    BRIEFS, BUCKETS, DRAFTS, WEEKLY, WEIGHTS, WEIGHTS_HISTORY, WEP,
    append_jsonl, apply_assessments, load_json, load_pirs, now, read_jsonl, save_json, today,
)
from context import latest_votes, week_range  # noqa: E402
import validate  # noqa: E402

VERDICTS = ("选漏了", "抓到了但没列全文", "信源没覆盖")


def revert():
    hist = [h for h in read_jsonl(WEIGHTS_HISTORY) if h.get("action") == "adjust"]
    reverted = {h.get("reverts") for h in read_jsonl(WEIGHTS_HISTORY) if h.get("action") == "revert"}
    todo = [h for h in hist if h["at"] not in reverted]
    if not todo:
        sys.exit("没有可以撤回的调整")
    h = todo[-1]
    w = load_json(WEIGHTS, {})
    w["buckets"] = h["old"]
    w["updated_at"] = now().date().isoformat()
    w["updated_by"] = f"撤回 {h['week']} 的调整"
    save_json(WEIGHTS, w)
    append_jsonl(WEIGHTS_HISTORY, {"at": now().isoformat(timespec="seconds"), "action": "revert",
                                   "reverts": h["at"], "week": h["week"]})
    print(f"已撤回 {h['week']} 的比例调整。")


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "--revert":
        return revert()
    if len(sys.argv) < 2:
        sys.exit("用法：build_weekly.py 2026-W51")
    week = sys.argv[1]
    a, z = week_range(week)
    draft = load_json(DRAFTS / f"weekly-{week}.json")
    if not draft:
        sys.exit(f"错误：没有草稿 {DRAFTS / ('weekly-' + week + '.json')}")
    errors, warns = [], []

    briefs = {p.stem: load_json(p, {}) for p in BRIEFS.glob("*.json") if a.isoformat() <= p.stem <= z.isoformat()}
    if not briefs:
        sys.exit(f"{week} 这一周没有日报，不出周报。")

    def title_of(date, item_id):
        b = briefs.get(date) or {}
        for k in ("headlines", "ai", "world", "deep_reads"):
            for it in b.get(k) or []:
                if it.get("id") == item_id:
                    return it.get("title")
        return None

    trends = []
    for i, t in enumerate(draft.get("trends") or [], 1):
        refs = []
        for r in t.get("refs") or []:
            tt = title_of(r.get("date"), r.get("item_id"))
            if not tt:
                errors.append(f"趋势{i}：引用的 {r.get('date')} {r.get('item_id')} 不存在")
            else:
                refs.append({"date": r["date"], "item_id": r["item_id"], "title": tt})
        if not (t.get("title") and t.get("body")):
            errors.append(f"趋势{i}：要有 title 和 body")
        trends.append({"title": (t.get("title") or "").strip(), "body": (t.get("body") or "").strip(), "refs": refs})
    if briefs and not 3 <= len(trends) <= 5:
        errors.append(f"趋势要 3–5 个，现在 {len(trends)} 个")

    w = load_json(WEIGHTS, {})
    old = dict(w["buckets"])
    new = dict(old)
    new.update({k: v for k, v in (draft.get("weights") or {}).items() if k in BUCKETS})
    for k in (draft.get("weights") or {}):
        if k not in BUCKETS:
            errors.append(f"weights 里的 {k} 不是有效的领域")
    for k, v in new.items():
        if not isinstance(v, int) or v < 5:
            errors.append(f"{k} 的比例 {v} 不对：要是不低于 5 的整数")
        elif abs(v - old[k]) > 5:
            errors.append(f"{k} 从 {old[k]} 变到 {v}，一周最多变 5 个百分点")
    for sec in ("ai", "world"):
        tot = sum(v for k, v in new.items() if BUCKETS[k][0] == sec and isinstance(v, int))
        if tot != 100:
            errors.append(f"{'AI' if sec == 'ai' else '世界'}板块各块加起来是 {tot}，要正好 100")
    # 复核判断
    pir_text = {q["id"]: q["q"] for qs in load_pirs().values() for q in qs}
    ups = []
    for i, x in enumerate(draft.get("assessments") or [], 1):
        where = f"判断{i}"
        if x.get("pir") not in pir_text:
            errors.append(f"{where}：关注问题编号 {x.get('pir')} 不存在")
            continue
        if x.get("wep") not in WEP:
            errors.append(f"{where}：wep 只能是 {'、'.join(WEP)} 之一")
        j = (x.get("judgment") or "").strip()
        if not 10 <= len(j) <= 160:
            errors.append(f"{where}：judgment {len(j)} 字，要在 10–160 字之间")
        because = []
        for r in x.get("because") or []:
            tt = title_of((r or {}).get("date"), (r or {}).get("item_id"))
            if not tt:
                errors.append(f"{where}：because 引用的 {r} 不存在")
            else:
                because.append({"date": r["date"], "item_id": r["item_id"], "title": tt})
        if not because:
            errors.append(f"{where}：because 不能为空")
        ups.append({"pir": x["pir"], "q": pir_text[x["pir"]], "judgment": j, "wep": x.get("wep"), "because": because})

    # 漏报复盘
    misses = []
    for i, m in enumerate(draft.get("misses") or [], 1):
        if m.get("verdict") not in VERDICTS:
            errors.append(f"漏报{i}：verdict 只能是 {'、'.join(VERDICTS)}")
        if not (m.get("event") or "").strip():
            errors.append(f"漏报{i}：缺 event")
        misses.append({"date": str(m.get("date", ""))[:10], "event": (m.get("event") or "").strip()[:200],
                       "verdict": m.get("verdict"), "fix": (m.get("fix") or "").strip()[:60]})
    if len(misses) > 8:
        errors.append(f"漏报最多写 8 件，现在 {len(misses)} 件")

    for x in warns:
        print("提醒：" + x)
    if errors:
        for e in errors:
            print("错误：" + e)
        sys.exit(1)

    reasons = draft.get("reasons") or {}
    changes = [{"bucket": k, "bucket_name": BUCKETS[k][1], "section": BUCKETS[k][0], "old": old[k], "new": new[k],
                "reason": str(reasons.get(k, ""))[:120]} for k in BUCKETS if new[k] != old[k]]
    if changes:
        w["buckets"] = new
        w["updated_at"] = now().date().isoformat()
        w["updated_by"] = f"{week} 周报"
        save_json(WEIGHTS, w)
        append_jsonl(WEIGHTS_HISTORY, {"at": now().isoformat(timespec="seconds"), "action": "adjust",
                                       "week": week, "old": old, "new": new, "reasons": reasons})
    votes = latest_votes(a.isoformat(), z.isoformat())
    updates = apply_assessments(ups, f"{today()}（周报）")
    check = validate.check_week(a, z)
    w_ = check["wiki"]
    out = {"week": week, "range": [a.isoformat(), z.isoformat()],
           "assessment_updates": updates, "misses": misses,
           "validation": {"wiki": {k: w_[k] for k in ("events", "in_brief", "in_candidates", "title_only", "not_in_candidates", "error")},
                          "official_missed": len(check["official_missed"]), "prescreen": check["prescreen"],
                          "aihot": {k: check["aihot"][k] for k in ("seen", "in_brief")}},
           "read_rate": check["read_rate"],
           "source_health": check["source_health"],
           "generated_at": now().isoformat(timespec="seconds"), "model": draft.get("model") or "",
           "summary": (draft.get("summary") or "").strip(), "trends": trends, "changes": changes,
           "feedback_stats": {"up": sum(r["vote"] == "up" for r in votes),
                              "down": sum(r["vote"] == "down" for r in votes)}}
    save_json(WEEKLY / f"{week}.json", out)
    print(f"完成：{WEEKLY / (week + '.json')}，趋势 {len(trends)} 个，比例调整 {len(changes)} 处。"
          f"网页：http://127.0.0.1:8765/#/w/{week}")


if __name__ == "__main__":
    main()
