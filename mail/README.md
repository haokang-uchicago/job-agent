# mail/ — Gmail 邮件追踪

所属阶段：2。详细设计见 docs/DESIGN.md。

## 现状（阶段 2 第②步）

- `gmail.py`：OAuth 只申请 `gmail.readonly` + `gmail.modify`（代码里写死，授权结果里出现别的权限直接拒绝）；回调地址用 `127.0.0.1`（`localhost` 在 Mac 上可能先走 IPv6 连不上）；token 存 `personal/gmail_token.json`（权限 600）；Testing 状态 7 天失效时抛 `GmailAuthError`（D44）。`Gmail` 客户端只有读取方法，打标签在第④步加；没有发送、删除。
- `fetch.py`：Gmail 搜索粗筛（招聘系统/笔试平台发件域、标题关键词、LinkedIn 邀请接受和数据导出；排除 LinkedIn 职位提醒和 Canvas 课程通知）；从首次授权时间开始读（D43），之后从上次检查开始时间减 1 小时，已处理的跳过；正文转纯文字、最多 4000 字，链接不打开。
- 命令：`agent gmail-auth`（浏览器授权，过期后重跑）、`agent mail-preview [--days N]`（只列候选邮件，不改任何东西）。
- `classify.py`（第③步）：LinkedIn“邀请已接受”“数据导出已准备好”用规则识别，不发给模型；其余交给 `email_classify` 任务（`llm/prompts/email_classify.md`），返回类别、公司、岗位、截止日期、置信度、中英文一句话说明；模型两次失败返回 None（进“待确认”）。类别：received / rejection / assessment / interview / request_info / offer / suspicious / other。
- `tests/fixtures/mail/cases.yaml`：24 封编造的样本邮件和正确答案；`agent mail-eval` 用真实模型跑一遍看准确率（改提示词后要重跑），`agent mail-preview --days 30 --classify` 对真实邮件只分类不改动（D43 的试分类）。
- 2026-11-08 授权成功；最近 30 天粗筛出 10 封（主要是 LinkedIn 邀请接受和学院邮件列表，用户还没开始申请）。

## 职责

- OAuth 只申请 `gmail.readonly` + `gmail.modify`，绝不申请 `gmail.send`。
- `fetch.py`：用 Gmail 搜索规则粗筛候选邮件（招聘系统发件域、关键词），增量拉取。
- `classify.py`：调用 llm 的 email_classify 任务，返回类别、公司、岗位、置信度（JSON schema）。
- `match.py`：在已申请记录中模糊匹配；匹配不上进“待确认”。
- `actions.py`：更新申请状态；拒信打标签并归档；LinkedIn 邀请接受 → 更新 outreach；LinkedIn 导出就绪 → 提醒用户下载；可疑邮件单独标记。
- 不点邮件里的链接，不删除，不发送。

## 可复用的旧代码（reference/job-search-v1/）

无（旧版没有邮件模块）
