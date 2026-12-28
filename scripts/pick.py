#!/usr/bin/env python3
"""按模型的打分清单，选出当天的要闻、快讯和破圈。

  python3 scripts/pick.py [日期]     读 data/drafts/<日期>.scores.json，写 data/drafts/<日期>.picked.json

模型只管给事件打分，谁进简报由本脚本按 config/weights.json 的 selection 段决定：
- 总分：按事件所在领域组的权重，把 6 项分加权（满分 5），再加 feedback_step × feedback。
  打两次分时，只有一次提到的事件（solo）扣 solo_penalty。
  同分依次比：质量 → 可信度 → 来源数。
- 门槛：可信度 1 不选；可信度不到 headline_min_credibility 不能当要闻；总分低于 min_total 不选。
- 要闻：总分前 3。
- 破圈：模型标了 wildcard、不在禁用块、可信度 ≥3、影响 ≥ wildcard_min_impact、不算反馈的总分 ≥ wildcard_min_total，
  最多 wildcard_max 条；
  一条都不合格就空着。
- 快讯：剩下的座位按 AI/世界比例和各块比例，每次补给缺额最大的块；某块没有过门槛的事件，
  座位给同一板块里分最高的；整个板块都不够，再给另一个板块。
校验不过时打印"错误"并以非 0 退出，改完打分清单再跑。
"""
from __future__ import annotations

import collections
import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (  # noqa: E402
    BUCKETS, CANDIDATES, CREDIBILITY, DRAFTS, SCORE_DIMS, WEIGHTS, load_json, load_pirs, now,
    save_json, set_run_status, today,
)

SCORE_KEYS = tuple(SCORE_DIMS) + (CREDIBILITY,)
SECTIONS = ("ai", "world")
SEC_NAME = {"ai": "AI", "world": "世界"}


def load_config(w: dict) -> dict:
    """读 selection 配置并检查：每个块恰好属于一个组，每组权重加起来是 100。"""
    cfg = w.get("selection") or {}
    owner = {}
    for gid, g in (cfg.get("groups") or {}).items():
        ws = g.get("weights") or {}
        if set(ws) != set(SCORE_DIMS) or sum(ws.values()) != 100:
            sys.exit(f"错误：weights.json 的 selection.groups.{gid} 权重要正好是 {'/'.join(SCORE_DIMS)} 六项、加起来 100")
        for b in g.get("buckets") or []:
            if b in owner:
                sys.exit(f"错误：weights.json 里 {b} 同时属于 {owner[b]} 和 {gid}")
            owner[b] = gid
    missing = [b for b in BUCKETS if b not in owner]
    if missing:
        sys.exit(f"错误：weights.json 的 selection.groups 没有覆盖这些块：{', '.join(missing)}")
    cfg["_owner"] = owner
    return cfg


def score_event(ev: dict, cfg: dict) -> None:
    """给事件加上 _group、_raw（不算反馈的总分）、_total。两次打分的平均可以是半分。"""
    gid = cfg["_owner"][ev["bucket"]]
    ws = cfg["groups"][gid]["weights"]
    raw = sum(ws[d] * ev["scores"][d] for d in SCORE_DIMS) / 100
    if ev.get("solo"):
        raw -= cfg.get("solo_penalty", 0)
    ev["_group"] = gid
    ev["_raw"] = round(raw, 2)
    ev["_total"] = round(raw + cfg.get("feedback_step", 0.25) * ev.get("feedback", 0), 2)


def rank_key(ev: dict):
    s = ev["scores"]
    return (-ev["_total"], -s["quality"], -s[CREDIBILITY], -len(ev["ids"]), ev["_order"])


