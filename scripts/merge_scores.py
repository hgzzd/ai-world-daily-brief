"""把两份独立打的分合成一份。

同一批候选让模型各打一遍、互相看不见，再取平均：单次打分有波动，离入选线近的事件常常这次选上、下次落选。
- 两份里讲同一件事的（候选编号重合过半），6 项分取平均；可信度是门槛，取低的那个
- 只有一份提到的，标 solo：另一遍也看过这条候选、觉得不值得打分，pick.py 会按 solo_penalty 扣一点
"""
from __future__ import annotations

from common import CREDIBILITY, SCORE_DIMS


def tidy(events: list[dict], valid: set[str]) -> list[dict]:
    """去掉不存在的候选编号；一条候选只归第一个用到它的事件；没有候选的事件不要。"""
    used, out = set(), []
    for ev in events:
        ids = [c for c in dict.fromkeys(ev["ids"]) if c in valid and c not in used]
        if ids:
            used |= set(ids)
            out.append(dict(ev, ids=ids))
    return out


def pair_up(a: list[dict], b: list[dict]) -> list[tuple[int, int]]:
    """两份清单里讲同一件事的配成对：重合的候选占较小那份的一半以上，从最像的开始配，一个只配一次。"""
    cand = []
    for i, x in enumerate(a):
        for j, y in enumerate(b):
            n = len(set(x["ids"]) & set(y["ids"]))
            if n and n / min(len(x["ids"]), len(y["ids"])) >= 0.5:
                cand.append((n / len(set(x["ids"]) | set(y["ids"])), i, j))
    left, right, out = set(), set(), []
    for _, i, j in sorted(cand, key=lambda t: (-t[0], t[1], t[2])):
        if i not in left and j not in right:
            left.add(i)
            right.add(j)
            out.append((i, j))
    return out


def merge(a: list[dict], b: list[dict], valid: set[str]) -> list[dict]:
    a, b = tidy(a, valid), tidy(b, valid)
    mate = dict(pair_up(a, b))
    out = []
    for i, x in enumerate(a):
        if i not in mate:
            out.append(dict(x, solo=True))
            continue
        y = b[mate[i]]
        s = {d: (x["scores"][d] + y["scores"][d]) / 2 for d in SCORE_DIMS}
        s[CREDIBILITY] = min(x["scores"][CREDIBILITY], y["scores"][CREDIBILITY])
        same = x["feedback"] == y["feedback"]
        out.append(dict(
            x, ids=x["ids"] + [c for c in y["ids"] if c not in x["ids"]], scores=s, solo=False,
            feedback=x["feedback"] if same else 0, feedback_why=x["feedback_why"] if same else "",
            pirs=list(dict.fromkeys(x["pirs"][:1] + y["pirs"][:1] + x["pirs"][1:]))[:2],
            wildcard=x["wildcard"] and y["wildcard"], unverified=x["unverified"] or y["unverified"]))
    out += [dict(y, solo=True) for j, y in enumerate(b) if j not in mate.values()]
    owner: dict[str, int] = {}  # 合并后一条候选还是只归一个事件，先到先得
    for n, ev in enumerate(out):
        ev["ids"] = [c for c in ev["ids"] if owner.setdefault(c, n) == n]
    out = [ev for ev in out if ev["ids"]]
    for n, ev in enumerate(out, 1):
        ev["key"] = f"e{n}"
    return out
