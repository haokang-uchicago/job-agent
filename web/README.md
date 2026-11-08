# web/ — 本地 dashboard（FastAPI + 静态前端）

所属阶段：1 起逐步增加。详细设计见 docs/DESIGN.md。

## 职责

- 页面：今天、岗位（含详情面板、自动/手动申请视图）、我的申请、人脉、知识库、检查页、设置。布局和视觉以 `docs/ui/dashboard-carbon.html` 为准。
- 前端是静态 HTML + CSS + 原生 JS，每 1–2 分钟拉一次接口；业务数据不存 localStorage。
- 颜色只用 CSS 变量，浅色和深色都要支持。
- **任何界面改动都要先给用户看并得到确认**（用户对旧版界面不满意，明确要求前端设计要找他确认）。
- 只监听本机和 Tailscale 网段。
- 批准接口写 `approvals` 表，带当时的 content_hash。

## 可复用的旧代码（reference/job-search-v1/）

不复用旧版 dashboard/template.html
