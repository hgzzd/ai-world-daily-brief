"""造原型用的样例数据：拿 12-15 那期的真实条目，按 tasks/daily.md 的新格式补上字段。
只用原条目 detail 里写着的事实和数字；quote 取信源的原标题（原文没存下来）。
输出 data/new.json（新格式）和 data/extreme.json（极端内容）。运行：python3 site/proto/make_sample.py
"""
import copy
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent / "data"
KINDS = {"release": "产品发布", "research": "研究", "data": "数据", "policy": "政策规则", "event": "事件",
         "opinion": "观点长文", "market": "预测市场", "guide": "导读"}

# 读过的原文：来源、类型、语言、按 chars/1300 估的分钟数（data/articles/2026-12-15.jsonl）
ORIG = {
    "skydive": dict(url="https://openai.com/index/meet-skydive", source="OpenAI 官方", label="官方发布", lang="en", minutes=6),
    "verge-gemini": dict(url="https://www.theverge.com/", source="The Verge", label="新闻报道", lang="en", minutes=3),
    "zvi": dict(url="https://thezvi.substack.com/p/astra-63-the-system-card", source="Zvi Mowshowitz", label="分析长文", lang="en", minutes=13),
    "preserve": dict(url="https://openai.com/index/preserving-human-understanding", source="OpenAI 官方", label="官方发布", lang="en", minutes=8),
    "info": dict(url="https://www.theinformation.com/", source="The Information", label="新闻报道", lang="en", minutes=2, paywall=True, partial=True),
    "bbc-zh": dict(url="https://www.bbc.com/zhongwen", source="BBC 中文", label="新闻报道", lang="zh", minutes=4),
    "36kr": dict(url="https://36kr.com/", source="36氪", label="新闻报道", lang="zh", minutes=5),
    "interconnects": dict(url="https://www.interconnects.ai/", source="Interconnects", label="分析长文", lang="en", minutes=11),
    "epoch": dict(url="https://x.com/EpochAIResearch", source="Epoch AI", label="帖子", lang="en", minutes=1),
    "tc": dict(url="https://techcrunch.com/", source="TechCrunch", label="新闻报道", lang="en", minutes=4),
    "dw": dict(url="https://www.dw.com/zh/", source="德国之声中文", label="分析长文", lang="zh", minutes=6),
    "nyt-cn": dict(url="https://cn.nytimes.com/", source="纽约时报中文网", label="新闻报道", lang="zh", minutes=5, paywall=True),
    "cnbc": dict(url="https://www.cnbc.com/", source="CNBC", label="新闻报道", lang="en", minutes=3),
    "stat": dict(url="https://www.statnews.com/", source="STAT", label="新闻报道", lang="en", minutes=2, paywall=True, partial=True),
    "poly": dict(url="https://polymarket.com/", source="Polymarket", label="数据发布", lang="en", minutes=1),
    "bbc": dict(url="https://www.bbc.com/news", source="BBC", label="新闻报道", lang="en", minutes=3),
}

M = lambda label, value, note=None: {"label": label, "value": value, **({"note": note} if note else {})}

