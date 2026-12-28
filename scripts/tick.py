#!/usr/bin/env python3
"""定时器：launchd 每 30 分钟叫它一次（开机、睡醒也会叫），由它判断现在该做什么。

  python3 scripts/tick.py            看看该做什么，该做就做
  python3 scripts/tick.py --dry-run  只说该做什么，不做

- 收集：距上次收集满 3 小时（上次全部失败的，下一轮就重试）
同一时间只跑一份：上一轮还没跑完，这一轮直接退出。
"""
from __future__ import annotations

import datetime as dt
import fcntl
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import COLLECT_STATUS, DATA, ROOT, load_json, now  # noqa: E402

COLLECT_EVERY = dt.timedelta(hours=3) - dt.timedelta(minutes=5)  # 减 5 分钟：免得差几秒就要再等半小时
LOCK = DATA / "tick.lock"


def collect_due(t: dt.datetime) -> bool:
    st = load_json(COLLECT_STATUS, {}) or {}
    return not st.get("ok") or t - dt.datetime.fromisoformat(st["at"]) >= COLLECT_EVERY


def jobs(t: dt.datetime) -> list[tuple[str, list[str]]]:
    """现在该做的事：(名字, 命令)，按顺序做。"""
    out = []
    if collect_due(t):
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
        bad = 0
        for name, cmd in todo:
            print(f"[{now():%m-%d %H:%M}] {name}", flush=True)
            # caffeinate -i：跑的时候别让电脑自动睡着
            bad += subprocess.run(["/usr/bin/caffeinate", "-i", sys.executable, *cmd], cwd=ROOT).returncode != 0
        return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
