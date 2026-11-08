# kb/ — 知识库：申请表问题和答案

所属阶段：3。详细设计见 docs/DESIGN.md。

## 职责

- 三类：fixed（姓名、联系方式、学历）、standard（担保、入职时间、搬迁、薪资期望）、company（只适用于某家公司）。
- `match.py`：先精确匹配，再调用 llm 的 form_match 做语义匹配；敏感问题只接受知识库答案。
- `pending.py`：没有答案的问题进 `kb_pending`，用户回答后写入 `kb_entries` 并让对应申请继续。
- 初始数据从旧版 answers.md 导入（导入前给用户确认）。

## 可复用的旧代码（reference/job-search-v1/）

skills/2-apply/job-apply/answers.md, job-agent/scripts/form_questions.py, learn_answer.py
