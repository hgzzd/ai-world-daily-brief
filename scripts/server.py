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
    ASSESSMENTS, BRIEFS, BUCKETS, CUSTOM_REASONS, FEEDBACK, FEEDBACK_REASONS, RUN_STATUS, SITE,
    SOURCE_STATUS, SOURCES, WEEKLY, WEIGHTS, WEP, append_jsonl, load_json, load_pirs, now, read_jsonl,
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
