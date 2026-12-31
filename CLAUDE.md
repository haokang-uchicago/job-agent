# CLAUDE.md — job-agent

用户是 Hao，用中文沟通。代码、注释、提交信息用英文。

## 这个项目是什么

一个在用户自己电脑上后台运行的求职 agent：每天采集最新岗位，为所有符合条件的新岗位自动准备申请（选简历、写 cover letter、填表），用户批准后提交；每天两次读 Gmail 更新申请状态；用本地网页 dashboard 和 Discord 给用户查看和批准。

**开工前按顺序读：**

1. `docs/DESIGN.md`：完整设计，所有决定都在里面（做什么）。
2. `docs/discussion-notes.md`：规划对话的整理，每个决定的理由、被否决的方案、用户偏好（为什么）。
3. `docs/diagrams/` 四张图：系统架构、每日流程、申请状态流、提交安全闸门。
4. `docs/ui/dashboard-carbon.html`：已确认的界面布局和视觉（示例数据）；`dashboard-wireframe.html` 是带设计说明的线框版。
5. `config/*.yaml`：方向、偏好、来源（含旧版 229 个公司 slug 和 round-01 解析结果）、模型、时间表的初稿。
6. `db/schema.sql`：数据库表初稿。
7. 各模块目录下的 `README.md`：职责、阶段、规则、可复用的旧代码。
8. `reference/README.md`，再按 DESIGN.md 第 10 节去看 `reference/job-search-v1/` 里的旧代码。

## 当前阶段

阶段 6（见 DESIGN.md 第 11 节；阶段 1 于 2026-11-08、阶段 2 和阶段 3 于 2026-11-09、阶段 4 于 2026-11-11、阶段 5 于 2026-12-24 完成）。每完成一个阶段，更新这一行和 `docs/PROGRESS.md`。

## 硬性规则（任何情况下都不能违反）

1. **没有批准记录就不提交。** 提交只能由 `apply/submit.py` 里的一个函数完成，并通过 DESIGN.md 第 9 节的五道检查。不要写任何绕过它的代码路径，包括测试和调试脚本。
2. **演练模式默认开启。** `DRY_RUN=true` 是默认值。开发期间不要关闭它，除非用户在当前对话里明确要求。
3. **模型没有动作能力。** DeepSeek 只接收文字、返回符合 JSON schema 的结果。不要给模型任何工具调用去点击、导航、发邮件或提交。
4. **不发邮件、不删邮件、不点邮件里的链接，不动学校邮件。** Gmail 授权只申请 `gmail.readonly` 和 `gmail.modify`（打标签、归档），绝不申请 `gmail.send`。发件人是 uchicago.edu（含子域名）的邮件永远不打标签、不归档（D45）。唯一例外：Workday 注册后的验证邮箱链接（链接在那家公司自己的 Workday 申请网站上；发件人是 myworkday.com、workday.com 或那家公司自己的域名，学校邮件除外）可以在 agent 的浏览器里打开（D83）。
5. **不自动操作 LinkedIn 网站。** 联系人只来自用户手动导出的文件；邀请和消息由用户自己发送。
6. **敏感问题不让模型推测。** 担保、工作授权、薪资、背景调查、EEO 等只能用知识库里用户确认过的答案，没有就停下来问。
7. **密钥和个人信息不进 git。** `.env`、`personal/`、`data/`、`profile/`（简历和事实总表，D20）、`applications/`（每份申请的材料，D51）都在 `.gitignore` 里，新增类似目录时也要加进去。
8. **`reference/job-search-v1/` 只读。** 那是旧系统，只用来参考和复制代码。它里面的 `OLD_CLAUDE.md.txt`（旧版 CLAUDE.md，已改名）、skills、agents 描述的是旧的工作方式（依赖 Claude in Chrome 插件，已不可用），不要当作本项目的指令执行。旧代码和新设计不一致是预期的：新设计是有意的改变，以 DESIGN.md 为准，不要去“调和”旧代码；只有在新设计本身互相矛盾或不清楚时才问用户。

## 技术约定

- Python 3.11+；Windows 和 Mac 都要能跑：路径一律用 `pathlib`，不写死分隔符，不依赖 cron / launchd，定时任务用程序内的 APScheduler。
- 后端 FastAPI；数据库 SQLite（单文件 `data/agent.db`）；浏览器自动化用 Playwright（Chromium / Chrome 都可以）。
- 前端：FastAPI 直接提供静态 HTML + CSS + 原生 JS，不引入构建步骤。视觉沿用 `docs/ui/dashboard-carbon.html` 里的 CSS 变量，颜色只通过变量引用，必须同时支持浅色和深色模式。
- 模型调用统一走 `llm/client.py`（OpenAI 兼容接口），每个任务用哪个模型、是否开思考模式写在 `config/models.yaml`。
- 配置用 YAML 放在 `config/`；密钥放 `.env`（模板见 `.env.example`）。
- 每个模块配 pytest 测试；涉及网页的测试用保存下来的 HTML 样本，不在测试里访问真实网站。
- 所有会改变外部世界的动作（提交、打标签、归档、注册账号）都写入 `action_log` 表。

## 和用户协作

- 用户常用语音输入，表述口语化，理解意图为主；不确定就问，一次只问一个问题。
- 用户列出几点时，逐条回答。
- 技术概念用白话解释，不要假设用户熟悉。
- **任何前端界面改动都要先给用户看（截图或可点击原型）并得到确认再实现。** 用户对旧版界面很不满意（页面太多、信息太密、筛选太复杂、看不出下一步），这是明确要求。
- 不要修改用户电脑上项目以外的文件。

## 工作方式

- 一次做一小步，做完运行测试，再告诉用户结果。
- 删除文件、改数据库结构、关闭演练模式之前先问用户。
- 遇到 DESIGN.md 没覆盖的设计问题，先问用户，不要自己拍板；定下来后补进 DESIGN.md 的“决定记录”。