# 每条要补的新字段（按原 id）
NEW = {
    "h1": dict(kind="release", o="skydive", title="OpenAI 推出 Skydive：语音实时操控 Mac，快 17 倍",
               points=["用连续视频流代替截图，语音直接送进模型", "先给欧盟、英国、瑞士以外的 Pro 用户和全球 Business Premium 用户，Windows 稍后"],
               metrics=[M("OSWorld 2.1 单任务用时", "约 2 分钟", "旧版 11 分钟，准确率相近")], q=1),
    "h2": dict(kind="event", o="bbc-zh",
               points=["普京视频发言称乌克兰战争“并非入侵”，梅尔茨等欧洲领导人严词批评", "特朗普反驳欧洲对普京的批评", "习近平会见科斯塔和冯德莱恩，称缓解贸易紧张要靠加强贸易"], q=1),
    "h3": dict(kind="data", o="info",
               points=["暂停的含 L20、RTX Pro 5000、RTX Pro 6000D，原因摘要未写明", "跌幅抹平黄仁勋 11 月 23 日复职后的全部涨幅"],
               metrics=[M("周一收盘价", "123.62 美元", "跌 3.1%，2025 年 5 月以来最低"), M("暂停出货的合规芯片", "至少 4 款", "美国规则仍允许出售")], q=1),
    "a1": dict(kind="release", o="verge-gemini",
               points=["The Verge 称 Gemini 大改版，更像 Meta 的 Muse 等智能体", "此前的 Gemini Spark 最初只对 AI Ultra 订阅开放"],
               metrics=[M("Hacker News 热度", "565 分")], q=0),
    "a2": dict(kind="data", o="36kr",
               points=["36氪称这是八个月的内部运行数据，不少 Agent 在做开放式任务"],
               metrics=[M("10 月在跑的 Agent", "约 4.3 万个", "员工约 5,300 人"), M("跨团队协作的 Agent", "72%", "在 10 个以上团队里")], q=1),
    "a3": dict(kind="release", o="interconnects",
               points=["Nathan Lambert 的开放模型周报列出这三个发布，并提到终于拿到 Qwen 4"],
               metrics=[M("Inkling-2-Mini-Base 下载", "5,783 次", "Hugging Face 热门")], q=0),
    "a4": dict(kind="research", o="zvi",
               points=["网络安全维度仍为“永久 Critical”，生物化学与 AI 自我改进维持 High", "OpenAI 称更强的内部模型未达自我改进的 Critical 门槛，但没公开判据"],
               metrics=[M("ExploitBench 内部端口测试", "90%", "上一版 60%")], q=0),
    "a5": dict(kind="opinion", o="preserve", author="Kai Chen，OpenAI 对齐负责人",
               points=["愿为保住人类理解接受更慢的进展", "内部“RSI”团队改名 Research Intelligence", "Axios 称 Altman 和 Brockman 在华盛顿游说成立联邦 AI 机构"], q=1),
    "a6": dict(kind="research", o="epoch",
               points=["“朴素版”能力指数多纳入 19 个低质量基准，按前沿近期速度，4 分约等于三个月"],
               metrics=[M("Fable 5.2 朴素版指数", "168 分", "真实指数 172 分")], q=0),
    "a7": dict(kind="data", o="tc",
               points=["Oracle 称之后会明显放缓，因为客户将提前付款租 AI 服务器", "另：Cloudflare 与一家未具名美国 AI 公司签下七年合同，约 79 亿美元为 CPU 算力"],
               metrics=[M("单季现金消耗", "244 亿美元", "截至 11 月 30 日，创纪录"), M("Cloudflare 七年合同", "86 亿美元")], q=0),
    "a8": dict(kind="data", o="tc", points=["英伟达参投；TechCrunch 称转向企业 AI 的路线见效"],
               metrics=[M("融资估值", "350 亿美元", "融资额未披露")], q=0),
    "a9": dict(kind="event", o="dw", points=["官方未说明原因", "WSJ 援引知情人士称与上海 AI 政策有关，调查人员已约谈 AI 企业高管"], q=1),
    "a10": dict(kind="policy", o="tc", points=["调查期间 Meta 必须允许竞争对手的 Agent 接入 WhatsApp", "起因是 WhatsApp 拦下了名为 Instinct 的 Agent"], q=0),
    "w1": dict(kind="event", o="bbc", points=["伯纳姆否认削弱对乌支持，前首相约翰逊批评政策出现“灾难性”转变", "BBC 称英国准备与北京建立更可预测的关系"], q=1),
    "w2": dict(kind="data", o="nyt-cn", points=["CNBC 称多项指标不及预期；NYT 称出口仍高，预计再创贸易顺差纪录"],
               metrics=[M("11 月社零同比", "+0.5%", "低于预期"), M("1–11 月社零同比", "+1.0%")], q=0),
    "w3": dict(kind="event", o="cnbc", points=["Musalem 周一对 CNBC 说话偏鹰", "FT 称市场担心更高利率和网络风险"],
               metrics=[M("KBW 银行股指数", "−22%", "较 8 月高点")], q=1),
    "w4": dict(kind="policy", o="stat", points=["FDA 周五批准；STAT 称这一批准打开了巨大的市场"], q=0),
    "w5": dict(kind="market", o="poly", points=["问的是：Anthropic 会不会在 12 月 31 日前宣布破解千禧年大奖难题"],
               metrics=[M("市场认为的概率", "24% → 73%"), M("一天变化", "+49 点"), M("24 小时成交", "7 万美元", "成交很薄，谨慎看待")], q=1),
    "w6": dict(kind="event", o="bbc", points=["爆炸发生在周日晚，救援人员正赶往现场"], metrics=[M("被困矿工", "50 多人")], q=1),
    "w7": dict(kind="event", o="bbc-zh", points=["17 岁的加迪斯特进入成人刑事法庭，辩方作无罪抗辩", "另两名 13 岁、15 岁被告在家事法庭受审"], q=1),
    "d1": dict(kind="guide", o="skydive", conclusion="Skydive 用连续视频流代替截图，单任务用时从 11 分钟压到约 2 分钟，准确率相近",
               points=["语音直接送进模型，不再先转文字", "OSWorld 2.1 上单任务约 2 分钟，旧版 11 分钟", "先给欧盟、英国、瑞士以外的 Pro 用户"],
               best_part="官方文章里新旧两版的 OSWorld 2.1 对比"),
    "d2": dict(kind="guide", o="preserve", conclusion="OpenAI 愿意为保住人类对 AI 的理解，接受更慢的进展",
               points=["不追求完全的自我改进", "内部“RSI”团队改名 Research Intelligence", "配套推动成立联邦机构和国际 AI 安全机构"],
               best_part="解释“为什么宁可慢”的那一节"),
}
BLUF = ["OpenAI 推出 Skydive，语音操控 Mac，单任务从 11 分钟缩到约 2 分钟",
        "英伟达暂停至少 4 款对华合规芯片出货，股价收于 7 个月新低",
        "中国 11 月社零同比仅增 0.5%，内需继续走弱"]