def check_events(data: dict, cand: dict, cfg: dict) -> tuple[list[dict], list[str], list[str]]:
    errors, warns = [], []
    by_id = {c["id"]: c for c in cand["items"]}
    pir_ids = {q["id"] for qs in load_pirs().values() for q in qs}
    events = data.get("events")
    if not isinstance(events, list):
        return [], ["打分清单里要有 events 列表"], []
    keys, owner = set(), {}
    for i, ev in enumerate(events, 1):
        key = str(ev.get("key") or "").strip()
        where = key or f"第 {i} 个事件"
        if not key:
            errors.append(f"{where}：缺 key（写成 e1、e2…）")
        elif key in keys:
            errors.append(f"{where}：key 重复了")
        keys.add(key)
        ev["key"], ev["_order"] = key, i
        ids = ev.get("ids") or []
        if not ids:
            errors.append(f"{where}：ids 是空的，至少要引用 1 个候选编号")
        for cid in ids:
            if cid not in by_id:
                errors.append(f"{where}：候选编号 {cid} 不存在")
            elif cid in owner:
                warns.append(f"{where}：候选 {cid} 也在 {owner[cid]} 里；讲的是同一件事就合并")
            else:
                owner[cid] = where
        if ev.get("bucket") not in BUCKETS:
            errors.append(f"{where}：bucket「{ev.get('bucket')}」不对，只能是 {', '.join(BUCKETS)}")
        sc = ev.get("scores") or {}
        bad = [k for k in SCORE_KEYS if not (isinstance(sc.get(k), (int, float)) and not isinstance(sc.get(k), bool)
                                             and 1 <= sc[k] <= 5 and sc[k] * 2 == int(sc[k] * 2))]
        if bad:
            errors.append(f"{where}：scores 里 {', '.join(bad)} 要是 1–5 的整数（一共 {len(SCORE_KEYS)} 项："
                          f"{', '.join(SCORE_KEYS)}）")
        label = (ev.get("label") or "").strip()
        if not label:
            errors.append(f"{where}：缺 label（30 字以内的中文标题）")
        elif len(label) > 60:
            errors.append(f"{where}：label 太长（{len(label)} 字），30 字以内")
        pirs = [p for p in ev.get("pirs") or [] if p in pir_ids]
        if len(pirs) != len(ev.get("pirs") or []):
            warns.append(f"{where}：pirs 里有不存在的编号，已忽略")
        if len(pirs) > 2:
            warns.append(f"{where}：pirs 只写最主要的 1–2 个，已只留前 2 个")
        ev["pirs"] = pirs[:2]
        if ev.get("feedback", 0) not in (-1, 0, 1):
            errors.append(f"{where}：feedback 只能是 -1、0、1")
        if ev.get("wildcard") and not (ev.get("wildcard_why") or "").strip():
            errors.append(f"{where}：标了 wildcard，要在 wildcard_why 写一句为什么算破圈")
    if errors:
        return events, errors, warns
    # 预测市场：整个事件 24 小时成交不到 market_min_volume 美元的，几笔单子就能推动概率，不选
    min_vol = cfg.get("market_min_volume", 300000)
    for ev in events:
        vols = [(by_id[c].get("extra") or {}).get("volume_24h") for c in ev["ids"]]
        if vols and all(v is not None for v in vols) and max(vols) < min_vol:
            ev["_low_volume"] = True
            warns.append(f"{ev['key']}：预测市场 24 小时成交只有 {max(vols) / 10000:.0f} 万美元，不到 {min_vol / 10000:.0f} 万，不会入选")
    # 覆盖面：清单太短、或者某块有候选却一个都没打分，脚本就没得选
    if len(events) < cfg.get("min_events", 25):
        errors.append(f"打分清单只有 {len(events)} 个事件，至少要 {cfg.get('min_events', 25)} 个：每块多挑几个打分")
    elif len(events) > cfg.get("max_events", 50):
        warns.append(f"打分清单有 {len(events)} 个事件，超过 {cfg.get('max_events', 50)} 个：只留值得考虑的，明显不会入选的不用打分")
    n_cand = collections.Counter(c.get("bucket_hint") for c in cand["items"] if c.get("bucket_hint") in BUCKETS)
    n_scored = collections.Counter(ev["bucket"] for ev in events)
    want = cfg.get("min_per_bucket", 3)
    for b, n in n_cand.items():
        if n_scored[b] == 0:
            errors.append(f"{BUCKETS[b][1]}（{b}）有 {n} 条候选，打分清单里一个都没有：至少挑 1 个打分（不重要就打低分）")
        elif n_scored[b] < min(want, n):
            warns.append(f"{BUCKETS[b][1]}（{b}）只打了 {n_scored[b]} 个，建议至少 {min(want, n)} 个")
    return events, errors, warns


