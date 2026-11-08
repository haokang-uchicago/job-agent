# mail/ — Gmail 邮件追踪

所属阶段：2。详细设计见 docs/DESIGN.md。

## 职责

- OAuth 只申请 `gmail.readonly` + `gmail.modify`，绝不申请 `gmail.send`。
- `fetch.py`：用 Gmail 搜索规则粗筛候选邮件（招聘系统发件域、关键词），增量拉取。
- `classify.py`：调用 llm 的 email_classify 任务，返回类别、公司、岗位、置信度（JSON schema）。
- `match.py`：在已申请记录中模糊匹配；匹配不上进“待确认”。
- `actions.py`：更新申请状态；拒信打标签并归档；LinkedIn 邀请接受 → 更新 outreach；LinkedIn 导出就绪 → 提醒用户下载；可疑邮件单独标记。
- 不点邮件里的链接，不删除，不发送。

## 可复用的旧代码（reference/job-search-v1/）

无（旧版没有邮件模块）
