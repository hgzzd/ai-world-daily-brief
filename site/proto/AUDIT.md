# 日报数据审计

运行方式：`python3 site/proto/audit.py`

**结论：旧数据里 kind、metrics、points、quote 等字段几乎全空，版式不能依赖它们。**

数据范围：`data/briefs/` 和 `data/drafts/` 各 2 个文件（2026-12-14、2026-12-15）。两边内容一致，共 44 条（headlines 6、ai 20、world 14、deep_reads 4）。样本只有 2 天，数字偏小，只作版式参考。

## 标题
- 字数：最短 21，中位 30.5，p90 42，最长 45（字符）。
- 最长 3 个：
  - 45 字：Anthropic：内部 10 月约 4.3 万个 Agent 在跑，员工约 5300 人
  - 44 字：Kimi K3.1 Pro、Inkling-Small、Amazon Ergo 相继发布
  - 44 字：Google 推出新版 Gemini Agent，外观与玩法向 Meta Muse 看齐
- 分版块中位数：headlines 30、ai 34、world 27.5、deep_reads 32。

## 首行文字（why；points 全空，所以都取 why）
- 字数：最短 15，中位 24，最长 57。
- deep_reads 的 4 条既没有 why 也没有 points，首行为空，未计入。

## 字段覆盖率（44 条）
- kind、metrics、points、quote、conclusion、original、author：均为 0%。
- unverified=true：7 条（16%），ai 版块最多（6/20）。
- wildcard=true：4 条（9%），全部在 world（4/14）。

## 来源数和 pirs 数
- 来源（briefs）：最少 1，中位 2，最多 13。deep_reads 中位 3.5，最多 11。drafts 没有 sources 字段。
- pirs：最少 0，中位 2，最多 4。world 版块里有 0 个的条目。

## bluf
- 4 个文件都没有 bluf（0/4）。

## bucket_name
- 44 条都有 bucket_name，共 13 个值：
  - 政策与安全 7
  - Agent 与开发工具 7
  - 地缘政治 5
  - 经济与市场 4
  - 模型发布与能力突破 3
  - 中国 AI 3
  - 算力与芯片 3
  - 重大突发 3
  - 研究前沿 2
  - 产业与资本 2
  - 前瞻信号 2
  - 思想与文化 2
  - 其他科技前沿 1
- drafts 没有 bucket_name，只有英文 bucket 键。

## 对版式的含义
- 标题按手机宽度每行约 18 个字估算：中位 30 字约 2 行，p90 42 字和最长 45 字约 3 行。标题区留 3 行高，超出时加省略号。
- 「关键数字」位（metrics）在旧数据里 0/44 有值，会一直是空的。要么隐藏，要么从 why 里取数字兜底，不能留空白框。
- points 全空，首行只能用 why。deep_reads 连 why 都没有，要改用 summary 兜底，否则这 4 条的首行为空。
- unverified 只占 16%，做成角标即可，不要每条都预留一列。wildcard 只在 world 出现，其他版块不预留位置。
- 来源 chip：中位 2、最多 13。显示前 3 个，其余收成「+N」。
- pirs：0 到 4 个。做成小标签，0 个时整行隐藏。
- BLUF 横幅：0/4 有内容。没有内容时隐藏，或用头条标题代替，不要显示空框。
- bucket 筛选：13 个值里有 8 个只有 1 到 3 条。做筛选时建议合并成 6 到 8 类，否则筛选条太长。