def pick(events: list[dict], w: dict, cfg: dict) -> dict:
    """返回 {headlines, wildcards, regular, notes, wild_reject}，各是事件列表。"""
    min_total = cfg.get("min_total", 3.0)
    ranked = sorted(events, key=rank_key)
    chosen: set[str] = set()
    notes: list[str] = []

    heads = [ev for ev in ranked if ev["scores"][CREDIBILITY] >= cfg.get("headline_min_credibility", 3)
             and ev["_total"] >= min_total and not ev.get("_low_volume")][:3]
    chosen |= {ev["key"] for ev in heads}

    wild_reject: dict[str, str] = {}
    pool = []
    for ev in events:
        if not ev.get("wildcard") or ev["key"] in chosen:
            continue
        if ev["bucket"] in cfg.get("wildcard_banned_buckets", []):
            wild_reject[ev["key"]] = f"{BUCKETS[ev['bucket']][1]}不算破圈"
        elif ev["scores"][CREDIBILITY] < 3:
            wild_reject[ev["key"]] = "可信度不到 3"
        elif ev["scores"]["impact"] < cfg.get("wildcard_min_impact", 4):
            wild_reject[ev["key"]] = f"影响不到 {cfg.get('wildcard_min_impact', 4)} 分"
        elif ev["_raw"] < cfg.get("wildcard_min_total", 3.5):
            wild_reject[ev["key"]] = f"总分 {ev['_raw']} 不到破圈门槛 {cfg.get('wildcard_min_total', 3.5)}"
        else:
            pool.append(ev)
    pool.sort(key=lambda ev: (-ev["_raw"],) + rank_key(ev)[1:])
    wilds = pool[: cfg.get("wildcard_max", 2)]
    for ev in pool[len(wilds):]:
        wild_reject[ev["key"]] = "破圈名额满了"
    chosen |= {ev["key"] for ev in wilds}

    n_total = w.get("daily_items", 20)
    sec_target = {"ai": round(n_total * w["sections"]["ai"] / 100)}
    sec_target["world"] = n_total - sec_target["ai"]
    b_target = {b: sec_target[s] * w["buckets"].get(b, 0) / 100 for b, (s, _) in BUCKETS.items()}
    n_sec = collections.Counter(BUCKETS[ev["bucket"]][0] for ev in heads + wilds)
    n_b = collections.Counter(ev["bucket"] for ev in heads + wilds)

    rest = [ev for ev in ranked if ev["key"] not in chosen and not ev.get("_low_volume")
            and ev["scores"][CREDIBILITY] >= 2 and ev["_total"] >= min_total]
    regular: list[dict] = []
    spilled = collections.Counter()
    while len(heads) + len(wilds) + len(regular) < n_total and rest:
        avail = {s: [ev for ev in rest if BUCKETS[ev["bucket"]][0] == s] for s in SECTIONS}
        open_secs = [s for s in SECTIONS if avail[s] and n_sec[s] < sec_target[s]]
        if open_secs:
            sec = max(open_secs, key=lambda s: (sec_target[s] - n_sec[s], avail[s][0]["_total"]))
        else:  # 某个板块已经没有过门槛的事件了，座位给另一个板块（世界新闻默认不接：宁可少几条）
            sec = next((s for s in SECTIONS if avail[s] and (s == "ai" or cfg.get("world_fill", True))), None)
            if not sec:
                break
            spilled[sec] += 1
        cands = avail[sec]
        need = {}
        for ev in cands:
            need.setdefault(ev["bucket"], ev)  # cands 按总分排好，第一个就是这块最好的
        short = [b for b in need if b_target[b] - n_b[b] > 0]
        if short:
            b = max(short, key=lambda b: (b_target[b] - n_b[b], need[b]["_total"]))
            ev = need[b]
        else:  # 有缺额的块都没有过门槛的事件了，给这个板块里分最高的
            ev = cands[0]
        regular.append(ev)
        rest.remove(ev)
        n_sec[sec] += 1
        n_b[ev["bucket"]] += 1
    for s, k in spilled.items():
        other = "world" if s == "ai" else "ai"
        notes.append(f"{SEC_NAME[other]}板块过门槛的事件不够，{k} 个座位给了{SEC_NAME[s]}")
    got = len(heads) + len(wilds) + len(regular)
    if got < n_total:
        notes.append(f"过门槛（总分 ≥{min_total}、可信度 ≥2）的 AI 事件不够，今天只有 {got} 条；"
                     f"世界新闻最多 {sec_target['world']} 条，不拿来凑数" if rest else
                     f"过门槛（总分 ≥{min_total}、可信度 ≥2）的事件不够，今天只有 {got} 条")
    if len(heads) < 3:
        notes.append(f"够格当要闻（可信度 ≥{cfg.get('headline_min_credibility', 3)}、总分 ≥{min_total}）的事件只有 {len(heads)} 个")
    return {"headlines": heads, "wildcards": wilds, "regular": regular, "notes": notes,
            "wild_reject": wild_reject, "n_b": n_b}


