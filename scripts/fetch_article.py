#!/usr/bin/env python3
"""读一篇原文的正文（写深读时用），并记下读过的链接，深读里只能引用读过的链接。

  python3 scripts/fetch_article.py <网址> [--chars 9000]
"""
from __future__ import annotations

import argparse
import hashlib
import html
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ARTICLES, append_jsonl, now, today  # noqa: E402
from fetch import get  # noqa: E402

SKIP = {"script", "style", "nav", "footer", "header", "aside", "form", "noscript", "svg", "figure", "button"}
KEEP = {"p", "h1", "h2", "h3", "li", "blockquote", "pre"}


class Extract(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip = 0
        self.article = 0
        self.cur: list[str] | None = None
        self.title = ""
        self.in_title = False
        self.all: list[str] = []
        self.art: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in SKIP:
            self.skip += 1
        elif tag in ("article", "main"):
            self.article += 1
        elif tag == "title":
            self.in_title = True
        elif tag in KEEP and not self.skip:
            self.cur = []

    def handle_endtag(self, tag):
        if tag in SKIP and self.skip:
            self.skip -= 1
        elif tag in ("article", "main") and self.article:
            self.article -= 1
        elif tag == "title":
            self.in_title = False
        elif tag in KEEP and self.cur is not None:
            txt = re.sub(r"\s+", " ", "".join(self.cur)).strip()
            if len(txt) > 30 or (tag.startswith("h") and txt):
                (self.art if self.article else self.all).append(txt)
                if self.article:
                    self.all.append(txt)
            self.cur = None

    def handle_data(self, data):
        if self.in_title:
            self.title += data
        elif self.cur is not None and not self.skip:
            self.cur.append(data)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("--chars", type=int, default=9000)
    a = ap.parse_args()
    if not re.match(r"^https?://", a.url):
        sys.exit("只接受 http/https 网址")
    if re.match(r"^https?://news\.google\.com/", a.url):
        sys.exit("这是 Google 新闻的跳转链接，读不到原文。改用同一事件里其他来源的链接；"
                 "没有其他来源，就只用候选里的标题和摘要，别读原文。")
    try:
        raw = get(a.url, timeout=25)
    except Exception as e:  # noqa: BLE001
        sys.exit(f"读不到：{type(e).__name__}: {e}")
    text = raw.decode("utf-8", errors="replace")
    p = Extract()
    p.feed(text)
    paras = p.art if sum(map(len, p.art)) > 600 else p.all
    body = "\n\n".join(paras)
    title = html.unescape(p.title).strip()
    # 存下正文：build_brief.py 核对引句时要用
    folder = ARTICLES / today()
    folder.mkdir(parents=True, exist_ok=True)
    fname = hashlib.sha1(a.url.encode("utf-8")).hexdigest()[:16] + ".txt"
    (folder / fname).write_text(f"{title}\n\n{body}"[:60000], encoding="utf-8")
    append_jsonl(ARTICLES / f"{today()}.jsonl", {"at": now().isoformat(timespec="seconds"),
                                                  "url": a.url, "title": title, "chars": len(body),
                                                  "file": f"{today()}/{fname}"})
    print(f"# {title}\n{a.url}\n正文 {len(body)} 字{'（可能有付费墙或抓不全）' if len(body) < 800 else ''}\n")
    print(body[: a.chars])


if __name__ == "__main__":
    main()
