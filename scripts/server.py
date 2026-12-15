#!/usr/bin/env python3
"""本机小服务：显示简报网页，记录"多来点 / 少来点"反馈，开关信源。

只监听 127.0.0.1:8765，只用 Python 标准库。
  python3 scripts/server.py            启动
  打开 http://127.0.0.1:8765
"""
from __future__ import annotations

import json
import os
import re
import sys
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (  # noqa: E402
    ARTICLES, ASSESSMENTS, BRIEFS, BUCKETS, CUSTOM_REASONS, FEEDBACK, FEEDBACK_REASONS, MARKS, RUN_STATUS,
    SITE, SOURCE_STATUS, SOURCES, WEEKLY, WEIGHTS, WEP, append_jsonl, load_json, load_pirs, now, read_jsonl,
    save_json, today,
)

HOST, PORT = "127.0.0.1", int(os.environ.get("INFOBRIEF_PORT", "8765"))
ALLOWED_HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
WEEK_RE = re.compile(r"^\d{4}-W\d{2}$")
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml", ".ico": "image/x-icon",
         ".json": "application/json; charset=utf-8"}
LOCK = threading.Lock()


def list_ids(folder: Path, pattern: re.Pattern) -> list[str]:
    if not folder.exists():
        return []
    return sorted((p.stem for p in folder.glob("*.json") if pattern.match(p.stem)), reverse=True)


def find_item(brief: dict, item_id: str) -> dict | None:
    for key in ("headlines", "ai", "world", "deep_reads"):
        for it in brief.get(key) or []:
            if it.get("id") == item_id:
                return it
    return None


# ---------- 搜索：简报里的卡片、导读、落选清单，加上读到的原文正文 ----------
ITEM_RE = re.compile(r"^[a-z]\d{1,2}$")
SECTIONS = (("headlines", "要闻"), ("ai", "AI"), ("world", "世界"), ("deep_reads", "导读"))
_TEXT_CACHE: dict[str, tuple[float, str]] = {}  # 正文文件 → (修改时间, 内容)，避免每次搜索都重读


def _article_text(file: Path) -> str:
    try:
        mt = file.stat().st_mtime
    except OSError:
        return ""
    hit = _TEXT_CACHE.get(str(file))
    if hit and hit[0] == mt:
        return hit[1]
    text = file.read_text(encoding="utf-8", errors="replace")
    _TEXT_CACHE[str(file)] = (mt, text)
    return text


def _article_files(date: str) -> dict[str, Path]:
    """这天读过的原文：链接 → 正文文件。同一链接读过多次，取最后一次。"""
    out = {}
    for r in read_jsonl(ARTICLES / f"{date}.jsonl"):
        f = r.get("file")
        if r.get("url") and f and (ARTICLES / f).resolve().is_relative_to(ARTICLES.resolve()):
            out[r["url"]] = ARTICLES / f
    return out


def _title_fields(it: dict) -> list[str]:
    return [x for x in (it.get("title"), it.get("original_title")) if x]


def _content_fields(it: dict) -> list[str]:
    """标题以外能搜的字段：要点、数字块、原话、作者、导读结论，旧版的 why/detail/深读正文，和出处名。"""
    out = list(it.get("points") or [])
    for m in it.get("metrics") or []:
        out.append(" ".join(x for x in (m.get("label"), m.get("value"), m.get("note")) if x))
    for k in ("more", "quote", "author", "conclusion", "best_part", "why", "detail", "summary"):
        if it.get(k):
            out.append(str(it[k]))
    for s in it.get("sections") or []:
        out.extend(p for p in str(s.get("body", "")).split("\n") if p.strip())
    if it.get("original"):
        out.append(it["original"].get("source", ""))
    out.extend(s.get("name", "") for s in it.get("sources") or [])
    return [x for x in out if x]


def _match(text: str, terms: list[str]) -> bool:
    t = text.casefold()
    return all(w in t for w in terms)


def _snippet(text: str, terms: list[str], width: int = 46) -> str:
    """命中词前后各取一段，压掉多余空白。"""
    flat = re.sub(r"\s+", " ", text).strip()
    i = flat.casefold().find(terms[0]) if terms else -1
    if i < 0:
        return flat[: width * 2] + ("…" if len(flat) > width * 2 else "")
    a, b = max(0, i - width), min(len(flat), i + len(terms[0]) + width)
    return ("…" if a else "") + flat[a:b] + ("…" if b < len(flat) else "")