def main():
    date = sys.argv[1] if len(sys.argv) > 1 else today()
    w = load_json(WEIGHTS, {})
    cfg = load_config(w)
    path = DRAFTS / f"{date}.scores.json"
    if not path.is_file():
        sys.exit(f"错误：没有打分清单 {path}")
    blob = path.read_bytes()
    try:
        data = json.loads(blob)
    except json.JSONDecodeError as e:
        sys.exit(f"错误：{path} 不是合法的 JSON：{e}")
    cand = load_json(CANDIDATES / f"{date}.json")
    if not cand:
        sys.exit(f"错误：没有候选清单 {CANDIDATES / (date + '.json')}")

    events, errors, warns = check_events(data, cand, cfg)
    for x in warns:
        print("提醒：" + x)
    if errors:
        for e in errors:
            print("错误：" + e)
        set_run_status("select", {"ok": False, "errors": errors[:6]})
        sys.exit(1)
    for ev in events:
        score_event(ev, cfg)
    res = pick(events, w, cfg)
    heads, wilds, regular = res["headlines"], res["wildcards"], res["regular"]
    role = {ev["key"]: "headline" for ev in heads}
    role.update({ev["key"]: "wildcard" for ev in wilds})
    role.update({ev["key"]: "regular" for ev in regular})
    sec_of = lambda ev: BUCKETS[ev["bucket"]][0]  # noqa: E731
    lists = {"headlines": heads,
             "ai": sorted([ev for ev in wilds + regular if sec_of(ev) == "ai"], key=rank_key),
             "world": sorted([ev for ev in wilds + regular if sec_of(ev) == "world"], key=rank_key)}

    min_total = cfg.get("min_total", 3.0)
    info = {}
    for ev in events:
        g = cfg["groups"][ev["_group"]]
        why_not = None
        if ev["key"] not in role:
            if ev.get("_low_volume"):
                why_not = "预测市场成交太少，不选"
            elif ev["scores"][CREDIBILITY] <= 1:
                why_not = "可信度 1，不选"
            elif ev["_total"] < min_total:
                why_not = f"总分低于门槛 {min_total}"
            else:
                why_not = f"名额满了（{BUCKETS[ev['bucket']][1]}已有 {res['n_b'][ev['bucket']]} 条）"
            if ev["key"] in res["wild_reject"]:
                why_not += f"；破圈不合格：{res['wild_reject'][ev['key']]}"
        info[ev["key"]] = {
            "label": ev["label"], "bucket": ev["bucket"], "section": sec_of(ev),
            "group": ev["_group"], "group_name": g["name"], "weights": g["weights"],
            "raw": ev["_raw"], "total": ev["_total"], "feedback": ev.get("feedback", 0),
            "role": role.get(ev["key"]), "why_not": why_not,
        }
    not_picked = [ev["key"] for ev in sorted(events, key=rank_key) if ev["key"] not in role]
    out = {
        "date": date, "generated_at": now().isoformat(timespec="seconds"),
        "scores_sha": hashlib.sha1(blob).hexdigest(), "target": w.get("daily_items", 20),
        "headlines": [ev["key"] for ev in lists["headlines"]],
        "ai": [ev["key"] for ev in lists["ai"]], "world": [ev["key"] for ev in lists["world"]],
        "wildcards": [ev["key"] for ev in wilds], "not_picked": not_picked,
        "events": info, "notes": res["notes"],
    }
    save_json(DRAFTS / f"{date}.picked.json", out)

    n = len(role)
    print(f"入选 {n} 条：要闻 {len(heads)}、AI 快讯 {len(lists['ai'])}、世界快讯 {len(lists['world'])}"
          f"（其中破圈 {len(wilds)}）。打分清单 {len(events)} 个事件"
          + (f"，两遍都提到的 {sum(not e.get('solo') for e in events)} 个。" if data.get("runs") == 2 else "。"))
    show = lambda ev: (f"- {ev['key']} [{ev['_total']:.2f}] {ev['label']}"  # noqa: E731
                       f"（{BUCKETS[ev['bucket']][1]}{'，破圈' if role.get(ev['key']) == 'wildcard' else ''}"
                       f"{'，可信度 2 要标未证实' if ev['scores'][CREDIBILITY] == 2 else ''}）")
    for title, key in (("要闻", "headlines"), ("AI 快讯", "ai"), ("世界快讯", "world")):
        print(f"\n## {title}（草稿的 {key} 里写这些 key）")
        print("\n".join(show(ev) for ev in lists[key]) or "（无）")
    by_key = {ev["key"]: ev for ev in events}
    print("\n## 差一点入选（没选上里总分最高的 8 个）")
    for k in not_picked[:8]:
        print(f"- {k} [{by_key[k]['_total']:.2f}] {by_key[k]['label']} —— {info[k]['why_not']}")
    for x in res["notes"]:
        print("说明：" + x)
    if res["wild_reject"]:
        print("破圈没选上的：" + "；".join(f"{k} {v}" for k, v in res["wild_reject"].items()))
    set_run_status("select", {"ok": True, "items": n, "events": len(events)})
    print(f"\n完成：{DRAFTS / (date + '.picked.json')}。下一步按任务说明写深读和草稿。")


if __name__ == "__main__":
    main()
