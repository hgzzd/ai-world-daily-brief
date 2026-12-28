#!/usr/bin/env python3
"""读原文正文，并记下读过的链接：卡片的"原文"和导读只能用读过的链接。

  python3 scripts/fetch_article.py <网址> [--chars 9000]     读一篇，打印正文前 N 字
  python3 scripts/fetch_article.py --picked [--chars 3000]  读今天入选的全部事件的原文（并行），每个打印前 N 字

--picked 时每个事件按这个顺序挑链接，读到正文（≥ 800 字）就停：
汇总信源里带的原文链接 → 一手 → 独立分析 → 新闻报道。跳过 Google 新闻跳转、Techmeme / HN 页面、X 推文和预测市场
（推文和市场的内容候选里已经有了）。
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import hashlib
import html
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (  # noqa: E402
    ARTICLES, CANDIDATES, DRAFTS, append_jsonl, is_paywalled, load_json, now, today,
)
from fetch import get  # noqa: E402
from prescreen import title_tokens  # noqa: E402

SKIP = {"script", "style", "nav", "footer", "header", "aside", "form", "noscript", "svg", "figure", "button"}
KEEP = {"p", "h1", "h2", "h3", "li", "blockquote", "pre"}
FULL_CHARS = 800  # 正文少于这么多字，多半是付费墙或没抓全
TYPE_RANK = {"一手": 0, "独立分析": 1, "精选": 2, "前瞻": 3, "社媒": 4}
SKIP_HOSTS = ("news.google.com", "techmeme.com", "news.ycombinator.com", "x.com", "twitter.com",
              "polymarket.com", "tldr.tech")


class Extract(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip = 0
        self.article = 0
        self.cur: list[str] | None = None
        self.para = 0  # 有的网站（纽约时报中文网）用 <div class="article-paragraph"> 当段落：记住套了几层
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
        elif tag == "div" and self.para:
            self.para += 1
        elif tag == "div" and not self.skip and self.cur is None and re.search(
                r"(^|\s)[\w-]*paragraph(\s|$)", dict(attrs).get("class") or ""):
            self.para, self.cur = 1, []
        elif tag in KEEP and not self.skip and not self.para:
            self.cur = []

    def handle_endtag(self, tag):
        if tag in SKIP and self.skip:
            self.skip -= 1
        elif tag in ("article", "main") and self.article:
            self.article -= 1
        elif tag == "title":
            self.in_title = False
        elif tag == "div" and self.para:
            self.para -= 1
            if not self.para:
                self.flush(tag)
        elif tag in KEEP and self.cur is not None and not self.para:
            self.flush(tag)

    def flush(self, tag):
        if self.cur is not None:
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


def reading_minutes(body: str) -> tuple[int, str]:
    """估计阅读时长和语言：中文每分钟 500 字，英文每分钟 230 词。"""
    cjk = len(re.findall(r"[一-鿿]", body))
    words = len(re.findall(r"[A-Za-z0-9'’]+", body))
    return max(1, round(cjk / 500 + words / 230)), ("zh" if cjk > words else "en")


def read(url: str, date: str) -> dict:
    """读一篇原文，存下正文。返回 {url, title, body, chars, minutes, lang, partial, paywall, file}；读不到抛异常。"""
    if not re.match(r"^https?://", url):
        raise ValueError("只接受 http/https 网址")
    if re.match(r"^https?://news\.google\.com/", url):
        raise ValueError("这是 Google 新闻的跳转链接，读不到原文。改用同一事件里其他来源的链接")
    raw = get(url, timeout=25)
    p = Extract()
    p.feed(raw.decode("utf-8", errors="replace"))
    paras = p.art if sum(map(len, p.art)) > 600 else p.all
    body = "\n\n".join(paras)
    title = html.unescape(p.title).strip()
    folder = ARTICLES / date
    folder.mkdir(parents=True, exist_ok=True)
    fname = hashlib.sha1(url.encode("utf-8")).hexdigest()[:16] + ".txt"
    (folder / fname).write_text(f"{title}\n\n{body}"[:60000], encoding="utf-8")
    minutes, lang = reading_minutes(body)
    return {"url": url, "title": title, "body": body, "chars": len(body), "minutes": minutes, "lang": lang,
            "partial": len(body) < FULL_CHARS, "paywall": is_paywalled(url), "file": f"{date}/{fname}"}


def record(r: dict, date: str, event: str | None = None) -> None:
    row = {k: r[k] for k in ("url", "title", "chars", "minutes", "lang", "partial", "paywall", "file")}
    if event:
        row["event"] = event
    append_jsonl(ARTICLES / f"{date}.jsonl", dict(at=now().isoformat(timespec="seconds"), **row))


def note(r: dict) -> str:
    bits = [f"正文 {r['chars']} 字", f"约 {r['minutes']} 分钟"]
    if r.get("standin"):
        bits.insert(0, f"替代原文，{r['standin']}的报道；先核对是不是同一件事，不是就当没读到")
    if r["paywall"]:
        bits.append("付费网站")
    if r["partial"]:
        bits.append("可能只抓到开头")
    return "，".join(bits)


def candidate_urls(ids: list[str], by_id: dict) -> list[str]:
    """一个事件可以当原文的链接，按优先级排好。"""
    cands = [by_id[c] for c in ids if c in by_id]
    urls = [(c.get("extra") or {}).get("original_url") for c in cands]
    for c in sorted(cands, key=lambda c: TYPE_RANK.get(c["type"], 5)):
        urls.append(c["link"])
    out = []
    for u in urls:
        host = urlparse(u or "").netloc.lower()
        if u and u not in out and not any(host == h or host.endswith("." + h) for h in SKIP_HOSTS):
            out.append(u)
    return out


def read_event(key: str, urls: list[str], date: str) -> tuple[str, dict | None, list[str]]:
    tried, best = [], None
    for u in urls[:5]:
        try:
            r = read(u, date)
        except Exception as e:  # noqa: BLE001
            tried.append(f"{u}（{type(e).__name__}）")
            continue
        tried.append(u)
        if best is None or r["chars"] > best["chars"]:
            best = r
        if not r["partial"]:
            break
    return key, best, tried


def standins(ids: list[str], by_id: dict, backup: list[dict]) -> list[dict]:
    """读不到原文时，找别家公开报道的同一件事：标题里一半以上的词出现在对方的标题和摘要里。最像的 2 篇。"""
    titles = [title_tokens(by_id[c]["title"]) for c in ids if c in by_id and by_id[c]["lang"] == "en"]
    pool = [c for c in list(by_id.values()) + backup if c["id" if "id" in c else "link"] not in ids
            and candidate_urls(["x"], {"x": {"type": "精选", **c}}) and not is_paywalled(c["link"])]
    scored = []
    for c in pool:
        text = title_tokens(f"{c['title']} {c['summary'][:200]}")
        best = max((len(t & text) / len(t) for t in titles if len(t & text) >= 3), default=0)
        if best >= 0.5:
            scored.append((best, c))
    return [c for _, c in sorted(scored, key=lambda x: -x[0])[:2]]


def read_events(date: str, keys: list[str], events: dict, by_id: dict) -> dict[str, tuple[dict | None, list[str]]]:
    """同时读几个事件的原文并记下来：key → (读到的原文或 None, 试过的网址)。"""
    with cf.ThreadPoolExecutor(max_workers=6) as ex:
        got = {k: (r, tried) for k, r, tried in
               ex.map(lambda k: read_event(k, candidate_urls(events[k]["ids"], by_id), date), keys)}
    backup = (load_json(CANDIDATES / f"{date}.json", {}) or {}).get("backup") or []
    for k in keys:
        r, tried = got[k]
        market = all((by_id.get(c) or {}).get("type") == "前瞻" for c in events[k]["ids"])
        if (r is None or r["partial"]) and not market:  # 没读到，或者只有开头：试试别家报道的同一件事
            for c in standins(events[k]["ids"], by_id, backup):
                _, alt, more = read_event(k, [c["link"]], date)
                tried += more
                if alt and not alt["partial"]:
                    r = dict(alt, standin=c["source"])
                    break
        if r:
            record(r, date, k)
        got[k] = (r, tried)
    return got


def picked_mode(date: str, chars: int) -> None:
    picked = load_json(DRAFTS / f"{date}.picked.json")
    scores = load_json(DRAFTS / f"{date}.scores.json")
    cand = load_json(CANDIDATES / f"{date}.json")
    if not picked or not scores or not cand:
        sys.exit("错误：先要有打分清单、入选清单（运行 pick.py）和候选清单")
    by_id = {c["id"]: c for c in cand["items"]}
    events = {e["key"]: e for e in scores["events"]}
    keys = picked["headlines"] + picked["ai"] + picked["world"]
    results = read_events(date, keys, events, by_id)
    ok = 0
    for k in keys:
        r, tried = results[k]
        label = picked["events"][k]["label"]
        print(f"\n## {k} {label}")
        if not r and not tried:
            print("没有可读的原文链接（只有推文、预测市场或跳转链接），用候选摘要写。")
            continue
        if not r:
            print("没读到原文，用候选摘要写。试过：" + "；".join(tried))
            continue
        ok += not r["partial"]
        print(f"原文：{r['url']}（{note(r)}）")
        print(f"标题：{r['title']}")
        print(r["body"][:chars])
    print(f"\n完成：{len(keys)} 个事件，{ok} 个读到了完整正文。卡片的 read_url 写上面\"原文：\"后面的网址。")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("url", nargs="?")
    ap.add_argument("--picked", action="store_true", help="读今天入选的全部事件的原文")
    ap.add_argument("--date", default=None)
    ap.add_argument("--chars", type=int, default=None)
    a = ap.parse_args()
    date = a.date or today()
    if a.picked:
        return picked_mode(date, a.chars or 3000)
    if not a.url:
        sys.exit("用法：fetch_article.py <网址> 或 fetch_article.py --picked")
    try:
        r = read(a.url, date)
    except Exception as e:  # noqa: BLE001
        sys.exit(f"读不到：{e}")
    record(r, date)
    print(f"# {r['title']}\n{a.url}\n{note(r)}\n")
    print(r["body"][: a.chars or 9000])


if __name__ == "__main__":
    main()