def search_briefs(q: str, scope: str = "all", limit: int = 50) -> dict:
    """在所有日期的简报里搜。scope：all 全部，title 只搜标题，body 只搜原文正文。
    排序：标题命中 → 卡片内容命中 → 正文命中，同一档里新的日期在前。"""
    terms = [w.casefold() for w in q.split() if w.strip()][:6]
    if not terms:
        return {"q": q, "scope": scope, "results": [], "total": 0}
    tiers: dict[int, list[dict]] = {0: [], 1: [], 2: []}
    for date in list_ids(BRIEFS, DATE_RE):
        b = load_json(BRIEFS / f"{date}.json") or {}
        files = _article_files(date) if scope in ("all", "body") else {}
        for key, sec_name in SECTIONS:
            for it in b.get(key) or []:
                base = {"date": date, "id": it.get("id"), "type": "guide" if key == "deep_reads" else "card",
                        "section": key, "section_name": sec_name, "kind_name": it.get("kind_name") or sec_name,
                        "title": it.get("title", "")}
                titles = _title_fields(it)
                if scope in ("all", "title") and _match(" ".join(titles), terms):
                    first = (it.get("points") or [it.get("conclusion") or it.get("why") or it.get("summary") or ""])[0]
                    tiers[0].append(dict(base, where="标题", snippet=_snippet(first, [])))
                    continue
                if scope == "all":
                    hit = next((f for f in _content_fields(it) if _match(f, terms)), None)
                    if hit is None and _match(" ".join(titles + _content_fields(it)), terms):
                        hit = " ".join(_content_fields(it))  # 多个词分散在不同字段里
                    if hit is not None:
                        tiers[1].append(dict(base, where="卡片", snippet=_snippet(hit, terms)))
                        continue
                if scope in ("all", "body"):
                    urls = [(it.get("original") or {}).get("url")] + [s.get("url") for s in it.get("sources") or []]
                    f = next((files[u] for u in urls if u and u in files), None)
                    text = _article_text(f) if f else ""
                    if text and _match(text, terms):
                        tiers[2].append(dict(base, where="原文正文", snippet=_snippet(text, terms)))
        if scope in ("all", "title"):
            for c in b.get("cut") or []:
                if _match(c.get("title", ""), terms):
                    tiers[0].append({"date": date, "id": None, "type": "cut", "section": "cut", "section_name": "落选",
                                     "kind_name": "落选", "title": c.get("title", ""), "where": "标题",
                                     "url": c.get("url"), "snippet": c.get("why_not") or c.get("source", "")})
    allr = tiers[0] + tiers[1] + tiers[2]
    return {"q": q, "scope": scope, "terms": terms, "total": len(allr), "results": allr[:limit]}


# ---------- 已读和收藏 ----------
def load_marks() -> dict:
    m = load_json(MARKS, {}) or {}
    return {"read": m.get("read") or {}, "stars": m.get("stars") or []}


def starred_items() -> list[dict]:
    """收藏的卡片，新收藏的在前；带上整张卡片的内容，简报被删了的跳过。"""
    out, cache = [], {}
    for s in sorted(load_marks()["stars"], key=lambda x: x.get("at", ""), reverse=True):
        d = s.get("date", "")
        if d not in cache:
            cache[d] = load_json(BRIEFS / f"{d}.json") or {} if DATE_RE.match(d) else {}
        it = find_item(cache[d], s.get("id", ""))
        if it:
            out.append({"date": d, "at": s.get("at"), "item": it})
    return out


