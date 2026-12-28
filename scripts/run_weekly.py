#!/usr/bin/env python3
"""从头到尾跑一遍周报，不需要 Claude 桌面 App。

  python3 scripts/run_weekly.py             上一周的周报
  python3 scripts/run_weekly.py 2026-W51    指定某一周

步骤：备料（context.py --weekly）→ 写草稿（模型）→ 核对、调比例、生成。
"""
from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_weekly import VERDICTS  # noqa: E402
from common import BRIEFS, BUCKETS, DRAFTS, WEEKLY, WEP, now, save_json, set_run_status  # noqa: E402
from context import week_range  # noqa: E402
from llm import MODEL, material  # noqa: E402
from run_daily import TASKS, Stop, _list, _obj, ask_checked, errors_in, merge_rows, report_stop, run  # noqa: E402

_STR = {"type": "string"}
_REFS = _list(_obj({"date": _STR, "item_id": _STR}))
_BUCKET = {"type": "string", "enum": list(BUCKETS)}
SCHEMA = _obj({
    "summary": _STR,
    "trends": _list(_obj({"title": _STR, "body": _STR, "refs": _REFS})),
    "changes": _list(_obj({"bucket": _BUCKET, "percent": {"type": "integer"}, "reason": _STR})),
    "assessments": _list(_obj({"pir": _STR, "judgment": _STR, "wep": {"type": "string", "enum": list(WEP)}, "because": _REFS})),
    "misses": _list(_obj({"date": _STR, "event": _STR, "verdict": {"type": "string", "enum": list(VERDICTS)}, "fix": _STR}))})


def last_week(t: dt.datetime) -> str:
    y, w, _ = (t.date() - dt.timedelta(days=7)).isocalendar()
    return f"{y}-W{w:02d}"


def has_briefs(week: str) -> bool:
    a, z = week_range(week)
    return any(a.isoformat() <= p.stem <= z.isoformat() for p in BRIEFS.glob("*.json"))


def main() -> int:
    week = next((x for x in sys.argv[1:] if not x.startswith("-")), None) or last_week(now())
    if (WEEKLY / f"{week}.json").exists() and "--force" not in sys.argv:
        print(f"{week} 的周报已经有了。")
        return 0
    if not has_briefs(week):
        print(f"{week} 没有日报，不出周报。")
        return 0

    def save(d: dict) -> None:  # 模型交的是"改哪几块"的清单，换成 build_weekly.py 要的格式
        save_json(DRAFTS / f"weekly-{week}.json", {
            "model": MODEL, **{k: d[k] for k in ("summary", "trends", "assessments", "misses")},
            "weights": {c["bucket"]: c["percent"] for c in d["changes"]},
            "reasons": {c["bucket"]: c["reason"] for c in d["changes"]}})

    def merge(old: dict, new: dict) -> dict:
        return {"summary": new["summary"] or old["summary"], "trends": new["trends"] or old["trends"],
                "changes": new["changes"], "misses": new["misses"] or old["misses"],
                "assessments": merge_rows(old["assessments"], new["assessments"], "pir")}

    try:
        ok, context = run("scripts/context.py", "--weekly", week)
        if not ok:
            raise Stop("准备周报材料", "other", errors_in(context))
        user = (f"{material('上一周的情况', context)}\n\n按说明交回周报草稿。比例的改动写在 changes 里："
                "每块一条，percent 是改后的整数百分比，reason 是原因；不调就交空列表。")
        out = ask_checked("weekly", "写周报", (TASKS / "weekly_rules.md").read_text("utf-8"), user, SCHEMA,
                          save=save, check=lambda: run("scripts/build_weekly.py", week), merge=merge)
    except Stop as e:
        report_stop("weekly", e)
        return 1
    print("\n".join(ln for ln in out.splitlines() if ln.startswith(("提醒：", "完成："))))
    set_run_status("weekly", {"ok": True, "week": week, "model": MODEL})
    return 0


if __name__ == "__main__":
    sys.exit(main())
