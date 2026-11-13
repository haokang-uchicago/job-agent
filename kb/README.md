# kb/ — 知识库：申请表问题和答案

所属阶段：3。详细设计见 docs/DESIGN.md。

## 现状（阶段 3 第②步）

- `store.py`：增改查（同一问题按规范化后的文字去重）、精确匹配（某公司自己的答案优先）、`looks_sensitive()` 按关键词把担保、授权、公民、安全许可、薪资、背景调查、EEO、同意条款等标为敏感（用户没标也会标上）。语义匹配（form_match）到阶段 4 和填表一起做。
- `add_pending()`：没有答案的问题进 `kb_pending`，带上表上的说明（D59；不带申请的可以在知识库页提前回答）。`same_question()`：题目、说明、所在部分都相同才算同一道题；`kb_wording()`：教育 / 工作经历这类部分的题存进知识库时带上部分名。
- 知识库页（`web/kb_api.py`，D50）：回答、编辑、删除都写 `action_log`。
- `seed.py` + `agent kb-import [--check]`：从 `profile/kb_seed.yaml`（不进 git）导入。敏感答案必须 `confirmed: true` 才导入；答案是 ASK 或空的不导入，变成知识库页上可以提前回答的问题；已经在知识库里的问题不覆盖（页面上的修改不会被重新导入冲掉）。`--check` 只报告不写库。`agent kb-list` 列出知识库。
- 2026-11-09 用旧版 answers.md 整理、用户确认后导入 53 条：固定 27、通用 23（其中敏感 15，全部由用户确认）、Stripe 专用 3。还没有答案的 9 条（薪资、同意条款、短信、地址、全职入职日期、怎么知道职位、内推人、ML 方向、成绩单）留在 kb_seed.yaml 里标 ASK，申请时遇到再问。

## 职责

- 三类：fixed（姓名、联系方式、学历）、standard（担保、入职时间、搬迁、薪资期望）、company（只适用于某家公司）。
- `match.py`：先精确匹配，再调用 llm 的 form_match 做语义匹配；敏感问题只接受知识库答案。
- `pending.py`：没有答案的问题进 `kb_pending`，用户回答后写入 `kb_entries` 并让对应申请继续。
- 初始数据从旧版 answers.md 导入（导入前给用户确认）。

## 可复用的旧代码（reference/job-search-v1/）

skills/2-apply/job-apply/answers.md, job-agent/scripts/form_questions.py, learn_answer.py