class Handler(BaseHTTPRequestHandler):
    server_version = "InfoBrief/0.1"

    def log_message(self, fmt, *args):  # 安静一点
        pass

    # ---- 工具 ----
    def _host_ok(self) -> bool:
        return (self.headers.get("Host") or "") in ALLOWED_HOSTS

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code: int = 200) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _err(self, code: int, msg: str) -> None:
        self._json({"error": msg}, code)

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > 20000:
            return {}
        try:
            return json.loads(self.rfile.read(n))
        except json.JSONDecodeError:
            return {}

    # ---- GET ----
    def do_GET(self):
        if not self._host_ok():
            return self._err(403, "bad host")
        u = urlparse(self.path)
        path = u.path
        if path == "/api/dates":
            return self._json({"briefs": list_ids(BRIEFS, DATE_RE), "weekly": list_ids(WEEKLY, WEEK_RE)})
        m = re.match(r"^/api/brief/([\d-]+)$", path)
        if m and DATE_RE.match(m.group(1)):
            d = load_json(BRIEFS / f"{m.group(1)}.json")
            return self._json(d) if d else self._err(404, "没有这天的简报")
        m = re.match(r"^/api/weekly/([\dW-]+)$", path)
        if m and WEEK_RE.match(m.group(1)):
            d = load_json(WEEKLY / f"{m.group(1)}.json")
            return self._json(d) if d else self._err(404, "没有这周的周报")
        if path == "/api/feedback":
            date = (parse_qs(u.query).get("date") or [""])[0]
            votes = {}
            for r in read_jsonl(FEEDBACK):
                if r.get("date") == date:
                    votes[r["item_id"]] = {"vote": r.get("vote"), "note": r.get("note", ""),
                                           "reasons": r.get("reasons") or []}
            return self._json({k: v for k, v in votes.items() if v["vote"] in ("up", "down")})
        if path == "/api/status":
            briefs = list_ids(BRIEFS, DATE_RE)
            return self._json({"today": today(), "now": now().isoformat(timespec="seconds"),
                               "latest_brief": briefs[0] if briefs else None,
                               "run": load_json(RUN_STATUS, {}) or {}})
        if path == "/api/assessments":
            return self._json({"pirs": load_pirs(), "assessments": load_json(ASSESSMENTS, {}) or {}, "wep": WEP,
                               "buckets": {k: {"section": v[0], "name": v[1]} for k, v in BUCKETS.items()}})
        if path == "/api/feedback-reasons":
            custom = load_json(CUSTOM_REASONS, {}) or {}
            return self._json({v: FEEDBACK_REASONS[v] + [c for c in custom.get(v, []) if c not in FEEDBACK_REASONS[v]]
                               for v in ("up", "down")})
        if path == "/api/search":
            qs = parse_qs(u.query)
            q = (qs.get("q") or [""])[0].strip()[:60]
            scope = (qs.get("scope") or ["all"])[0]
            if scope not in ("all", "title", "body"):
                return self._err(400, "scope 只能是 all、title、body")
            return self._json(search_briefs(q, scope))
        if path == "/api/marks":
            date = (parse_qs(u.query).get("date") or [""])[0]
            m = load_marks()
            if date:
                if not DATE_RE.match(date):
                    return self._err(400, "日期不对")
                return self._json({"date": date, "read": m["read"].get(date, []),
                                   "stars": [s["id"] for s in m["stars"] if s.get("date") == date],
                                   "stars_total": len(m["stars"])})
            return self._json(m)
        if path == "/api/stars":
            return self._json({"stars": starred_items()})
        if path == "/api/sources":
            cfg = load_json(SOURCES, {})
            status = load_json(SOURCE_STATUS, {}) or {}
            srcs = [dict(s, status=status.get(s["id"])) for s in cfg.get("sources", [])]
            return self._json({"sources": srcs, "weights": load_json(WEIGHTS, {}),
                               "buckets": {k: {"section": v[0], "name": v[1]} for k, v in BUCKETS.items()},
                               "x_status": status.get("x-fxtwitter")})
        # 静态文件
        if path in ("/", "/index.html"):
            path = "/index.html"
        f = (SITE / path.lstrip("/")).resolve()
        if SITE.resolve() not in f.parents or not f.is_file():
            return self._err(404, "not found")
        return self._send(200, f.read_bytes(), TYPES.get(f.suffix, "application/octet-stream"))

    # ---- POST ----
    def do_POST(self):
        # 只接受本页发出的请求：Host 必须是本机，且带自定义头（别的网站跨域发不了）
        if not self._host_ok() or self.headers.get("X-InfoBrief") != "1":
            return self._err(403, "forbidden")
        path = urlparse(self.path).path
        body = self._body()
        if path == "/api/feedback":
            date, item_id, vote = body.get("date", ""), body.get("item_id", ""), body.get("vote", "")
            if not DATE_RE.match(date) or vote not in ("up", "down", "none") or not re.match(r"^[a-z]\d{1,2}$", item_id):
                return self._err(400, "参数不对")
            brief = load_json(BRIEFS / f"{date}.json")
            it = find_item(brief or {}, item_id)
            if not it:
                return self._err(404, "找不到这条")
            reasons = body.get("reasons") or []
            if not isinstance(reasons, list) or len(reasons) > 10 or \
                    not all(isinstance(x, str) and 0 < len(x.strip()) <= 40 for x in reasons):
                return self._err(400, "原因格式不对：最多 10 个，每个 40 字以内")
            reasons = [x.strip() for x in reasons] if vote in ("up", "down") else []
            custom_new = [x for x in reasons if x not in FEEDBACK_REASONS.get(vote, [])]
            rec = {"at": now().isoformat(timespec="seconds"), "date": date, "item_id": item_id,
                   "vote": vote, "note": str(body.get("note", ""))[:300], "reasons": reasons,
                   "bucket": it.get("bucket"), "wildcard": bool(it.get("wildcard")),
                   "title": it.get("title"),
                   "sources": [s.get("source_id") or s.get("name") for s in it.get("sources", [])]}
            with LOCK:
                append_jsonl(FEEDBACK, rec)
                if custom_new:  # 自己写过的原因记下来，下次也弹出来（每种最多记 10 个，新的在前）
                    custom = load_json(CUSTOM_REASONS, {}) or {}
                    lst = [x for x in custom.get(vote, []) if x not in custom_new]
                    custom[vote] = (custom_new + lst)[:10]
                    save_json(CUSTOM_REASONS, custom)
            return self._json({"ok": True})
        if path == "/api/marks":
            # {date, ids: [...], read: true/false} 标已读或取消；{date, ids: [...], star: true/false} 收藏或取消
            date, ids = body.get("date", ""), body.get("ids")
            if not DATE_RE.match(date) or not isinstance(ids, list) or not 0 < len(ids) <= 60 \
                    or not all(isinstance(x, str) and ITEM_RE.match(x) for x in ids):
                return self._err(400, "参数不对")
            read, star = body.get("read"), body.get("star")
            if not isinstance(read, bool) and not isinstance(star, bool):
                return self._err(400, "要给 read 或 star（true/false）")
            brief = load_json(BRIEFS / f"{date}.json") or {}
            if any(find_item(brief, x) is None for x in ids):
                return self._err(404, "找不到这条")
            with LOCK:
                m = load_marks()
                if isinstance(read, bool):
                    cur = [x for x in m["read"].get(date, []) if x not in ids]
                    m["read"][date] = cur + list(dict.fromkeys(ids)) if read else cur
                if isinstance(star, bool):
                    m["stars"] = [s for s in m["stars"] if not (s.get("date") == date and s.get("id") in ids)]
                    if star:
                        at = now().isoformat(timespec="seconds")
                        m["stars"] += [{"date": date, "id": x, "at": at} for x in dict.fromkeys(ids)]
                save_json(MARKS, m)
            return self._json({"ok": True, "date": date, "read": m["read"].get(date, []),
                               "stars": [s["id"] for s in m["stars"] if s.get("date") == date],
                               "stars_total": len(m["stars"])})
        m = re.match(r"^/api/sources/([a-z0-9-]+)$", path)
        if m and ID_RE.match(m.group(1)):
            enabled = body.get("enabled")
            if not isinstance(enabled, bool):
                return self._err(400, "enabled 要是 true/false")
            with LOCK:
                cfg = load_json(SOURCES, {})
                hit = next((s for s in cfg.get("sources", []) if s["id"] == m.group(1)), None)
                if not hit:
                    return self._err(404, "没有这个信源")
                hit["enabled"] = enabled
                save_json(SOURCES, cfg)
            return self._json({"ok": True, "id": m.group(1), "enabled": enabled})
        return self._err(404, "not found")


def main():
    srv = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"简报网页：http://{HOST}:{PORT}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
