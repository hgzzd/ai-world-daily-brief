"""共用定义：路径、领域分块、读写 JSON。只用 Python 标准库。"""
from __future__ import annotations

import datetime as dt
import json
import os
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config"
DATA = ROOT / "data"
SITE = ROOT / "site"

CANDIDATES = DATA / "candidates"
DRAFTS = DATA / "drafts"
BRIEFS = DATA / "briefs"
WEEKLY = DATA / "weekly"
ARTICLES = DATA / "articles"
FEEDBACK = DATA / "feedback.jsonl"
MARKS = DATA / "marks.json"                  # 网页上的已读和收藏：{"read": {日期: [条目 id]}, "stars": [{date, id, at}]}
SOURCE_STATUS = DATA / "source_status.json"
SEEN = DATA / "seen.json"
WEIGHTS = CONFIG / "weights.json"
WEIGHTS_HISTORY = DATA / "weights_history.jsonl"
SOURCES = CONFIG / "sources.json"
PIRS = CONFIG / "pirs.json"
X_WATCHLIST = CONFIG / "x_watchlist.json"
SNAPSHOTS = DATA / "snapshots"
POOL = DATA / "pool"                          # 白天每 3 小时收集一次的新条目，正式抓取时合并
COLLECT_STATUS = DATA / "collect_status.json"  # 最近一次收集的时间和结果
ASSESSMENTS = DATA / "assessments.json"      # 每个关注问题的当前判断
RUN_STATUS = DATA / "run_status.json"        # 今天跑到哪一步、有没有出错
SOURCE_HISTORY = DATA / "source_history.jsonl"  # 每次抓取每个信源的结果，周报算信源健康
VALIDATION = DATA / "validation"             # 外部验证用的参照（维基百科时事）

# 模型给每个事件打的 6 项分（1–5），按领域组加权成总分；可信度单独打，只当门槛
SCORE_DIMS = {"breakthrough": "突破", "depth": "深度", "quality": "质量",
              "impact": "影响", "durability": "持续", "fit": "贴合"}
CREDIBILITY = "credibility"

# 正文要付费或按篇限读的网站（按域名结尾匹配），原文行里标"付费"
PAYWALL_HOSTS = ("wsj.com", "bloomberg.com", "ft.com", "ftchinese.com", "theinformation.com", "economist.com",
                 "theatlantic.com", "caixin.com", "nytimes.com", "washingtonpost.com", "businessinsider.com",
                 "newyorker.com", "foreignaffairs.com")


def is_paywalled(url: str) -> bool:
    from urllib.parse import urlparse
    host = urlparse(url or "").netloc.lower()
    return any(host == h or host.endswith("." + h) for h in PAYWALL_HOSTS) and not host.startswith("cn.nytimes")


# 估计性用语：判断只能用这 5 个词
WEP = {"几乎肯定": "90% 以上", "很可能": "70–90%", "可能": "30–70%", "不太可能": "10–30%", "几乎不可能": "10% 以下"}

# 反馈原因：点"多来点 / 少来点"后弹出来的常用原因。STYLE_REASONS 只关于写法或重复，不算话题偏好
FEEDBACK_REASONS = {
    "up": ["这类话题多来点", "这个信源好", "想看更深的分析", "写得好", "对我有直接用处"],
    "down": ["这类话题不感兴趣", "不重要", "写得不好或没讲清", "重复了，之前报过", "来源不可靠", "太技术了", "太浅了"],
}
STYLE_REASONS = {"写得好", "写得不好或没讲清", "重复了，之前报过"}
CUSTOM_REASONS = DATA / "custom_reasons.json"  # 用户自己写过的原因，下次也弹出来

# 领域分块：key -> (板块, 中文名)
BUCKETS: dict[str, tuple[str, str]] = {
    "ai_models": ("ai", "模型发布与能力突破"),
    "ai_agents": ("ai", "Agent 与开发工具"),
    "ai_research": ("ai", "研究前沿"),
    "ai_compute": ("ai", "算力与芯片"),
    "ai_industry": ("ai", "产业与资本"),
    "ai_policy": ("ai", "政策与安全"),
    "ai_china": ("ai", "中国 AI"),
    "w_geo": ("world", "地缘政治"),
    "w_econ": ("world", "经济与市场"),
    "w_science": ("world", "其他科技前沿"),
    "w_ideas": ("world", "思想与文化"),
    "w_foresight": ("world", "前瞻信号"),
    "w_breaking": ("world", "重大突发"),
}
SECTIONS = {"ai": "AI", "world": "世界"}
SOURCE_TYPES = ["一手", "精选", "社媒", "独立分析", "前瞻"]


def load_pirs() -> dict[str, list[dict]]:
    """关注问题：块 key -> [{"id", "q"}]。"""
    return (load_json(PIRS, {}) or {}).get("pirs", {})


def set_run_status(step: str, info: dict) -> None:
    """记下今天某一步（fetch / brief）的结果；日期变了就从头记。"""
    st = load_json(RUN_STATUS, {}) or {}
    d = today()
    if st.get("date") != d:
        st = {"date": d}
    st[step] = dict(info, at=now().isoformat(timespec="seconds"))
    save_json(RUN_STATUS, st)


def apply_assessments(updates: list[dict], when: str) -> list[dict]:
    """把新判断写进 data/assessments.json，旧判断进历史。同一天重跑会覆盖当天的，不重复记历史。
    updates 每条：{"pir", "q", "judgment", "wep", "because": [...]}。返回带旧判断的变更列表。"""
    allj = load_json(ASSESSMENTS, {}) or {}
    out = []
    for u in updates:
        prev = allj.get(u["pir"])
        hist = list((prev or {}).get("history") or [])
        if prev and prev.get("updated") != when:
            hist.append({k: prev[k] for k in ("judgment", "wep", "updated", "because") if k in prev})
        base = hist[-1] if hist else None  # 今天之前的那版判断
        allj[u["pir"]] = {"q": u["q"], "judgment": u["judgment"], "wep": u["wep"], "updated": when,
                          "because": u["because"], "history": hist[-20:]}
        out.append(dict(u, prev_judgment=(base or {}).get("judgment"), prev_wep=(base or {}).get("wep")))
    if updates:
        save_json(ASSESSMENTS, allj)
    return out


def now() -> dt.datetime:
    return dt.datetime.now().astimezone()


def today() -> str:
    return now().date().isoformat()


def load_json(path: Path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def save_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, path)


def read_jsonl(path: Path) -> list[dict]:
    out = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        out.append(json.loads(line))
                    except json.JSONDecodeError:
                        pass
    except FileNotFoundError:
        pass
    return out


def append_jsonl(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")