DIMS = [("突破", "novelty"), ("影响", "impact"), ("持续", "durability"), ("可信度", "credibility")]


def build():
    b = json.loads((ROOT / "data/briefs/2026-12-15.json").read_text())
    out = {"date": "2026-12-15", "sample": True, "model": b.get("model"), "generated_at": b.get("generated_at"),
           "stats": dict(b["stats"], sources_ok=140, read_items=14), "bluf": BLUF,
           "assessment_updates": [{"pir": "A2", "prev_wep": "可能", "wep": "很可能", "q": "Agent 在真实任务上能做到什么程度？",
                                   "judgment": "操控电脑类 Agent 的速度瓶颈正在消失：单任务用时一年内降到原来的五分之一以下。"}]}
    for sec in ("headlines", "ai", "world", "deep_reads"):
        rows = []
        for it in b.get(sec, []):
            n = NEW[it["id"]]
            o = dict(ORIG[n["o"]])
            o.setdefault("paywall", False); o.setdefault("partial", False)
            srcs = it.get("sources", [])
            if srcs: o["url"] = srcs[0]["url"]
            row = {k: it[k] for k in ("id", "bucket", "bucket_name", "title", "pirs", "sources", "unverified", "wildcard") if k in it}
            row.update(kind=n["kind"], kind_name=KINDS[n["kind"]], points=n.get("points", []), metrics=n.get("metrics", []),
                       original=o, original_title=(srcs[0].get("original_title") if srcs and srcs[0]["lang"] == "en" else None))
            if "title" in n: row["title"] = n["title"]
            if n.get("author"): row["author"] = n["author"]
            if n["kind"] == "guide":
                row.update(conclusion=n["conclusion"], best_part=n["best_part"])
            # quote：信源里一条原标题，原样
            qs = [s for s in srcs if s.get("original_title")]
            if qs:
                pick = qs[min(len(qs) - 1, 1)] if n.get("q") else qs[0]
                row.update(quote=pick["original_title"], quote_from=pick["name"].split("（")[0])
            sc = it.get("scores") or {}
            if sc:
                row["rank"] = {"role": {"headlines": "要闻", "ai": "快讯", "world": "快讯"}.get(sec, "导读"), "total": it.get("score", 0),
                               "dims": [{"name": a, "score": sc[k]} for a, k in DIMS if k in sc]}
            rows.append(row)
        out[sec] = rows
    return out


def extreme(base):
    e = copy.deepcopy(base)
    e["bluf"] = ["只有一条结论，而且这条结论写得特别长，长到接近四十个字的上限才停下来"]
    h = e["headlines"]
    h[0]["title"] = "Anthropic、OpenAI、Google DeepMind 与 Meta FAIR 同日发布联合安全评估框架 v2.0，覆盖 12 类风险"
    h[0]["metrics"] = [M("覆盖的风险类别", "12 类", "上一版 7 类"), M("签署机构", "4 家"), M("生效日期", "2027 年 1 月 1 日", "比原计划提前 6 个月，适用于所有新发布的前沿模型")]
    h[1]["points"] = []; h[1].pop("quote", None)
    h[2]["original"] = None
    e["ai"] = e["ai"][:1]
    e["ai"][0]["title"] = "supercalifragilisticexpialidocious-agent-framework-v12.0.0-rc.1 登顶 GitHub 趋势榜"
    e["ai"][0]["sources"] = e["ai"][0]["sources"] * 7
    e["world"] = [dict(e["world"][4], unverified=True, wildcard=True)]
    e["deep_reads"] = []
    return e


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    s = build()
    (OUT / "new.json").write_text(json.dumps(s, ensure_ascii=False, indent=1))
    (OUT / "extreme.json").write_text(json.dumps(extreme(s), ensure_ascii=False, indent=1))
    print("ok", sum(len(s[k]) for k in ("headlines", "ai", "world", "deep_reads")), "items")
