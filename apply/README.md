# apply/ — 自动申请：准备、ATS 适配器、提交闸门

所属阶段：4、5、6。详细设计见 docs/DESIGN.md。

## 现状

- `accuracy.py`（阶段 4 第⑦步，D40）：填表准确度测试。从已配置的三个系统的招聘页挑和方向无关的岗位，按正式准备的方式定答案、填写、读回、截图，停在提交前；不写 `applications` / `form_answers` / `kb_pending`，只写 `applications/_tests/<run>/`（每岗位 `answers.md`、`result.json`、截图，总报告 `report.html`）和 action_log。命令 `accuracy-test [--count 60] [--resume-file PDF] [--pick-only] [--limit N] [--continue RUN]`；测试用单独的浏览器配置目录 `data/browser-profile-test`，不和 agent 抢。
- `folders.py`（阶段 3，D51）：每个岗位一个文件夹 `applications/日期_公司_岗位/`，里面的 `.job_id` 标明属于哪个岗位；`job.md`（链接、地点、薪资、JD 全文）、简历副本。D40 测试放 `applications/_tests/`。

- `browser.py`（阶段 4 第①步）：用电脑上已装的 Chrome（Playwright channel = chrome，不下载浏览器），配置目录 `data/browser-profile/`，和你平时的 Chrome 分开。默认可见（D52），顶部提示“请不要点这个窗口”；也可以后台。四道“不提交”锁：① 页面里拦截所有表单提交（submit 事件、form.submit()、requestSubmit()）；② `SafePage.click` 不点看起来是提交的按钮；③ `SafePage.press` 只在下拉组件里按回车；④ 拦截像是提交申请的后台请求（Greenhouse job_app、Lever /apply、Ashby submit 等）。只能去岗位自己的网址和已知招聘系统的域名。截图按顺序编号。只有 `submit.py`（阶段 5，五道检查通过后）能打开这些锁。

- `form.py` + `adapters/`（阶段 4 第②步）：把申请表读成统一的字段列表（问题、答案类型、填法、必填、选项、要不要打字搜索、所在部分、页面位置），只从页面结构读。Greenhouse 用公开岗位接口补全选项，公司官网的 gh_jid 岗位先按公司名找 Greenhouse 账号、再找嵌入的表；Lever 用表单自带的问题定义；Ashby 旁听页面自己取的岗位数据。命令 `form-read <岗位>`，什么都不填。
- `answers.py`（阶段 4 第③步）：为每道题定答案和来源（kb_exact / kb_semantic / generated / file），敏感题只用知识库，不敏感的必填选择题没有合适答案时由模型挑最合理的选项（guessed，D89），其余必填又答不了的进“等你回答”，选填答不了的留空（D54）；`save_plan` 写 `form_answers` 和 `kb_pending`。
- `fill.py`（阶段 4 第④步）：按答案填表、上传文件、搜索型选择框打字后点最匹配的一项（没有原词时非敏感题由模型挑，挑不出就问你）；填完重读页面接着处理新冒出来的题，逐项读回核对，列出空着的必填题和页面自己填的值，整页截图。命令 `form-fill <岗位> [--show --keep]`，停在提交前。
- `prepare.py`（阶段 4 第⑤步）：挑出符合条件的新岗位（D56），逐份准备：写 cover letter → 填表 → 存答案、问题、文件 → needs_answer / needs_takeover / ready（审核等级 + 内容指纹）；你答完问题后自动接着填。调度器每 10 分钟跑一次队列（每做完一份重新排：dashboard 上点的“现在开始”排最前；连续 3 份需要接手就保持停止，直到你重新打开）；命令 `prepare [岗位]`。
- `status.py`（阶段 4 第⑥步，D58）：只读，给 dashboard 算每个岗位的自动申请状态（未开始 / 排队 / 正在填第几题 / 等你回答 / 需要接手 / 已填好）、需要看一眼的项、截图，今天页汇总和列表标签；同一个待答问题在几份申请里只算一题。

## 职责

- `prepare.py`：对一个新岗位依次选简历 → 写 cover letter → 打开申请页 → 读表单 → 匹配答案 → 填写并截图 → 分级 → `ready`。
- `adapters/greenhouse.py`、`lever.py`、`ashby.py`（阶段 4）、`workday.py`（阶段 6）：导航、提取字段、填写、上传、识别成功页。共同接口写在 `adapters/base.py`。
- `form.py`：从 DOM / 可访问性树提取问题文字、类型、选项。
- `submit.py`：**唯一能点提交的地方**，实现 DESIGN 9.1 的五道检查。不允许其他任何代码点击提交按钮。
- 浏览器配置目录 `data/browser-profile/`（agent 专用，不是用户日常的 Chrome）。
- 验证码、登录异常、无法处理的页面 → `needs_takeover`，浏览器停在原地。

## 可复用的旧代码（reference/job-search-v1/）

skills/2-apply/job-apply/ats-playbook.md（必读）, job-apply/SKILL.md, auto-apply/SKILL.md, resumes/select_resume.py
