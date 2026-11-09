# mail/ — Gmail 邮件追踪

所属阶段：2。详细设计见 docs/DESIGN.md。

## 现状（阶段 2 第④步）

- `gmail.py`：OAuth 只申请 `gmail.readonly` + `gmail.modify`（代码里写死，授权结果里出现别的权限直接拒绝）；回调地址用 `127.0.0.1`（`localhost` 在 Mac 上可能先走 IPv6 连不上）；token 存 `personal/gmail_token.json`（权限 600）；Testing 状态 7 天失效时抛 `GmailAuthError`（D44）。`Gmail` 客户端只有读取方法，打标签在第④步加；没有发送、删除。
- `fetch.py`：Gmail 搜索粗筛（招聘系统/笔试平台发件域、标题关键词、LinkedIn 邀请接受和数据导出；排除 LinkedIn 职位提醒和 Canvas 课程通知）；从首次授权时间开始读（D43），之后从上次检查开始时间减 1 小时，已处理的跳过；正文转纯文字、最多 4000 字，链接不打开。
- 命令：`agent gmail-auth`（浏览器授权，过期后重跑）、`agent mail-preview [--days N]`（只列候选邮件，不改任何东西）。
- `classify.py`（第③步）：LinkedIn“邀请已接受”“数据导出已准备好”用规则识别，不发给模型；其余交给 `email_classify` 任务（`llm/prompts/email_classify.md`），返回类别、公司、岗位、截止日期、置信度、中英文一句话说明；模型两次失败返回 None（进“待确认”）。类别：received / rejection / assessment / interview / request_info / offer / suspicious / other。
- `tests/fixtures/mail/cases.yaml`：24 封编造的样本邮件和正确答案；`agent mail-eval` 用真实模型跑一遍看准确率（改提示词后要重跑），`agent mail-preview --days 30 --classify` 对真实邮件只分类不改动（D43 的试分类）。
- `match.py`：公司名去掉 Inc/LLC/Corp 等后比较；同一公司有多条申请时按岗位名区分；邮件写了岗位名但对不上任何申请时不硬配。
- `actions.py`（数据库）：已收到 → 关联或新建“已申请”记录（D42；岗位库对不上就建 `manual` 岗位）；拒信、笔试、面试、offer → 状态只往前走，被拒、放弃、offer 之后不再被邮件改；补材料只记为最新事件；对不上或模型失败 → 待确认；状态变化和新建申请写 `action_log`（含原状态，供撤回）。`gmail_link()` 生成“在 Gmail 里打开”链接。
- `organize.py`（Gmail，D45）：每类一个 `job-agent/…` 标签，只有拒信归档；学校发来的邮件（uchicago.edu 及子域名）永远不动；置信度 ≥ 0.7 才打标签、拒信 ≥ 0.85 才归档；“其他”和 LinkedIn 邮件不动；每个改动写 `action_log`（含标签 id，供撤回）。`Gmail.change_labels` 拒绝 TRASH / SPAM / UNREAD。
- `check.py`：一次检查 = 读取 → 分类 → 更新数据库 → 整理 Gmail，写 `runs`（task = email）；授权过期记到 `settings.gmail_auth` 并且不推进读取位置；某封邮件改标签失败只计数，不中断。命令 `agent mail-check`。
- `trial.py`：试分类（D43），`agent mail-trial --days N` 只分类并生成 `data/reports/mail-trial-*.html`，写明每封邮件正式运行时在 Gmail 和 dashboard 上会怎样；不写数据库、不改 Gmail。
- 2026-11-08 授权成功；最近 30 天粗筛出 10 封（主要是 LinkedIn 邀请接受和学院邮件列表，用户还没开始申请）。

## 职责

- OAuth 只申请 `gmail.readonly` + `gmail.modify`，绝不申请 `gmail.send`。
- `fetch.py`：用 Gmail 搜索规则粗筛候选邮件（招聘系统发件域、关键词），增量拉取。
- `classify.py`：调用 llm 的 email_classify 任务，返回类别、公司、岗位、置信度（JSON schema）。
- `match.py`：在已申请记录中模糊匹配；匹配不上进“待确认”。
- `actions.py` / `organize.py`：更新申请状态；按类别打标签、拒信归档（学校邮件不动，D45）；LinkedIn 邀请接受 → 更新 outreach（阶段 8）；LinkedIn 导出就绪 → 提醒用户下载；可疑邮件打“可疑”标签并在 dashboard 上提醒。
- 不点邮件里的链接，不删除，不发送，不标已读，不动学校发来的邮件。

## 可复用的旧代码（reference/job-search-v1/）

无（旧版没有邮件模块）
