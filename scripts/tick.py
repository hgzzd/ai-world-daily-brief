#!/usr/bin/env python3
"""定时器：launchd 在每小时的 0 分和 30 分叫它一次，由它判断现在该做什么。
电脑睡着时错过的，launchd 会在睡醒那一刻补叫一次；开机也会叫。

  python3 scripts/tick.py            看看该做什么，该做就做
  python3 scripts/tick.py --dry-run  只说该做什么，不做

- 收集：距上次收集满 3 小时（上次全部失败的，下一轮就重试）
- 周报：周一 15:30 以后，上一周有日报、还没有周报。周一没跑成，这一周里哪天醒着就哪天补
- 日报：16:00 到 23:30，今天还没有日报。中途卡住的，下一轮从卡住的那步接着跑
同一时间只跑一份：上一轮还没跑完，这一轮直接退出。
"""
from __future__ import annotations

import datetime as dt
import fcntl
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import BRIEFS, COLLECT_STATUS, DATA, ROOT, WEEKLY, load_json, now  # noqa: E402
from run_weekly import has_briefs, last_week  # noqa: E402

COLLECT_EVERY = dt.timedelta(hours=3) - dt.timedelta(minutes=5)  # 减 5 分钟：免得差几秒就要再等半小时
DAILY_FROM, DAILY_UNTIL = dt.time(16, 0), dt.time(23, 30)  # 太晚不再开始，免得跑过零点，日期对不上
WEEKLY_FROM = dt.time(15, 30)
LOCK = DATA / "tick.lock"
LAST_TICK = DATA / "tick_last.txt"


def collect_due(t: dt.datetime) -> bool:
    st = load_json(COLLECT_STATUS, {}) or {}
    return not st.get("ok") or t - dt.datetime.fromisoformat(st["at"]) >= COLLECT_EVERY


def daily_due(t: dt.datetime) -> bool:
    return DAILY_FROM <= t.time() < DAILY_UNTIL and not (BRIEFS / f"{t.date()}.json").exists()


def weekly_due(t: dt.datetime) -> bool:
    if t.weekday() == 0 and t.time() < WEEKLY_FROM:
        return False
    week = last_week(t)
    return not (WEEKLY / f"{week}.json").exists() and has_briefs(week)


def jobs(t: dt.datetime) -> list[tuple[str, list[str]]]:
    """现在该做的事：(名字, 命令)，按顺序做。"""
    out = []
    if weekly_due(t):  # 先周报后日报：周报会调比例，当天的日报就能用上
        out.append(("周报", ["scripts/run_weekly.py"]))
    if daily_due(t):
        out.append(("日报", ["scripts/run_daily.py"]))
    elif collect_due(t):  # 跑日报时本来就会抓一遍，不用再收集
        out.append(("收集", ["scripts/fetch.py", "--collect"]))
    return out


def main() -> int:
    todo = jobs(now())
    if "--dry-run" in sys.argv:
        print("现在该做：" + ("、".join(n for n, _ in todo) or "没有"))
        return 0
    LOCK.parent.mkdir(parents=True, exist_ok=True)
    with open(LOCK, "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0  # 上一轮还在跑
        t = now()
        try:
            gap = (t - dt.datetime.fromisoformat(LAST_TICK.read_text().strip())).total_seconds() / 60
        except (FileNotFoundError, ValueError):
            gap = 0
        LAST_TICK.write_text(t.isoformat(timespec="seconds"))
        if gap > 40:
            print(f"[{t:%m-%d %H:%M}] 上一轮在 {gap / 60:.1f} 小时前：中间电脑睡着、关机，或者上一轮跑得久", flush=True)
        bad = 0
        for name, cmd in todo:
            print(f"[{now():%m-%d %H:%M}] {name}", flush=True)
            # caffeinate -i：跑的时候别让电脑自动睡着
            bad += subprocess.run(["/usr/bin/caffeinate", "-i", sys.executable, *cmd], cwd=ROOT).returncode != 0
        return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
