# 开始使用

这个文件夹是新 agent 的起点。里面还没有可运行的代码，但整个项目的框架和所有设计细节都在这里：设计文档、讨论记录、逻辑图、界面预览、配置文件初稿、数据库表、每个模块的说明，以及旧系统的副本。

## 文件说明

- `CLAUDE.md`：Claude Code 每次打开项目都会自动读取，里面是项目简介和不能违反的规则。
- `docs/DESIGN.md`：完整设计，我们讨论定下的所有内容都在这里。
- `docs/diagrams/`：四张逻辑图。
- `docs/ui/dashboard-carbon.html`：确认过的界面样子（示例数据）。
- `docs/discussion-notes.md`：我们整段规划对话的整理，每个决定为什么这样定都在里面。
- `docs/ui/`：风格预览 dashboard-carbon.html、线框图 dashboard-wireframe.html、首页截图。
- `docs/PROGRESS.md`：开发进度表，Claude Code 每完成一个阶段会更新。
- `config/`：采集方向、求职偏好、岗位来源（旧版的 229 个公司已经整理好）、模型、时间表。带 TODO 的地方需要你确认。
- `db/schema.sql`：数据库表。
- `agent/`、`collect/`、`apply/` 等目录：每个模块一个 README，写明它负责什么、属于哪个阶段、能复用哪些旧代码。
- `reference/job-search-v1/`：你旧 job search 文件夹的副本（只读，不会上传 GitHub）。

## 准备步骤

1. 把整个 `job-agent` 文件夹放到你 Mac 上一个固定的位置，比如“文稿”里。
2. 旧的 job search 文件夹已经复制在 `reference/job-search-v1/` 里了，你桌面上的原文件夹不用动。
3. 在 GitHub 上建一个**私有**仓库，名字随意，比如 `job-agent`。先不用上传，第一次开工时让 Claude Code 帮你连上。
4. 准备好 DeepSeek 的 API key，阶段 1 结束前用不到，可以先放着。

## 第一次打开 Claude Code

在 Claude Code 桌面版里打开 `job-agent` 文件夹，然后发这段话：

> 请按 CLAUDE.md 里“开工前按顺序读”的列表，把所有文档、配置、模块说明都读一遍，再浏览 reference/job-search-v1 里 DESIGN.md 第 10 节列出的旧代码。读完后用中文告诉我：你对项目的理解、你发现的文档之间不一致或不清楚的地方，以及阶段 1 你打算怎么拆成几个小步骤。先不要写代码，等我确认。

它回复的理解如果和你想的一样，就让它开始阶段 1；如果有偏差，直接纠正它，并让它把纠正的内容补进 DESIGN.md。
