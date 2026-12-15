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
SOURCE_STATUS = DATA / "source_status.json"
SEEN = DATA / "seen.json"
WEIGHTS = CONFIG / "weights.json"
WEIGHTS_HISTORY = DATA / "weights_history.jsonl"
SOURCES = CONFIG / "sources.json"
PIRS = CONFIG / "pirs.json"
X_WATCHLIST = CONFIG / "x_watchlist.json"
SNAPSHOTS = DATA / "snapshots"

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
