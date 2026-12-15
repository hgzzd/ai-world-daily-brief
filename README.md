# 每日简报

每天早上把 AI 和世界前沿的信息抓下来、筛一遍，写成一页中文简报。

- **看简报**：浏览器打开 http://127.0.0.1:8765
- **反馈**：每条下面点"多来点 / 少来点"，想写原因就写一句。每周一的周报会按反馈调各块比例
- **改信源**：网页上点"信源"，在抽屉里开关。要加新的，跟 Claude 说
- **改 X 关注名单**：改 `config/x_watchlist.json`。汇总简报、Hacker News、Zvi 等信源里出现名单上账号的推文时，一律补全并保留，候选里标"关注名单"
- **改关注问题**：改 `config/pirs.json`。日报优先挑能回答这些问题的事件，每条展开后能看到它回答了哪个问题；周报会点名整周没有答案的问题
- **撤回上周的比例调整**：`python3 scripts/build_weekly.py --revert`

## 怎么运转

| 时间（达拉斯） | 谁来跑 | 做什么 |
|---|---|---|
| 每天 7:00 | Claude 桌面 App 定时任务"每日简报"（Sonnet 5.5） | 抓取 → 挑选 → 写 → 生成网页数据 |
| 每周一 7:30 | Claude 桌面 App 定时任务"每周周报"（Opus 5.5） | 回顾上周 → 写趋势 → 按反馈调比例 |
| 开机后一直 | 本机小服务（launchd：`com.a1234.infobrief`） | 显示网页、记反馈 |

App 没开或电脑在睡眠时，定时任务等下次打开 App 再补跑。

## 文件

- `config/sources.json` 信源清单；`config/weights.json` 各块比例；`config/pirs.json` 关注问题（每块 3–6 个）
- `tasks/daily.md`、`tasks/weekly.md` 给模型的任务说明（改写法、改规则就改这里）
- `scripts/` 抓取、上下文、读原文、生成、网页服务，只用 Python 标准库
- `data/` 候选、草稿、成品、反馈、信源状态；`data/snapshots/` 是官方页面的底稿，网页比对用
- `data/archive/` 旧版本备份和草稿，系统不读这里

## 信源的几种抓法

- **RSS**：大多数媒体和博客
- **网页比对**（`page_diff`）：官方价格页、更新日志、监管机构首页这类没有订阅源的页面。每天和上次存的底稿比，有新增内容才出一条候选
- **接口**：Hacker News、Hugging Face 论文和模型、Polymarket
- **经 Google 新闻**：自己没有订阅源的网站（路透、美联社和多数中文站），用 Google 新闻按网站搜

## 常用命令

```bash
python3 scripts/fetch.py --check                 # 检查每个信源通不通
launchctl kickstart -k gui/$(id -u)/com.a1234.infobrief   # 重启网页服务
```
