# web/ — 本地 dashboard（FastAPI + 静态前端）

所属阶段：1 起逐步增加。详细设计见 docs/DESIGN.md。

## 现状（阶段 2）

- `app.py`：FastAPI，只读接口 `/api/status`、`/api/today`、`/api/jobs`、`/api/jobs/{id}`；`static/` 里是“今天”“岗位”两页和详情面板（`app.css` 取自 `docs/ui/dashboard-carbon.html` 的样式）。2026-11-08 用户确认界面。
- `applications.py`（阶段 2，D46，2026-11-09 用户确认效果图）：读接口 `/api/apps`、`/api/apps/{id}`、`/api/pending`、`/api/mail-todo`；用户操作接口 `POST /api/jobs/{id}/applied`（我已申请）、`/api/apps/{id}/status`、`/api/apps/{id}/undo`（撤回邮件改的状态，并撤掉 Gmail 标签/归档）、`/api/emails/{id}/assign`、`/api/emails/{id}/not-job`。每个操作写 `action_log`（actor = user）。这些接口都不提交申请。`create_app(gmail_factory=...)` 让测试换成假的 Gmail。
- `uv run python -m agent run` 同时启动调度器和网页（http://127.0.0.1:8000）；`agent web` 只开网页。
- 中英文切换（D41）：右上角“中文 / EN”。界面文字都在 `app.js` 的 `STR.zh` / `STR.en` 里（静态 HTML 用 `data-i18n` 标记），新增文字两边都要写，`tests/test_web.py` 会检查两边的键一致、没有重名的键（重名时后一个悄悄覆盖前一个）；打分理由由 `collect/score.py` 写成 `{zh, en}`。所选语言存在浏览器 localStorage。
- 所有响应带 `Cache-Control: no-cache`，更新后浏览器不会用旧的样式和脚本。
- `kb_api.py`（阶段 3，D50）：`GET /api/kb`；`POST /api/kb/{id}`（改答案）、`/api/kb/{id}/delete`、`/api/kb/pending/{id}/answer`（以后都用 / 只用于这家公司）、`/api/kb/pending/{id}/later`。都写 `action_log`。
- 页面每 2 分钟刷新时，不会重画用户正在输入或选择的区域；用户点按钮或切换语言时总是重画。
- `manual_api.py`（阶段 3，D53）：`GET /api/jobs/{id}/manual`、`GET /api/jobs/{id}/file/{resume.pdf|cover_letter.pdf|cover_letter.docx}`（只认这三个文件名）、`POST /api/jobs/{id}/cover-letter`（约 30 秒，同一岗位同时只写一封）、`POST /api/jobs/{id}/open-folder`。
- `resume_api.py`（D49）：`GET /api/resume-reviews`；`POST /api/resume-reviews/{file}/items/{n}`（新内容：add / ignore；说法变了：replace / keep；简历里没写：keep / delete / delete_item）、`/done`（剩下的都保留）。今天页出现“简历更新”，右侧面板逐条处理。
- `auto_api.py`（阶段 4 第⑥步，D58）：`GET /api/jobs/{id}/auto`；`POST /api/jobs/{id}/auto/start`（现在开始 / 再试一次 / 重新填写，可选看着填或后台）、`/api/applications/{id}/answers`（面板里一次答几题）、`GET /api/applications/{id}/screenshots/{n}`、`POST /api/agent/pause`、`/resume`、`/prepare-on`（熔断后重新打开）、`/quit`（只在 `agent run` 下）。都写 `action_log`，都不提交。`/api/status` 带 `agent`（暂停、下次采集、熔断），`/api/today` 带 `auto`（今天页的待办），岗位列表每行带 `auto`（状态标签）。
- 岗位详情底部：“自动申请”（按钮上写状态）、“手动申请”、“打开岗位页”；顶栏“暂停 ▾”。不感兴趣、人脉在后面阶段加。

## 职责

- 页面：今天、岗位（含详情面板、自动/手动申请视图）、我的申请、人脉、知识库、检查页、设置。布局和视觉以 `docs/ui/dashboard-carbon.html` 为准。
- 前端是静态 HTML + CSS + 原生 JS，每 1–2 分钟拉一次接口；业务数据不存 localStorage。
- 颜色只用 CSS 变量，浅色和深色都要支持。
- **任何界面改动都要先给用户看并得到确认**（用户对旧版界面不满意，明确要求前端设计要找他确认）。
- 只监听本机和 Tailscale 网段。
- 批准接口写 `approvals` 表，带当时的 content_hash。

## 可复用的旧代码（reference/job-search-v1/）

不复用旧版 dashboard/template.html
