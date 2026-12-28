#!/usr/bin/env python3
"""抓取所有信源，生成当天的候选清单。只用 Python 标准库。

用法：
  python3 scripts/fetch.py             抓取上一期简报以来（至少 26 小时、最多 72 小时）的新内容，
                                       写 data/candidates/<日期>.json 和 .md
  python3 scripts/fetch.py --collect   白天定时收集：只抓 RSS 和 AIHOT，新条目追加到 data/pool/，不出候选清单。
                                       很多订阅只保留最近十几个小时，一天只抓一次会漏；正式抓取时会合并这里的条目
  python3 scripts/fetch.py --check     只检查每个信源通不通，打印表格，不写候选清单
  python3 scripts/fetch.py --only a,b  只抓指定的信源 id（调试用）
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import datetime as dt
import email.utils
import gzip
import hashlib
import html
import ipaddress
import json
import math
import re
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (  # noqa: E402
    BRIEFS, BUCKETS, CANDIDATES, COLLECT_STATUS, POOL, SEEN, SNAPSHOTS, SOURCE_HISTORY, SOURCE_STATUS,
    SOURCES, WEIGHTS, X_WATCHLIST, append_jsonl, load_json, now, read_jsonl, save_json, set_run_status, today,
)
import prescreen  # noqa: E402

CHECK_MODE = False  # --check 时为 True：网页比对只读不存底稿

FEED_UA = "Mozilla/5.0 (compatible; InfoBrief/0.1; personal feed reader)"
BROWSER_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
DEFAULT_MAX_ITEMS = 8
SUMMARY_CHARS = 320
COLLECT_KINDS = ("rss", "aihot")   # 白天收集哪几类：便宜、内容会滚走的
MAX_TITLES = 40                    # 每个信源最多几条只列标题的，信源里可以用 max_titles 单独设
POOL_KEEP_DAYS = 10                # 周报要回看上一周，多留几天
TWEET_RE = re.compile(
    r"https?://(?:www\.|mobile\.)?(?:x|twitter)\.com/([A-Za-z0-9_]{1,15})/status(?:es)?/(\d{5,25})")
POLY_SKIP_TAGS = {"sports", "nba", "nfl", "nhl", "mlb", "soccer", "tennis", "esports", "games",
                  "crypto prices", "up or down", "hide from new", "golf", "ufc", "f1", "cricket",
                  "basketball", "football", "hockey", "baseball", "boxing", "mma", "chess"}
POLY_SKIP_TITLE = re.compile(r"(up or down|price of|above \$|below \$| vs\.? |o/u|spread)", re.I)


# ---------- 网络 ----------

MAX_BYTES = 15 * 1024 * 1024  # 下载和解压后都不超过 15 MB
FAKE_IP_NET = ipaddress.ip_network("198.18.0.0/15")


def check_public_url(url: str) -> None:
    """只允许访问公网地址：拒绝本机、内网、链路本地等地址，防止被网页内容诱导去访问本机服务。"""
    u = urllib.parse.urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ValueError("只接受 http/https 网址")
    try:
        ipaddress.ip_address(u.hostname)
        literal_ip = True
    except ValueError:
        literal_ip = False
    try:
        infos = socket.getaddrinfo(u.hostname, u.port or (443 if u.scheme == "https" else 80),
                                   proto=socket.IPPROTO_TCP)
    except socket.gaierror as e:
        raise urllib.error.URLError(e) from e
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_global:
            continue
        if not literal_ip and ip in FAKE_IP_NET:  # 本机代理软件的 fake-ip 模式：域名被解析到这一段
            continue
        raise ValueError(f"拒绝访问本机或内网地址：{u.hostname}")


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_public_url(newurl)  # 每次跳转都再查一遍
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = urllib.request.build_opener(_SafeRedirect)


def _decompress(data: bytes, enc: str) -> bytes:
    if enc == "gzip" or data[:2] == b"\x1f\x8b":
        modes = [47]  # gzip
    elif enc == "deflate":
        modes = [15, -15]  # zlib 包装，或裸 deflate
    else:
        return data
    for wbits in modes:
        try:
            d = zlib.decompressobj(wbits)
            out = d.decompress(data, MAX_BYTES + 1)
        except zlib.error:
            continue
        if len(out) > MAX_BYTES or d.unconsumed_tail:
            raise ValueError("解压后超过 15 MB，放弃")
        return out
    raise ValueError("解压失败")


def _open(req: urllib.request.Request, timeout: int) -> bytes:
    check_public_url(req.full_url)
    with _OPENER.open(req, timeout=timeout) as r:
        data = r.read(MAX_BYTES + 1)
        enc = (r.headers.get("Content-Encoding") or "").lower()
    if len(data) > MAX_BYTES:
        raise ValueError("响应超过 15 MB，放弃")
    return _decompress(data, enc)


def _http_get(url: str, ua: str, timeout: int) -> bytes:
    # 网址里的汉字、空格要先转码（德国之声中文的链接就带汉字），已经转过的 % 不动
    url = urllib.parse.quote(url, safe="%/:=&?~#+!$,;'@()*[]")
    req = urllib.request.Request(url, headers={
        "User-Agent": ua,
        "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, "
                  "application/json;q=0.9, */*;q=0.8",
        "Accept-Encoding": "gzip, deflate",
        "Accept-Language": "en-US,en;q=0.9,zh-CN;q=0.8",
    })
    return _open(req, timeout)


def post_form(url: str, body: str, timeout: int = 20) -> bytes:
    req = urllib.request.Request(url, data=body.encode("utf-8"), method="POST", headers={
        "User-Agent": BROWSER_UA, "Accept-Encoding": "gzip, deflate",
        "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
    })
    return _open(req, timeout)


def get(url: str, timeout: int = 20) -> bytes:
    try:
        return _http_get(url, FEED_UA, timeout)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403, 406, 429):
            return _http_get(url, BROWSER_UA, timeout)
        raise
    except (urllib.error.URLError, TimeoutError, ConnectionError):
        return _http_get(url, FEED_UA, timeout)  # 网络抖动重试一次


# ---------- 解析 ----------

def localname(tag) -> str:
    tag = tag if isinstance(tag, str) else ""
    return tag.rsplit("}", 1)[-1].lower()


def raw_text(el) -> str:
    if el is None:
        return ""
    if len(el):  # Atom xhtml 内容：把子元素序列化
        parts = [el.text or ""]
        for ch in el:
            parts.append(ET.tostring(ch, encoding="unicode"))
        return "".join(parts)
    return el.text or ""


def parse_xml(data: bytes):
    if b"<!ENTITY" in data[:8192]:  # 防 XML 实体攻击：订阅源不需要自定义实体
        raise ValueError("拒绝解析带 <!ENTITY> 的 XML")
    try:
        return ET.fromstring(data)
    except ET.ParseError:
        txt = data.decode("utf-8", errors="replace")
        txt = re.sub(r"^\s*<\?xml[^>]*\?>", "", txt)
        txt = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", txt)
        txt = re.sub(r"&(?!(?:[a-zA-Z][a-zA-Z0-9]*|#\d+|#x[0-9a-fA-F]+);)", "&amp;", txt)

        def fix_entity(m):
            name = m.group(1)
            if name in ("amp", "lt", "gt", "quot", "apos"):
                return m.group(0)
            un = html.unescape(m.group(0))
            return un if un != m.group(0) else "&amp;" + name + ";"
        txt = re.sub(r"&([a-zA-Z][a-zA-Z0-9]*);", fix_entity, txt)
        return ET.fromstring(txt.encode("utf-8"))


def parse_date(s: str | None, naive_tz: dt.tzinfo = dt.timezone.utc) -> dt.datetime | None:
    if not s:
        return None
    s = s.strip()
    d = None
    try:
        d = email.utils.parsedate_to_datetime(s)
    except (TypeError, ValueError, IndexError):
        d = None
    if d is None:
        try:
            d = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            m = re.match(r"(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}(?::\d{2})?)", s)
            if m:
                try:
                    d = dt.datetime.fromisoformat(f"{m.group(1)}T{m.group(2)}")
                except ValueError:
                    d = None
            elif re.match(r"\d{4}-\d{2}-\d{2}$", s):
                d = dt.datetime.fromisoformat(s + "T12:00:00")
    if d is None:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=naive_tz)
    return d


def clean_text(s: str | None, limit: int | None = None) -> str:
    if not s:
        return ""
    s = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", s)
    s = re.sub(r"(?s)<[^>]+>", " ", s)
    s = html.unescape(s)
    s = re.sub(r"\s+", " ", s).strip()
    if limit and len(s) > limit:
        s = s[:limit].rstrip() + "…"
    return s


# 汇总类网站：条目链接指向它自己的页面，原文链接在描述里（第一个外部链接）
AGGREGATOR_HOSTS = {"www.techmeme.com", "techmeme.com"}
HREF_RE = re.compile(r'href\s*=\s*["\']([^"\']+)["\']', re.I)


def original_link(link: str, desc: str) -> str:
    """汇总条目的原文链接；不是汇总条目或找不到就返回空串。"""
    if urllib.parse.urlparse(link).netloc.lower() not in AGGREGATOR_HOSTS:
        return ""
    for href in HREF_RE.findall(desc or ""):
        href = html.unescape(href).strip()
        u = urllib.parse.urlparse(href)
        host = u.netloc.lower()
        # 跳过出版方首页（只有域名、没有具体文章路径的链接）
        if href.startswith("http") and host and host not in AGGREGATOR_HOSTS and u.path.strip("/"):
            return href
    return ""


def parse_feed(data: bytes, naive_tz: dt.tzinfo = dt.timezone.utc) -> list[dict]:
    root = parse_xml(data)
    out = []
    for el in root.iter():
        if localname(el.tag) not in ("item", "entry"):
            continue
        d: dict = {}
        dates: dict = {}
        for ch in el:
            ln = localname(ch.tag)
            if ln == "title":
                d["title"] = clean_text("".join(ch.itertext()))
            elif ln == "link":
                href = ch.get("href")
                rel = ch.get("rel", "alternate")
                if href:
                    if rel == "alternate":
                        d.setdefault("link", href)
                    elif rel not in ("self", "replies", "edit", "enclosure"):
                        d.setdefault("link_fallback", href)
                elif (ch.text or "").strip():
                    d.setdefault("link", ch.text.strip())
            elif ln in ("guid", "id"):
                d.setdefault("guid", (ch.text or "").strip())
            elif ln in ("description", "summary"):
                d.setdefault("summary_raw", raw_text(ch))
            elif ln in ("encoded", "content"):
                d["content_raw"] = raw_text(ch)
            elif ln in ("pubdate", "published", "updated", "date", "issued", "created"):
                dates.setdefault(ln, (ch.text or "").strip())
            elif ln == "source" and ch.get("url"):  # Google 新闻等聚合源：原文出自哪家
                d["publisher_url"] = ch.get("url")
                d["publisher"] = clean_text("".join(ch.itertext()))
        link = d.get("link") or d.get("link_fallback") or ""
        if not link and d.get("guid", "").startswith("http"):
            link = d["guid"]
        pub = None
        for k in ("published", "pubdate", "date", "issued", "created", "updated"):
            pub = parse_date(dates.get(k), naive_tz)
            if pub:
                break
        summary_src = d.get("summary_raw") or d.get("content_raw") or ""
        extra = ({"publisher": d.get("publisher", ""), "publisher_url": d["publisher_url"]}
                 if d.get("publisher_url") else {})
        orig = original_link(link, summary_src)
        if orig:
            extra["original_url"] = orig
        out.append({
            "title": d.get("title") or "",
            "link": link.strip(),
            "summary": summary_src,
            "published": pub,
            "raw": (d.get("summary_raw") or "") + " " + (d.get("content_raw") or "") + " " + link,
            "extra": extra,
        })
    return out


# ---------- 各类信源 ----------

CN_TZ = dt.timezone(dt.timedelta(hours=8))


ANCHOR_RE = re.compile(r"""<a\b[^>]*href\s*=\s*["']([^"']+)["'][^>]*>(.*?)</a>""", re.S | re.I)


def plain_title(t: str) -> str:
    """只留字母、数字和汉字，用来比两个标题是不是同一个。"""
    return re.sub(r"[\W_]+", "", clean_text(prescreen.SUFFIX.sub("", t))).lower()


def direct_links(src: dict) -> dict[str, str]:
    """网站自己的列表页（list_urls）上，标题 → 文章地址。Google 新闻只给跳转链接，靠它换成能读的原文地址。"""
    out: dict[str, str] = {}
    for i, u in enumerate(src["list_urls"]):
        if i:
            time.sleep(src.get("crawl_delay", 1))  # 同一个网站别连着抓
        try:
            page = get(u).decode("utf-8", errors="replace")
        except Exception:  # noqa: BLE001  列表页抓不到，不影响订阅本身
            continue
        for href, text in ANCHOR_RE.findall(page):
            t = plain_title(text)
            if len(t) >= 10:
                out.setdefault(t, urllib.parse.urljoin(u, html.unescape(href)))
    return out


def fetch_rss(src: dict, cutoff: dt.datetime) -> list[dict]:
    # 中文站不带时区的时间按北京时间算
    out = parse_feed(get(src["url"]), CN_TZ if src.get("lang") == "zh" else dt.timezone.utc)
    if src.get("list_urls") and not CHECK_MODE:
        links = direct_links(src)
        for e in out:
            t = plain_title(e["title"])
            u = links.get(t) or (next((u for k, u in links.items() if t in k), None) if len(t) >= 10 else None)
            if u:
                e["extra"].update(original_url=u, direct=True)
    return out


def fetch_hn(src: dict, cutoff: dt.datetime) -> list[dict]:
    ts = int(cutoff.timestamp())
    url = (f"{src['url']}?tags=story&numericFilters=created_at_i>{ts},points>60"
           f"&hitsPerPage=100")
    d = json.loads(get(url))
    hits = sorted(d.get("hits", []), key=lambda h: h.get("points") or 0, reverse=True)
    out = []
    for h in hits:
        disc = f"https://news.ycombinator.com/item?id={h.get('objectID')}"
        link = h.get("url") or disc
        pts, com = h.get("points") or 0, h.get("num_comments") or 0
        out.append({
            "title": h.get("title") or "",
            "link": link,
            "summary": f"HN {pts} 分，{com} 条评论。讨论页：{disc}",
            "published": parse_date(h.get("created_at")),
            "raw": link,
            "extra": {"points": pts, "comments": com, "discussion": disc},
        })
    return out


def fetch_hf_papers(src: dict, cutoff: dt.datetime) -> list[dict]:
    d = json.loads(get(src["url"] + "?limit=100"))
    papers = []
    for row in d:
        p = row.get("paper") or {}
        pid = p.get("id")
        if not pid:
            continue
        papers.append({
            "title": row.get("title") or p.get("title") or "",
            "link": f"https://huggingface.co/papers/{pid}",
            "summary": (p.get("summary") or row.get("summary") or ""),
            "published": parse_date(row.get("publishedAt") or p.get("publishedAt")),
            "raw": "",
            "extra": {"upvotes": p.get("upvotes") or 0, "arxiv": f"https://arxiv.org/abs/{pid}"},
            "_score": p.get("upvotes") or 0,
        })
    papers.sort(key=lambda x: x["_score"], reverse=True)
    for x in papers:
        x["summary"] = f"（{x['extra']['upvotes']} 人点赞）" + x["summary"]
        x.pop("_score", None)
    return papers


def fetch_polymarket(src: dict, cutoff: dt.datetime) -> list[dict]:
    url = (src["url"] + "?active=true&closed=false&archived=false&order=volume24hr"
           "&ascending=false&limit=25&offset=")
    events, have = [], set()  # 一次取 100 个会超过 15 MB，分 4 页取；翻页时排名会变，按 slug 去重
    for offset in range(0, 100, 25):
        page = json.loads(get(url + str(offset)))
        events += [ev for ev in page if ev.get("slug") not in have]
        have |= {ev.get("slug") for ev in page}
        if len(page) < 25:
            break
    picked = []
    for ev in events:
        title = ev.get("title") or ""
        tags = {(t.get("label") or "").lower() for t in (ev.get("tags") or [])}
        if tags & POLY_SKIP_TAGS or POLY_SKIP_TITLE.search(title):
            continue
        best = None
        for m in ev.get("markets") or []:
            if m.get("closed"):
                continue
            try:
                prices = json.loads(m.get("outcomePrices") or "[]")
                outcomes = json.loads(m.get("outcomes") or "[]")
                p = float(prices[0]) if prices else None
            except (ValueError, TypeError):
                continue
            if p is None:
                continue
            ch = float(m.get("oneDayPriceChange") or 0)
            vol = float(m.get("volume24hr") or 0)
            key = (abs(ch) if vol >= 20000 else 0, vol)
            if best is None or key > best[0]:
                best = (key, m, p, ch, vol, outcomes[0] if outcomes else "Yes")
        if not best:
            continue
        _, m, p, ch, mvol, outcome = best
        ev_vol = float(ev.get("volume24hr") or 0)
        if not (ev_vol >= 300000 or (abs(ch) >= 0.08 and mvol >= 50000)):
            continue
        q = m.get("question") or title
        summary = (f"市场问题：{q}。「{outcome}」当前概率 {p * 100:.0f}%，"
                   f"过去 24 小时变化 {ch * 100:+.0f} 个百分点；"
                   f"整个事件 24 小时成交 {ev_vol / 1e6:.2f} 百万美元。")
        picked.append({
            "title": title,
            "link": f"https://polymarket.com/event/{ev.get('slug')}",
            "summary": summary,
            "published": now(),
            "raw": "",
            "extra": {"prob": round(p, 3), "change_24h": round(ch, 3), "volume_24h": round(ev_vol)},
            "_rank": abs(ch) * math.log10(max(ev_vol, 10)),
        })
    picked.sort(key=lambda x: x["_rank"], reverse=True)
    for x in picked:
        x.pop("_rank", None)
    return picked


BLOCK_TAGS = re.compile(r"(?i)</?(?:p|div|li|h[1-6]|tr|td|th|br|section|article|header|table|ul|ol|"
                        r"dd|dt|pre|blockquote|time)\b[^>]*>")


def page_lines(data: bytes) -> list[str]:
    """把网页变成去重后的文字行，用来和上次的底稿比对。"""
    s = data.decode("utf-8", errors="replace")
    s = re.sub(r"(?is)<(script|style|noscript|svg|nav|footer|template)\b[^>]*>.*?</\1>", " ", s)
    s = BLOCK_TAGS.sub("\n", s)
    s = re.sub(r"(?s)<[^>]+>", " ", s)
    s = html.unescape(s)
    lines, seen = [], set()
    for ln in s.split("\n"):
        ln = re.sub(r"\s+", " ", ln).strip()
        if len(ln) >= 4 and ln not in seen:
            seen.add(ln)
            lines.append(ln)
    return lines


NOISE_RES = [
    re.compile(r"^[\W\d_]+$"),  # 没有字母和汉字：纯数字、纯符号
    re.compile(r"(?i)(publish\s*date|last\s*(updated|modified)|updated?\s*(at|on)?|modified|"
               r"更新时间|发布时间|更新于|发布于)\s*[:：]?\s*\d"),
    re.compile(r"(?i)^\(?\s*[\d,.]+\s*(万|k|m)?\s*(人评价|人读过|人想读|人在读|次阅读|阅读|浏览|评论|"
               r"views?|reads?|stars?|likes?|comments?|votes?|downloads?)\s*\)?$"),
    re.compile(r"^\d{4}\s*[-/年.]\s*\d{1,2}\s*[-/月.]\s*\d{1,2}\s*日?(\s*\d{1,2}:\d{2}(:\d{2})?)?$"),
    re.compile(r"(?i)^(copyright|©|\(c\)|版权所有|备案号|ICP)"),
    re.compile(r"(?i)produced by .*cms|网站群内容管理系统"),
]
NUM_RUN = re.compile(r"\d[\d,.]*")


def is_noise(line: str, src: dict) -> bool:
    if any(r.search(line) for r in NOISE_RES):
        return True
    return any(re.search(p, line) for p in src.get("ignore", []))


def fetch_page_diff(src: dict, cutoff: dt.datetime) -> list[dict]:
    """网页比对：抓官方页面（价格页、更新日志、公告页），和上次存的底稿比，有新增内容就出一条候选。
    第一次运行只存底稿，不出候选。
    去噪：纯数字、时间戳、评价人数这类行不算；一行里只有数字变了也不算，
    除非信源设了 numbers_matter（价格页），那时写成"旧 → 新"。"""
    lines = page_lines(get(src["url"], timeout=25))
    if len(lines) < src.get("min_lines", 15):
        raise ValueError(f"只读到 {len(lines)} 行文字，页面可能靠脚本渲染，不适合网页比对")
    if CHECK_MODE:
        return [{"title": f"页面可读，{len(lines)} 行文字", "link": src["url"] + "#check",
                 "summary": " / ".join(lines[:3]), "published": now(), "raw": "", "extra": {}}]
    snap = SNAPSHOTS / f"{src['id']}.txt"
    old = snap.read_text("utf-8").split("\n") if snap.exists() else None
    snap.parent.mkdir(parents=True, exist_ok=True)
    snap.write_text("\n".join(lines), "utf-8")
    if old is None:
        return []
    old_set, new_set = set(old), set(lines)
    old_by_sig: dict[str, str] = {}
    for ln in old:
        old_by_sig.setdefault(NUM_RUN.sub("#", ln), ln)
    added, changed = [], []
    for ln in lines:
        if ln in old_set or is_noise(ln, src):
            continue
        prev = old_by_sig.get(NUM_RUN.sub("#", ln))
        if prev is not None and prev not in new_set:  # 同一行只有数字变了
            if src.get("numbers_matter"):
                changed.append(f"{prev} → {ln}")
            continue
        added.append(ln)
    removed = sum(1 for ln in old if ln not in new_set and not is_noise(ln, src))
    if not added and not changed:
        return []
    digest = hashlib.sha1("\n".join(changed + added).encode("utf-8")).hexdigest()[:10]
    note = "页面大改，可能只是改版。" if len(added) > 0.6 * len(lines) else ""
    head = (changed or added)[0]
    parts = []
    if changed:
        parts.append(f"数字变化 {len(changed)} 处：" + " / ".join(changed[:10]))
    if added:
        parts.append(f"新增 {len(added)} 行：" + " / ".join(added[:15]))
    return [{
        "title": f"{src['name']} 有更新：{head[:90]}",
        "link": f"{src['url']}#diff-{digest}",
        "summary": f"{note}删掉 {removed} 行。" + "；".join(parts),
        "published": now(), "raw": "",
        "extra": {"added_lines": len(added), "changed_lines": len(changed), "removed_lines": removed,
                  "page": src["url"]},
    }]


HF_VARIANT = re.compile(r"(?i)[-_.](fp8|fp4|bf16|nvfp4|int[48]|nf4|gguf|awq|gptq|mlx|onnx|[468]bit|quant)$")  # 同一个模型的压缩版


def _hf_item(m: dict, pub) -> dict:
    mid = m.get("id") or m.get("modelId") or ""
    return {
        "title": f"{mid}（{m.get('pipeline_tag') or '模型'}）",
        "link": f"https://huggingface.co/{mid}",
        "summary": (f"{m.get('likes') or 0} 人点赞，{m.get('downloads') or 0:,} 次下载；"
                    f"创建于 {(m.get('createdAt') or '')[:10]}。"),
        "published": pub, "raw": "",
        "extra": {"likes": m.get("likes") or 0, "downloads": m.get("downloads") or 0},
    }


def fetch_hf_models(src: dict, cutoff: dt.datetime) -> list[dict]:
    """Hugging Face 模型：给了 authors 就看这些机构新上传的模型；否则看全站热门。"""
    base = "https://huggingface.co/api/models"
    if src.get("authors"):
        out = []
        for a in src["authors"]:
            url = f"{base}?author={urllib.parse.quote(a)}&sort=createdAt&direction=-1&limit=20"
            new = [_hf_item(m, parse_date(m.get("createdAt"))) for m in json.loads(get(url))
                   if not HF_VARIANT.search(m.get("id") or "")]
            # 有的机构一天传十几个：每家只留时间窗里点赞最多的 3 个，别把别家挤掉
            new.sort(key=lambda e: (bool(e["published"] and e["published"] >= cutoff), e["extra"]["likes"]), reverse=True)
            out += new[:3]
        return out
    return [_hf_item(m, now()) for m in json.loads(get(f"{base}?sort=trendingScore&direction=-1&limit=30"))]


def fetch_github_trending(src: dict, cutoff: dt.datetime) -> list[dict]:
    """GitHub 今日热门仓库，按今天新增星数排序。"""
    page = get(src["url"], timeout=25).decode("utf-8", errors="replace")
    out = []
    for art in re.findall(r'(?s)<article class="Box-row">(.*?)</article>', page):
        m = re.search(r'(?s)<h2[^>]*>.*?href="/([^"/\s]+/[^"/\s]+)"', art)
        if not m:
            continue
        repo = m.group(1)
        dm = re.search(r"(?s)<p[^>]*>(.*?)</p>", art)
        desc = clean_text(dm.group(1)) if dm else ""
        sm = re.search(r"([\d,]+)\s+stars?\s+today", art)
        stars = int(sm.group(1).replace(",", "")) if sm else 0
        lm = re.search(r'itemprop="programmingLanguage">([^<]+)<', art)
        lang = f"，{lm.group(1).strip()}" if lm else ""
        out.append({"title": f"{repo}：{desc[:90]}" if desc else repo,
                    "link": f"https://github.com/{repo}",
                    "summary": f"今天新增 {stars:,} 星{lang}。{desc}",
                    "published": now(), "raw": "", "extra": {"stars_today": stars}})
    out.sort(key=lambda x: x["extra"]["stars_today"], reverse=True)
    if not out:
        raise ValueError("页面结构变了，没解析出仓库")
    return out


def fetch_aihot(src: dict, cutoff: dt.datetime) -> list[dict]:
    """AIHOT（aihot.news）的精选，只当线索：链接用原文地址；标题和摘要是模型写的中文，标 ai_text，不能当原话引用。
    它常在原文发布几小时后才选出来，所以时间窗口按它发现的时间算（window_at），发布时间照实写。"""
    out = []
    for it in json.loads(get(src["url"])).get("items") or []:
        links = it.get("links") or {}
        link = links.get("original") or ""
        if not link:
            continue
        pub, found = parse_date(it.get("publishedAt")), parse_date(it.get("discoveredAt"))
        if pub and pub < cutoff - dt.timedelta(hours=48):
            continue
        out.append({
            "title": it.get("title") or it.get("originalTitle") or "",
            "link": link, "summary": it.get("summary") or "", "published": pub,
            "window_at": max(pub, found) if pub and found else pub or found, "raw": link,
            "source_name": f"{(it.get('source') or {}).get('name') or '来源未知'}（经 AIHOT）",
            "extra": {"ai_text": True, "original_title": it.get("originalTitle") or "", "aihot_url": links.get("aihot") or ""},
        })
    return out


FETCHERS = {"rss": fetch_rss, "aihot": fetch_aihot, "hn": fetch_hn, "hf_papers": fetch_hf_papers,
            "polymarket": fetch_polymarket, "page_diff": fetch_page_diff,
            "hf_models": fetch_hf_models, "github_trending": fetch_github_trending}


# ---------- 推文补全（FxTwitter） ----------

def fetch_tweet(handle: str, tid: str) -> dict | None:
    try:
        d = json.loads(get(f"https://api.fxtwitter.com/{handle}/status/{tid}", timeout=15))
    except Exception:
        return None
    t = d.get("tweet") or d.get("status")
    if not t or not t.get("text"):
        return None
    return t


def load_watchlist() -> dict[str, dict]:
    """X 关注名单：小写 handle -> 账号信息（name、official）。"""
    cfg = load_json(X_WATCHLIST, {}) or {}
    return {a["handle"].lower(): a for a in cfg.get("accounts", []) if a.get("handle")}


def tweet_id(link: str) -> str:
    m = TWEET_RE.match(link or "")
    return m.group(2) if m else ""


def enrich_tweets(raw_texts: list[str], cutoff: dt.datetime, limit: int = 15,
                  watch_cap: int = 40, keep: dict[str, str] | None = None) -> tuple[list[dict], dict]:
    """从信源正文里找推文链接，用 FxTwitter 补全。关注名单上的账号单独计数、全部保留；
    其他账号最多补全 60 条，按互动量留前 limit 条。keep（推文编号 → 账号）是 AIHOT 选中的，也全部保留。"""
    watch = load_watchlist()
    keep = keep or {}
    ids: dict[str, str] = dict(keep)
    n_other = n_watch = 0
    for txt in raw_texts:
        for h, tid in TWEET_RE.findall(txt or ""):
            hl = h.lower()
            if tid in ids or hl in ("i", "intent", "share", "home"):
                continue
            if hl in watch and n_watch < watch_cap:
                ids[tid] = h
                n_watch += 1
            elif hl not in watch and n_other < 60:
                ids[tid] = h
                n_other += 1
    status = {"found": len(ids), "watch_found": n_watch, "fetched": 0, "kept": 0, "watch_kept": 0, "error": ""}
    if not ids:
        return [], status
    tweets = []
    with cf.ThreadPoolExecutor(max_workers=6) as ex:
        futs = {ex.submit(fetch_tweet, h, tid): tid for tid, h in ids.items()}
        for f in cf.as_completed(futs):
            t = f.result()
            if t:
                tweets.append(t)
    status["fetched"] = len(tweets)
    if ids and not tweets:
        status["error"] = "FxTwitter 全部请求失败"
    tweet_cutoff = cutoff - dt.timedelta(hours=24)
    out = []
    for t in tweets:
        ts = t.get("created_timestamp")
        pub = dt.datetime.fromtimestamp(ts, dt.timezone.utc) if ts else parse_date(t.get("created_at"))
        if pub and pub < tweet_cutoff:
            continue
        a = t.get("author") or {}
        likes, rts, reps = t.get("likes") or 0, t.get("retweets") or 0, t.get("replies") or 0
        handle = a.get("screen_name") or ""
        text = clean_text(t.get("text"))
        w = watch.get(handle.lower())
        is_watch = w is not None
        out.append({
            "type": "一手" if w and w.get("official") else "社媒",
            "title": clean_text(text, 110),
            "link": t.get("url") or f"https://x.com/{handle}/status/{t.get('id')}",
            "summary": (f"{text}（@{handle}，{a.get('followers', 0):,} 粉丝；"
                        f"{likes:,} 赞，{rts:,} 转发，{reps:,} 回复）"),
            "published": pub,
            "lang": "zh" if (t.get("lang") or "").startswith("zh") else "en",
            "source_name": (f"X @{handle}（关注名单 · {w.get('name') or handle}，经 FxTwitter）" if is_watch
                            else f"X @{handle}（经 FxTwitter）"),
            "extra": {"likes": likes, "retweets": rts, "replies": reps,
                      "followers": a.get("followers", 0), "watchlist": is_watch},
            "_eng": likes + 2 * rts + reps,
            "_keep": is_watch or str(t.get("id") or "") in keep,
        })
    out.sort(key=lambda x: x["_eng"], reverse=True)
    watched = [x for x in out if x["extra"]["watchlist"]]
    out = [x for x in out if x["_keep"]] + [x for x in out if not x["_keep"]][:limit]
    for x in out:
        x.pop("_eng", None)
        x.pop("_keep", None)
    status["kept"] = len(out)
    status["watch_kept"] = len(watched)
    return out, status


# ---------- 主流程 ----------

def run_source(src: dict, cutoff: dt.datetime):
    fn = FETCHERS.get(src.get("kind", "rss"))
    if not fn:
        return src, None, f"未知类型 {src.get('kind')}"
    try:
        return src, fn(src, cutoff), ""
    except Exception as e:  # noqa: BLE001
        return src, None, f"{type(e).__name__}: {str(e)[:160]}"


def run_all(sources: list[dict], cutoff: dt.datetime) -> list[tuple]:
    """抓全部信源。没抓到的隔 20 秒慢一点再抓一遍：网络一抖常常几十个一起失败，过一会儿就好。"""
    with cf.ThreadPoolExecutor(max_workers=12) as ex:
        results = list(ex.map(lambda s: run_source(s, cutoff), sources))
    again = [i for i, (_, _, err) in enumerate(results) if err and not re.search(r"HTTP Error 40[134]", err)]
    if again and len(again) < len(sources):  # 全都失败是断网，不用等
        time.sleep(20)
        with cf.ThreadPoolExecutor(max_workers=4) as ex:
            for i, res in zip(again, ex.map(lambda i: run_source(sources[i], cutoff), again)):
                results[i] = res
    return results


def thin_titles(items: list[dict], caps: dict[str, int]) -> list[dict]:
    """只列标题的条目，每个信源最多留 max_titles 条：按时间均匀地留，早上和晚上的都看得到。
    两家以上在报的不在这里删（它们已经升为全文，或者是给归组用的后备）。"""
    by: dict[str, list[dict]] = {}
    for it in items:
        if it["title_only"] and it["cluster_size"] < 2:
            by.setdefault(it["source_id"], []).append(it)
    drop = set()
    for sid, lst in by.items():
        cap = caps.get(sid, MAX_TITLES)
        if len(lst) > cap:
            lst.sort(key=lambda x: x["published"] or "")
            keep = {round(i * (len(lst) - 1) / max(cap - 1, 1)) for i in range(cap)}
            drop |= {id(it) for i, it in enumerate(lst) if i not in keep}
    return [it for it in items if id(it) not in drop]


def fmt_age(hours: float | None) -> str:
    if hours is None:
        return "时间未知"
    if hours < 1:
        return f"{int(hours * 60)} 分钟前"
    if hours < 48:
        return f"{hours:.0f} 小时前"
    return f"{hours / 24:.0f} 天前"


def link_key(link: str) -> str:
    """同一篇文章的不同写法（www、末尾斜杠、跟踪参数）算同一个链接；推文按编号。"""
    if tweet_id(link):
        return "x:" + tweet_id(link)
    u = urllib.parse.urlparse(link or "")
    q = [(k, v) for k, v in urllib.parse.parse_qsl(u.query) if not re.match(r"(?i)utm_|ref$|source$|smid$|oc$", k)]
    return (re.sub(r"^(www|m|mobile)\.", "", u.netloc.lower()) + u.path.rstrip("/")
            + ("?" + urllib.parse.urlencode(q) if q else ""))


def iso(d: dt.datetime | None) -> str | None:
    return d.isoformat(timespec="seconds") if d else None


def load_pool(since: dt.datetime) -> dict[str, list[dict]]:
    """读 since 以来收集到的条目：信源 id → 条目（跟抓取函数返回的格式一样）。"""
    out: dict[str, list[dict]] = {}
    for f in sorted(POOL.glob("*.jsonl")):
        if f.stem < (since - dt.timedelta(days=1)).date().isoformat():
            continue
        for row in read_jsonl(f):
            e = dict(row, published=parse_date(row.get("published")), raw=" ".join(row.get("tweets") or []))
            e["window_at"] = parse_date(row.get("window_at"))
            out.setdefault(row["source_id"], []).append(e)
    return out


def keep_diff(src: dict, entries: list[dict], collected: list[dict], t_now: dt.datetime) -> None:
    """网页比对一抓就更新底稿，同一处改动只会出现一次。存进 pool，免得这次没出成简报就丢了。"""
    have = {e["link"] for e in collected}
    for e in entries:
        if e["link"] not in have:
            append_jsonl(POOL / f"{today()}.jsonl", {
                "source_id": src["id"], "collected_at": iso(t_now), "title": e["title"], "link": e["link"],
                "summary": clean_text(e["summary"], src.get("summary_chars", SUMMARY_CHARS)),
                "published": iso(e["published"]), "extra": e["extra"]})


def collect(sources: list[dict]) -> None:
    """白天的定时收集。只追加 data/pool/<日期>.jsonl，不动 seen.json 和网页底稿。"""
    t_now = now()
    cutoff = t_now - dt.timedelta(hours=72)
    sources = [s for s in sources if s.get("kind", "rss") in COLLECT_KINDS]
    have = {(sid, e["link"]) for sid, es in load_pool(t_now - dt.timedelta(days=POOL_KEEP_DAYS)).items() for e in es}
    results = run_all(sources, cutoff)
    n, failed = 0, []
    path = POOL / f"{today()}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    for src, entries, err in results:
        if entries is None:
            failed.append({"id": src["id"], "name": src["name"], "error": err})
            continue
        for e in entries:
            pub = e.get("published")
            if not e.get("link") or not e.get("title") or (src["id"], e["link"]) in have or (pub and pub < cutoff):
                continue
            have.add((src["id"], e["link"]))
            row = {"source_id": src["id"], "collected_at": iso(t_now), "title": clean_text(e["title"], 200),
                   "link": e["link"], "summary": clean_text(e.get("summary"), src.get("summary_chars", SUMMARY_CHARS)),
                   "published": iso(pub), "window_at": iso(e.get("window_at")), "extra": e.get("extra") or {}}
            if e.get("source_name"):
                row["source_name"] = e["source_name"]
            if src.get("extract_tweets"):
                row["tweets"] = sorted({m.group(0) for m in TWEET_RE.finditer(e.get("raw") or "")})
            append_jsonl(path, row)
            n += 1
    for f in POOL.glob("*.jsonl"):
        if f.stem < (t_now - dt.timedelta(days=POOL_KEEP_DAYS)).date().isoformat():
            f.unlink()
    ok = len(sources) - len(failed)
    save_json(COLLECT_STATUS, {"at": iso(t_now), "ok": ok > 0, "new": n, "sources_ok": ok,
                               "sources_total": len(sources), "failed": failed})
    print(f"收集完成：新增 {n} 条，{ok}/{len(sources)} 个信源能用。")
    if not ok:
        sys.exit(1)


def merge_aihot(items: list[dict]) -> list[dict]:
    """AIHOT 选中、我们自己也抓到的，只在自己那条上记一笔，不重复列。"""
    own = {link_key(it["link"]): it for it in items if it["source_id"] != "aihot"}
    out = []
    for it in items:
        mine = own.get(link_key(it["link"])) if it["source_id"] == "aihot" else None
        if mine is None:
            out.append(it)
        else:
            mine["extra"]["aihot_url"] = it["extra"].get("aihot_url") or ""
            mine["title_only"] = False  # 有人专门挑出来的，给全文
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--collect", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--only", default="")
    ap.add_argument("--hours", type=float, default=0, help="手动指定时间窗口（小时）")
    args = ap.parse_args()
    global CHECK_MODE
    CHECK_MODE = args.check

    cfg = load_json(SOURCES, {})
    sources = [s for s in cfg.get("sources", []) if s.get("enabled", True)]
    if args.only:
        want = set(args.only.split(","))
        sources = [s for s in sources if s["id"] in want]
    if args.collect:
        return collect(sources)

    t_now = now()
    date = today()
    # 从上一期出成的简报算起：中间哪天抓了但没出成（断网、额度用完），那天的条目还算新的
    last_brief = max((p.stem for p in BRIEFS.glob("*.json") if p.stem < date), default="")
    last_at = (load_json(CANDIDATES / f"{last_brief}.json", {}) or {}).get("generated_at")
    if args.hours:
        hours = args.hours
    elif last_at:
        gap = (t_now - dt.datetime.fromisoformat(last_at)).total_seconds() / 3600
        hours = min(max(gap + 2, 26), 72)
    else:
        hours = 30
    cutoff = t_now - dt.timedelta(hours=hours)

    seen: dict = load_json(SEEN, {}) or {}
    status_all: dict = load_json(SOURCE_STATUS, {}) or {}

    results = run_all(sources, cutoff)

    pool = {} if args.check else load_pool(cutoff)
    items, tweet_raw, aihot_tweets = [], [], {}
    report = []
    for src, entries, err in results:
        collected = pool.get(src["id"]) or []
        st = {"checked_at": t_now.isoformat(timespec="seconds"), "ok": entries is not None and not err,
              "error": err, "total": 0, "in_window": 0, "newest": None}
        if entries is None and not collected:
            status_all[src["id"]] = st
            report.append((src, st))
            continue
        live = {e.get("link"): e for e in entries or []}
        for e in collected:  # 白天对上过的原文地址，现在列表页上可能已经没有了
            if e["link"] in live and e["extra"].get("direct"):
                live[e["link"]].setdefault("extra", {}).update(e["extra"])
        if src.get("kind") == "page_diff" and not args.check:
            keep_diff(src, entries or [], collected, t_now)
        entries = (entries or []) + [e for e in collected if e["link"] not in live]  # 白天收集到、现在已经滚走的
        st["total"] = len(entries)
        dated = [e["published"] for e in entries if e.get("published")]
        if dated:
            st["newest"] = max(dated).isoformat(timespec="minutes")
        if src.get("extract_tweets"):
            tweet_raw.extend(e.get("raw", "") for e in entries
                             if not e.get("published") or e["published"] >= cutoff - dt.timedelta(hours=24))
        kept = []
        for e in entries:
            link = e.get("link") or ""
            if not link or not e.get("title"):
                continue
            if src.get("title_include") and not re.search(src["title_include"], e["title"]):
                continue
            if src.get("title_exclude") and re.search(src["title_exclude"], e["title"]):
                continue
            pub = e.get("published")
            if pub and pub > t_now + dt.timedelta(hours=2):
                pub = t_now
            ref = e.get("window_at") or pub
            if ref and ref < cutoff:
                continue
            first = seen.get(link)
            if src.get("kind") != "polymarket" and first and first <= last_brief:
                continue
            kept.append((e, pub))
        if src.get("kind") not in ("hn", "hf_papers", "polymarket", "github_trending") \
                and not src.get("keep_order"):  # 这几类保持热度顺序
            kept.sort(key=lambda x: x[1] or t_now, reverse=True)
        cap = src.get("max_items", DEFAULT_MAX_ITEMS)
        if src.get("kind", "rss") != "rss":  # 热榜类按热度取前几名；RSS 超出的不扔，后面只列标题
            kept = kept[:cap]
        st["in_window"] = len(kept)
        status_all[src["id"]] = st
        report.append((src, st))
        limit = src.get("summary_chars", SUMMARY_CHARS)
        for i, (e, pub) in enumerate(kept):
            if src["id"] == "aihot" and tweet_id(e["link"]):
                aihot_tweets[tweet_id(e["link"])] = TWEET_RE.match(e["link"]).group(1)
            items.append({
                "title_only": i >= cap, "backup": bool(src.get("backup")),
                "source_id": src["id"], "source": e.get("source_name") or src["name"], "type": src["type"],
                "lang": src["lang"], "bucket_hint": src.get("bucket", "auto"),
                "title": clean_text(e["title"], 200), "link": e["link"],
                "summary": clean_text(e.get("summary"), limit),
                "published": pub.isoformat(timespec="minutes") if pub else None,
                "age_h": round((t_now - pub).total_seconds() / 3600, 1) if pub else None,
                "extra": e.get("extra") or {},
            })

    tweet_status = {"found": 0, "fetched": 0, "kept": 0, "error": ""}
    if not args.check and (tweet_raw or aihot_tweets):
        tweets, tweet_status = enrich_tweets(tweet_raw, cutoff, keep=aihot_tweets)
        for t in tweets:
            if seen.get(t["link"], date) <= last_brief:
                continue
            pub = t["published"]
            items.append({
                "source_id": "x-fxtwitter", "source": t["source_name"], "type": t["type"],
                "lang": t["lang"], "bucket_hint": "auto", "title": t["title"], "link": t["link"],
                "summary": clean_text(t["summary"], 420),
                "published": pub.isoformat(timespec="minutes") if pub else None,
                "age_h": round((t_now - pub).total_seconds() / 3600, 1) if pub else None,
                "extra": t["extra"],
            })
        status_all["x-fxtwitter"] = {
            "checked_at": t_now.isoformat(timespec="seconds"), "ok": not tweet_status["error"],
            "error": tweet_status["error"], "total": tweet_status["fetched"],
            "in_window": tweet_status["kept"], "newest": None,
            "note": (f"从汇总和 HN 里找到 {tweet_status['found']} 条推文链接，其中关注名单 "
                     f"{tweet_status['watch_found']} 条，保留了关注名单 {tweet_status['watch_kept']} 条")}

    save_json(SOURCE_STATUS, status_all)
    if not args.check and not args.only:  # 只记完整的正式抓取，周报用来算信源健康
        SOURCE_HISTORY.parent.mkdir(parents=True, exist_ok=True)
        with open(SOURCE_HISTORY, "a", encoding="utf-8") as f:
            for src, st in report:
                f.write(json.dumps({"date": date, "id": src["id"], "ok": st["ok"], "items": st["in_window"],
                                    "error": (st["error"] or "")[:120]}, ensure_ascii=False) + "\n")

    if args.check:
        ok = sum(1 for _, st in report if st["ok"])
        print(f"信源检查：{ok}/{len(report)} 个能用（窗口 {hours:.0f} 小时）")
        for src, st in sorted(report, key=lambda r: (r[1]["ok"], r[0]["id"])):
            newest = st["newest"] or "-"
            if st["newest"]:
                age = (t_now - dt.datetime.fromisoformat(st["newest"])).total_seconds() / 3600
                newest = fmt_age(age)
            mark = "OK " if st["ok"] else "ERR"
            print(f"{mark} {src['id']:<22} 共{st['total']:>3} 窗口内{st['in_window']:>3} 最新:{newest:<10} {st['error']}")
        return

    items = merge_aihot(items)
    # 预筛：归组、粗分、挑重点；再排序、编号
    pcfg = (load_json(WEIGHTS, {}) or {}).get("prescreen", {})
    pre = prescreen.annotate(items, pcfg.get("focus_max", prescreen.FOCUS_MAX))
    pre["cut"] = bool(pcfg.get("cut", False))
    # 后备信源只用来数几家在报、给读不到的报道当替代原文：没有第二家在报的不列
    spare = [it for it in items if it.get("backup") and it["cluster_size"] < 2]
    items = [it for it in items if not (it.get("backup") and it["cluster_size"] < 2)]
    n_all = len(items)
    items = thin_titles(items, {s["id"]: s["max_titles"] for s in sources if s.get("max_titles")})
    pre.update(total=len(items), thinned=n_all - len(items), title_only=sum(it["title_only"] for it in items))
    order = list(BUCKETS) + ["auto"]
    items.sort(key=lambda x: (order.index(x["bucket_hint"]) if x["bucket_hint"] in order else 99,
                              x["title_only"], not x["must"], -x["score"]))
    for i, it in enumerate(items, 1):
        it["id"] = f"c{i:03d}"
        seen.setdefault(it["link"], date)
    # 清理 21 天前的已见记录
    old = (t_now - dt.timedelta(days=21)).date().isoformat()
    seen = {k: v for k, v in seen.items() if v >= old}
    save_json(SEEN, seen)

    ok_sources = sum(1 for _, st in report if st["ok"])
    out = {
        "date": date, "generated_at": t_now.isoformat(timespec="seconds"),
        "window_hours": round(hours, 1), "sources_total": len(report), "sources_ok": ok_sources,
        "tweets": tweet_status, "prescreen": pre, "items": items,
        "backup": [{k: it[k] for k in ("source_id", "source", "title", "summary", "link", "published")} for it in spare],
        "failed_sources": [{"id": s["id"], "name": s["name"], "error": st["error"]}
                           for s, st in report if not st["ok"]],
    }
    save_json(CANDIDATES / f"{date}.json", out)
    write_markdown(out)
    if not args.only:
        set_run_status("fetch", {"ok": ok_sources > 0, "items": len(items), "sources_ok": ok_sources,
                                 "sources_total": len(report),
                                 "failed": [f"{s['name']}：{st['error'][:60]}" for s, st in report if not st["ok"]][:15]})
    zh = sum(1 for it in items if it["lang"] == "zh")
    print(f"完成：{len(items)} 条候选（其中只列标题 {pre['title_only']} 条，另有 {pre['thinned']} 条太多没列；中文 {zh} 条，同一事件 {pre['clusters']} 组），"
          f"{ok_sources}/{len(report)} 个信源能用，窗口 {hours:.0f} 小时，推文 {tweet_status['kept']} 条"
          f"（关注名单 {tweet_status.get('watch_kept', 0)} 条）。")
    print(f"清单：{CANDIDATES / (date + '.md')}")


def write_markdown(out: dict) -> None:
    items = out["items"]
    cut = (out.get("prescreen") or {}).get("cut")
    focus = [it for it in items if not it.get("title_only") and (it.get("focus") or not cut)]
    full = {it["id"] for it in focus}
    rest = [it for it in items if it["id"] not in full]
    lines = [f"# 候选清单 {out['date']}",
             f"时间窗口 {out['window_hours']} 小时；共 {len(items)} 条；"
             f"{out['sources_ok']}/{out['sources_total']} 个信源能用。",
             (f"**重点候选 {len(focus)} 条，每条都要看**；其余 {len(rest)} 条只列标题（高产信源里较早的条目），"
              "**也要全部扫一遍**，重要的照样放进打分清单。" if rest else f"**{len(items)} 条每条都要看。**"),
             "标 ★ 的是必看：一手来源、关注名单、官方页面更新、两家以上在报的同一件事，排在每块前面。",
             "写着\"经 AIHOT\"的，标题和摘要是别的网站用模型写的中文，只当线索：可信度按原始来源打，不能当原话引用。",
             "格式：编号 | 多久前 | 信源 | 来源类型 | 语言 [| 同一事件编号]，下一行标题，再下一行摘要。",
             "同一事件编号（如 e3）是脚本按标题相似度归的组，多半讲同一件事；归错了就自己拆开。", ""]
    groups: dict[str, list[dict]] = {}
    for it in items:
        if it.get("cluster"):
            groups.setdefault(it["cluster"], []).append(it)
    if groups:
        lines += ["## 同一事件的多家报道（脚本归组）", ""]
        for cid, g in sorted(groups.items(), key=lambda x: (-x[1][0]["cluster_size"], -len(x[1]))):
            lines.append(f"- {cid}：{g[0]['cluster_size']} 家、{len(g)} 条（{'、'.join(x['id'] for x in g)}）{g[0]['title'][:60]}")
    lines += ["", "# 一、重点候选" if rest else "# 全部候选"]
    cur = None
    for it in focus:
        b = it["bucket_hint"]
        if b != cur:
            cur = b
            name = f"{'AI' if BUCKETS[b][0] == 'ai' else '世界'} · {BUCKETS[b][1]}" if b in BUCKETS \
                else "领域待判断（社媒、汇总、热帖）"
            lines += ["", f"## {name}（{b}）", ""]
        tags = f" | 同一事件 {it['cluster']} · {it['cluster_size']} 家在报" if it.get("cluster") else ""
        if "news.google.com" in it["link"] and not (it.get("extra") or {}).get("direct"):
            pub = (it.get("extra") or {}).get("publisher_url", "")
            tags += f" | 经 Google 新闻跳转{'，原文在 ' + pub if pub else ''}，读不到原文"
        star = "★ " if it.get("must") else ""
        lines.append(f"- {star}{it['id']} | {fmt_age(it['age_h'])} | {it['source']} | {it['type']} | {it['lang']}{tags}")
        lines.append(f"  {it['title']}")
        ot = (it.get("extra") or {}).get("original_title")
        if ot and ot != it["title"]:
            lines.append(f"  原标题：{ot}")
        if it["summary"]:
            lines.append(f"  > {it['summary']}")
    if rest:
        lines += ["", "# 二、其余候选（只有标题）", ""]
    cur = None
    for it in sorted(rest, key=lambda x: x["source_id"]):  # 按信源归在一起，信源名只写一次
        if it["source"] != cur:
            cur = it["source"]
            lines += ["", f"## {cur}", ""]
        tag = f"（{it['cluster']}）" if it.get("cluster") else ""
        lines.append(f"- {it['id']} {prescreen.SUFFIX.sub('', it['title'])}{tag}")
    if out["failed_sources"]:
        lines += ["", "## 今天没抓到的信源", ""]
        lines += [f"- {f['name']}：{f['error']}" for f in out["failed_sources"]]
    (CANDIDATES / f"{out['date']}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
