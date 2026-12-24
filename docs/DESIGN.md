# job-agent 设计文档

版本 1.0，2026-11-07。来源：用户和 Claude 在 claude.ai 上的规划对话。这份文档是开发的唯一依据，有变化就更新这里，并在第 1 节追加一条决定记录。每个决定的理由和讨论过程见 `docs/discussion-notes.md`。

---

## 0. 背景和目标

用户：Hao，UChicago 学生，F-1 身份，需要 H-1B 担保。目标岗位是 2027 暑期实习和应届全职，方向为 DE、DA、DS、AI Engineer、PM。

旧系统（`reference/job-search-v1/`）是“在 Claude 会话里按 skill 文档手动执行脚本”，依赖 Claude in Chrome 插件操作浏览器。用户的学校企业账号无法使用这个插件，而且旧版 dashboard 页面太多、信息太密、筛选太复杂、看不出下一步该做什么。

新系统是一个**在后台按时自动运行的程序**，用户只在需要做决定时出现：

- 每天采集最新岗位，并为**所有**符合条件的新岗位自动准备申请，不设数量上限；
- 用户批准后提交（可批量批准）；
- 每天两次读 Gmail，自动更新申请状态；
- 管理 LinkedIn 联系人和联系计划；
- 用本地网页 dashboard（完整工作台）和 Discord（手机遥控器）两个界面。

---

## 1. 决定记录

| # | 决定 | 说明 |
|---|---|---|
| D1 | 运行方式：后台定时程序，模型只在固定环节提供判断 | 不再是会话驱动 |
| D2 | 采集方向：DE、DA、DS、AI Engineer、PM | 方向是配置，不写死在代码里，以后可增删（含给别人用） |
| D3 | 岗位每天采集 1 次（07:00），邮件每天检查 2 次（09:00、15:00） | 时间可在设置里改 |
| D4 | 所有符合条件的新岗位都自动准备，不设上限 | 准备包括选简历、写 cover letter、注册账号、填表 |
| D5 | 提交前必须由用户批准，固定开启 | 按风险分“可以直接批”和“需要看一眼”，前者可一键批量批准 |
| D6 | 两种批准方式：在 dashboard / Discord 批准由 agent 提交；或去网站上自己检查并提交 | 检查页默认第一种 |
| D7 | 知识库里没有的问题：停下来问用户，回答后自动存入知识库，再继续填写 | 用户可选“以后都用”或“只用于这家公司” |
| D8 | 默认跳过 JD 明确写了不提供担保的岗位 | 设置里可关闭 |
| D9 | Workday 等需要账号的网站：agent 自动注册，账号密码**明文**存在 `personal/` | 用户已确认接受明文；每个网站用随机生成的不同密码；`personal/` 不进 git、不放同步网盘。细节到阶段 6 再和用户讨论 |
| D10 | 邮箱：Gmail（UChicago 邮件已转发到 Gmail），通过 Gmail API 访问 | 只读 + 修改标签权限 |
| D11 | 开发在 Mac 上，测试完成后迁移到长期开机的 Windows 上运行 | 从第一天就跨平台；迁移时数据库和 `personal/` 直接复制，浏览器登录状态和 Gmail 授权在 Windows 上重做 |
| D12 | 模型：DeepSeek，统一先用 `deepseek-flash` | 写作类任务开思考模式，判断类任务不开；按任务可单独换模型 |
| D13 | 存储：一个 SQLite 文件作为唯一数据源 | 替代旧版的 rounds/ 快照 + tracker.json + 浏览器 localStorage |
| D14 | 前端：本地网页应用（FastAPI + 静态 HTML/JS），不用 Streamlit | 布局见第 7.6 节，视觉见 `docs/ui/dashboard-carbon.html`（Carbon 风格，按 GOV.UK 原则组织内容） |
| D15 | 远程：Discord 私人服务器做通知和快速批准；Tailscale 让手机访问 dashboard | dashboard 不暴露到公网 |
| D16 | LinkedIn 联系人：用户在自己浏览器里手动导出，agent 只负责等邮件、监控下载文件夹、自动导入 | agent 不自动操作 LinkedIn 网站 |
| D17 | 浏览器：Playwright 驱动 Chrome / Chromium，可以用 | 不能用的只是 Claude in Chrome 插件 |
| D18 | 简历：DA、DS、DE 三份新简历（用户在写）；AI E 和 PM 暂用旧版简历 | 所有事实来自一份事实总表 |
| D19 | 开发工具：Claude Code（桌面版）在用户的 Mac 上开发 | 本文档 + 根目录 CLAUDE.md 提供背景 |
| D20 | `profile/`（简历、事实总表、写作样本）不进 git | 2026-11-07 确认。个人信息不进 git；仓库里只放不含个人信息的格式样例 |
| D21 | 界面按 `docs/ui/dashboard-carbon.html` 原型实现，视觉以后再整体调整 | 2026-11-07 确认。每次界面改动仍先给用户看 |
| D22 | 用户背景：研究生，零全职工作经验。要求工作经验的岗位扣分、不排除，不要求经验的优先 | 2026-11-07 确认 |
| D23 | 只招美国公民 / 需要安全许可的岗位：扣分，留在岗位列表里，但**不自动准备** | 2026-11-07 确认。这是 D4“全部自动准备”的例外 |
| D27 | 只招博士、资深（Senior / Staff / Principal 等）的岗位直接排除 | 2026-11-07 确认。沿用 `preferences.yaml` 的 `phd_only_regex` 和 `seniority_regex` |
| D28 | 非目标领域的职位直接排除：硬件、财会、税务、审计、法务、护理/临床、制药、销售、招聘/HR 等 | 2026-11-08 确认。规则在 `preferences.yaml` 的 `field_regex`；GitHub 清单里分类为 Hardware 的也排除。主要防止 DA 的 “analyst” 把 “Tax Analyst” 这类职位带进来 |
| D29 | Workday 限速按每个招聘站计算：每站每分钟最多 30 次，最多同时查 4 个站 | 2026-11-08 确认。约 570 个站 × 14 个搜索词，约 1 小时跑完，07:00 开始、08:00 左右结束 |
| D30 | DA 方向保留所有 “analyst” 职位，包括和数据关系不大的（财务、运营、供应链等） | 2026-11-08 确认。2026-11-08 的数据里 DA 828 个，其中 429 个只因 “analyst / reporting” 归入 |
| D31 | 下架判断：连续 3 次完整采集都没再出现的岗位标为下架（次数可在 `sources.yaml` 改）；之后再出现自动恢复在招 | 2026-11-08 确认。只算“完整采集”（三类来源都跑了、GitHub 清单都下载成功），手动只跑部分来源的不算 |
| D32 | enrich 处理所有还没检查过的在招岗位（包括基准岗位，这样打分和岗位页都有 JD）；之后每天只查新出现的，以及被验证下架后又在清单里出现的 | 2026-11-08 实现时确定。网络失败的不留记录，下次重试 |
| D33 | 担保信息以证据最强的为准：只招公民/需要安全许可 > 明确不担保 > 提供担保 > 没写；清单和 JD 说法不一致时取更强的 | 2026-11-08 实现时确定 |
| D34 | H-1B 查询改为每家公司每年一次请求（不带职位过滤），在本地按职位归类；记录“是否担保过 H-1B”（total）和“担保过类似岗位”（filings）。旧缓存的 812 家数据不再使用 | 2026-11-08 实现时发现：h1bdata.info 带职位过滤时几乎不返回结果（Morgan Stanley 为 0），旧缓存同样受影响 |
| D35 | 打分 = 六项加权平均（0–100）：匹配度 28、担保 18、人脉 16、地点 14、薪资 9、新鲜度 8；权重在 `preferences.yaml` 的 `scoring.weights`，设置页可改。人脉在阶段 8 导入联系人前不计入（其余五项按比例算）。不设“公司/领域喜好”加分 | 2026-11-08 用户确认。匹配度 = 方向基础分 × 0.8 + JD 里出现的该方向 `key_skills` 比例 × 20（没有 JD 按一半算），再扣工作年限（D22：1 年 −5、2 年 −10、3 年 −20、4 年 −25、5 年以上 −30）、JD 只招博士生 −15、DA 标题里没有数据类词 −10（`title_core`，D30 保留的泛 analyst 排在后面）。担保：JD 写明提供 100；没写时按 H-1B 类似职位份数 ≥20 / ≥3 / ≥1 为 90 / 80 / 70，只有其他职位 60，没有记录 35，没查到 50；实习写明不担保 40（D24）；全职写明不担保、只招公民为 0。薪资 = 同类型岗位里的年化百分位，没写为 50。新鲜度：发布 7 天内满分，之后每天 −1.5，最低 30 |
| D36 | 地点分：芝加哥地区（含郊区）100 > 美国境内远程 75 > 其他 50；多个地点取最高 | 2026-11-08 用户确认。分数在 `preferences.yaml` 的 `location.tiers` |
| D37 | 只招 MBA 或只招本科生的岗位不做特殊处理，和普通岗位一样打分、自动准备 | 2026-11-08 用户确认 |
| D38 | 每次采集后给所有在招岗位重新打分，并用当前配置重新套用标题和地点规则；不再符合的岗位方向和分数清空、不在页面显示（不算下架）。只招公民（D23）和写明不担保的全职（D8）留在列表、标记“不自动准备” | 2026-11-08 实现时确定。这样设置页改了关键词或权重能马上生效 |
| D39 | 开机补跑：启动时，任务最近一次预定时间之后没有成功运行（collect 要求完整采集；暂停期间跳过的也算处理过）就补跑一次；开始超过 3 小时仍没结束的运行记为“中断” | 2026-11-08 实现时确定 |
| D40 | 填表准确度测试：自动申请做好后，用一批和用户方向无关的真实岗位（尽量多）测试填写准确度。只填到提交前一步并截图、记录每个问题的答案和来源，**绝不提交**（第 9 节闸门照常生效）；测试结果不进“我的申请” | 2026-11-08 用户提出。阶段 4（Greenhouse / Lever / Ashby）和阶段 6（Workday）各做一轮；具体数量、Workday 测试是否要为无关公司注册账号，到阶段 4 / 6 开始前再和用户定。2026-11-09 阶段 4 这一轮用户定了：60 个（三个系统各 20），上传 DE 简历；“无关”= 已配置的 Greenhouse / Lever / Ashby 公司招聘页上、地点在美国、标题不命中任何方向（含未开启的 ML）的岗位，每家最多 2 个（公司太少的系统放宽），按职能轮流挑；不写 cover letter（框留空）；会问用户的题只记在报告里，不进“等你回答”；结果在 `applications/_tests/<日期_时间>_phase4/report.html` |
| D41 | 界面中英文切换：顶部最右边放“中文 / EN”按钮，整个界面（导航、标题、按钮、筛选、详情面板、打分理由）一起切换；默认中文。演练模式提示移到更新时间左边，继续显示。打分理由同时存中英文两份（`score_reasons` 的 pros/cons 每条是 `{zh, en}`），担保标签由接口返回代码、由页面翻译。公司名、职位名、JD 保持原文 | 2026-11-08 用户提出并确认效果图。所选语言是界面偏好，存在浏览器 localStorage（“前端不用 localStorage 存业务数据”的唯一例外，见 7.6 节）；以后新增的界面文字都要两种语言都写 |
| D42 | 用户自己投的申请也进“我的申请”，两种方式：收到“已收到你的申请”这类确认邮件时自动建一条“已申请”记录（能对上岗位库就关联，对不上就建一条手动岗位）；岗位详情里有“我已申请”按钮，给没收到确认邮件的情况用。之后的拒信、笔试、面试邮件更新这条记录 | 2026-11-08 用户确认。自动申请到阶段 4–5 才有，在那之前邮件需要有记录可以对号入座 |
| D43 | 邮件不回看：正式运行从用户授权 Gmail 的那一刻开始，只处理之后收到的邮件。阶段 2 验收时另做一次“试分类”：最近 30 天的邮件只分类、在页面上给用户看，不打标签、不归档、不建记录、不改任何东西 | 2026-11-08 用户确认。用户还没开始申请，没有需要补的旧申请；试分类用来检查职位提醒、广告等会不会被误判 |
| D44 | Gmail 授权先用 Google Auth Platform 的 Testing 状态（用户本人是唯一测试用户），不发布正式版。Testing 状态下授权每 7 天失效：agent 发现失效时在 dashboard 顶部提示“Gmail 授权已过期”，用户运行一条命令在浏览器里重新同意；失效期间的邮件不丢，恢复后从上次读到的位置接着读 | 2026-11-08 用户确认。发布正式版要求应用主页和隐私政策链接放在自己拥有的域名下，个人项目不值得；迁移到 Windows 长期运行时如嫌每周重新授权麻烦再议 |
| D45 | Gmail 归类：每类求职邮件打一个 `job-agent/` 下的标签（已投递、拒信、笔试、面试、补材料、Offer、可疑），只有拒信归档（移出收件箱，不删除）。**学校发来的邮件（发件人 uchicago.edu 及其子域名）永远不改动**，无论分成哪一类；公司发到用户 UChicago 地址再转发来的邮件照常处理。只有把握大的结果才改 Gmail：置信度 ≥ 0.7 打标签，拒信 ≥ 0.85 才归档，更低的只在 dashboard 上显示。“其他”和 LinkedIn 邮件不改。不删除、不移到垃圾箱、不标已读。每个改动写 `action_log`，可撤回；dashboard 上每封邮件都有“在 Gmail 里打开”链接 | 2026-11-09 用户确认。中途曾决定 Gmail 完全不动（只读），用户考虑后改回整理邮箱，只排除学校邮件；那一版第④步已用 git 撤销（c072776）后重做 |
| D46 | “我的申请”和邮件事项的界面：今天页“需要你处理”列出近 7 天（或还没到截止日）的笔试、面试、补材料、Offer 邮件和近 7 天的可疑邮件，每条一个“在 Gmail 里打开”按钮，另有一条“N 封邮件待确认 → 去归类”；Gmail 授权过期或没连接时顶部提示。我的申请页：最上面“待确认”（选归到哪份申请或新建，或标为不是求职邮件），下面五列看板（待申请、已申请、笔试、面试、Offer），被拒和放弃收进底部折叠区。状态在申请详情里用下拉框改（不做拖动，避免误操作）；邮件改的状态可“撤回这次改动”，同时撤掉那封邮件的 Gmail 标签和归档，邮件回到待确认。岗位详情底部加“我已申请” | 2026-11-09 用户确认效果图 |
| D47 | 新简历写好前的替身：五个方向都用旧版 Classic 样式，放在 `profile/resumes/`：DS.pdf、DA.pdf（DA 没有单独的旧版，用 Data Scientist）、DE.pdf、AI_E.pdf、PM.pdf。用户写好新的 DA、DS、DE 后直接替换同名文件 | 2026-11-09 用户选 Classic（招聘系统解析最稳）。回答了第 12 节“三份新简历完成前用哪份做测试” |
| D48 | Cover letter 模板：用户之后会提供自己的模板，到时 cover letter 按那个模板写。拿到之前，先用旧版 Stripe 那封（`resumes/cover-letters/stripe-8128745.json` 和对应的 docx / pdf）当模板 | 2026-11-09 用户提出。模板到了要替换 prompt 和渲染格式，并重新测试。2026-11-12 用户给了模板：UChicago Career Advancement 的写法说明 + 自己写给 William Blair 的信；提示词和排版已按它改（Times 12 号、1 英寸页边距、左对齐抬头、Dear Hiring Manager，不提推荐人） |
| D49 | 换简历后提醒更新事实总表：agent 运行时每 5 分钟给 `profile/resumes/` 里每个文件算内容指纹（SHA-256），和数据库里记下的比较（第一次只记下来）；变了或多了新文件，就读出简历文字，由模型（resume_diff）和 `facts.yaml` 对比，列出三类差别：**新内容**（选加到哪个经历 / 项目下，或新建一个项目；或忽略）、**说法变了**（数字、工具、职位等不同；改成新的或保留原来的；只是改写措辞不算）、**简历里没写**（事实总表里有、这份简历没有：**问用户保留还是删除**；某个经历或项目整个都不在新简历里时，可以一步“删除整个”）。今天页“需要你处理”出现一条，面板里逐条处理，“全部处理完”只会保留、不会删除。**只有用户点了才改 facts.yaml**，改之前备份到 `profile/backups/`，改完必须通过格式检查，否则自动恢复；注释和顺序保留。agent 没开时换的简历，下次启动时发现 | 2026-11-09 用户确认；“简历里没写的要问保留还是删除”是用户后来补充的（原先只提醒）。实测：在 DS 简历里改一个数字、加一条新经历，模型都找到了（约 12 秒）；但“简历里没写”的会漏报一部分（DS 简历没有的 5 条 ADSP 31011 课程项目没列出来），漏报只会导致保留，不会误删 |
| D50 | 知识库页：顶部“等你回答”放申请表遇到的新问题（写明来自哪份申请，回答时选“以后都用”或“只用于这家公司”）；没有答案、可以提前填的问题折叠在一行里，每个可以“保存”或“申请时再问我”。下面“已记录的答案”按全部 / 固定信息 / 通用 / 公司专用 / 敏感筛选并可搜索，行内编辑、删除（删除前确认）。用户在页面上改过的敏感答案算作确认过。导入 kb_seed.yaml 只加新问题，不覆盖已有答案 | 2026-11-09 用户确认效果图 |
| D51 | 每份申请一个文件夹：`applications/`（项目根目录下，和 config、profile 平级，不进 git），子文件夹名“日期_公司_岗位”（如 `2026-11-10_Stripe_Data-Science-Intern`）。里面放：这次用的简历（复制一份，以后换简历不影响）、cover letter 终稿 PDF 和 Word、`drafts/`（草稿和历次修改）、`job.md`（链接、地点、薪资、JD 全文，岗位下线也能看）、`answers.md`（申请表每个问题填了什么，阶段 4 起）、`screenshots/`（每页和成功页截图，阶段 4 起）。填表准确度测试（D40）放 `applications/_tests/`，不混进来。数据库 documents 表记下每个文件的位置，dashboard 上能直接打开 | 2026-11-09 用户提出并确认 |
| D52 | 自动填表时用户可以选看或不看：后台填（看不到窗口）或可见的浏览器窗口（看着 agent 一格一格填）。**默认可见**，采集后自动准备的也一样（会一个接一个弹窗）；以后在设置里可以改成默认后台，岗位详情里点“自动申请”时也能单独切换。可见时页面顶部显示“agent 正在填写，请不要点这个窗口”；填完再从页面上把每个字段读一遍核对，被人改过或没填上的重新填，还不对就标为需要你看。无论哪种都只填到提交前一步 | 2026-11-09 用户提出并选“默认可见”。误点的处理（顶部提示 + 填完核对）是技术细节，按这个做 |
| D53 | 手动申请视图（岗位详情面板里切换，不跳页）：岗位详情底部“手动申请”放第一、“打开岗位页”第二（阶段 4 起“自动申请”放最前）。视图里有：申请页（写明招聘系统）、推荐简历下载、cover letter（没有就“生成”，有就显示核查结果、字数、页数、版本，可下载 PDF / Word、重新生成）、申请文件夹（在访达 / 资源管理器里打开）、常用答案（联系方式、学历、工作授权、EEO 四组，一键复制，可搜索其他答案；公司专用的不放）；底部“我已提交，标记为已申请”，点了以后这个岗位文件夹里的文件归到这份申请 | 2026-11-09 用户确认效果图 |
| D54 | 申请表里的选填题：知识库有答案就照填（领英、代词、EEO 等）；知识库没有答案就留空，不问用户、不让模型写（包括选填的开放题和选填的敏感题），检查页列出“留空了哪些”。必填题照旧：知识库有就用，开放题由模型根据事实总表写，敏感题或没有答案的进“等你回答” | 2026-11-09 用户确认。问得最少；旧版知识库里用户也写过“选填的开放题留空” |
| D55 | 自动准备时，招聘系统在提交前自己发出的内容照常放行：Lever 选简历后上传解析（parseResume），Ashby 边填边存（ApiSetFormValue），Greenhouse 选文件后把文件传到它的文件存储（S3），填的文字提交前不发（2026-11-09 实测）。只拦截提交本身（四道锁不变），所以这些只是对方服务器上没提交的草稿，不算申请 | 2026-11-09 用户确认：“只是相当于一个缓存留在他们服务器里，不算提交就 OK”。另一个方案（准备时拦住、批准后重填再发）被否决 |
| D56 | 自动准备不设分数门槛：每天所有符合条件的新岗位（在招、有方向和分数、不是要求公民、全职岗位不是明确不担保，阶段 4 只限 Greenhouse / Lever / Ashby）按分数从高到低依次准备。`preferences.yaml` 的 `application.auto_prepare_min_score`（分数门槛）和 `daily_prepare_limit`（每天份数上限，按分数从高到低）默认都不设，以后新岗位太多时再填。打分里的新鲜度（7 天内满分，之后每天 −1.5，最低 30，权重 8）让新发布的排前面 | 2026-11-09 用户确认：“没有每天的固定数量，新岗位不多就都申请，只是多花几分钱和时间”。实际每天新增 10–30 个，阶段 4 能自动填的约六分之一 |
| D57 | 桌面应用：Mac 桌面上一个“Job Agent”图标（白底蓝色字母 J，右上角蓝点；`desktop/icon.svg`），双击后如果 agent 没在运行就在后台启动（定时任务 + dashboard，同 `agent run`），再用 Chrome 的应用窗口（没有地址栏和标签页）打开 dashboard；已在运行就直接开窗口。关掉窗口 agent 继续运行（它有定时任务），停任务用 dashboard 的暂停。应用放在项目的 `desktop/`（不进 git，`agent make-app` 从图标源文件生成），桌面上只放一个快捷方式。Windows 迁移时另做同样的快捷方式。macOS 保护桌面文件夹，应用要在“完全磁盘访问权限”里授权一次；授权跟着这一次生成的应用，所以只在内容变了才重新生成 | 2026-11-09 用户提出“做成桌面上可点击的、有图标的应用”，三个图标里选了第三个（字母 J） |
| D58 | 自动申请视图和暂停开关（阶段 4 第⑥步）：顶栏“暂停 ▾”菜单里有“暂停 agent”（不采集、不读邮件、不准备新申请，正在填的那份填完才停；暂停后顶栏按钮变成黄色“继续”，今天页顶部有提示）和“退出 agent”（关掉后台程序，先确认；只开网页时不能用）。岗位详情底部“自动申请”放第一，按钮上写状态；视图沿用原型的五步进度：未开始（选看着填 / 后台填，显示排第几，可以“现在开始”）、排队中、正在填（第几题）、等你回答（这份申请的题直接在面板里答，一键保存并继续）、需要接手（停在哪、为什么、截图；手动申请或再试一次）、已填好（“需要你看一眼”排最前：cover letter、agent 写的、相近答案、页面自己填的；知识库原答案折叠；截图；“检查并提交”到阶段 5）。今天页的待办：等你回答汇总成一条、需要接手和已填好每份一条（超过 3 份已填好合成一条）。岗位列表在职位后面显示状态标签。知识库“等你回答”：几份申请问同一题只出现一次，有选项的直接显示表上的选项（4 个以内用按钮，多选用可多选的按钮，其他用下拉），问的是某一家公司时默认只用于这家。熔断（§9.3）：连续 3 份需要接手后自动准备保持停止，直到你在今天页点“继续自动准备”；停止期间你自己点的“现在开始 / 再试一次”照常做 | 2026-11-09 用户确认效果图。实现时和效果图的差别：列表行不写“Workday：还不能自动填”（大多数岗位都是，太吵；改在详情面板的按钮上说明）；不显示“大约几分钟后开始”，只显示排第几；去掉“选项是这张表自己的所以只给这家公司用”这条规则 |
| D59 | 待回答的问题带上表上的说明（2026-11-10，效果图用户确认）：表单题目自带的说明文字存进 `kb_pending.description`，回答面板、知识库页、今天页在题目下面显示“表上的说明”，超过 600 字先显示 3 行、点“展开全文”；说明里提到公司名时，回答范围默认“只用于这家”。题目相同但说明不同的算两道题（比如都叫 “Privacy”，一个是确认读过隐私声明，一个是同意发广告），不合并、分开问。保存答案时说明一起存进 `kb_entries.description`：带说明的答案只在说明相同时按原文直接用，说明不同交给模型按意思判断（模型能看到两边的说明）；不带说明的老答案照旧按题目直接用。用户 2026-11-10 追加要求：题目在表上属于哪个部分（如 Education）也要显示，否则看不出问的是什么（Enova 的 “Start date month” 是教育经历的开学月份，不是实习开始月份）。效果图用户确认后实现：`kb_pending.section`，题目上方显示「表上所在部分：Education」（部分名照表上原文）；同名不同部分的题分开问；Education / Employment 这类部分里的题措辞太泛，存进知识库时带上部分名（“Start date month (Education)”），不会被另一部分的同名题直接用；模型对答案时也能看到所在部分 | 用户在 Point72 的 “Privacy” 题上只看到一个词，不知道问的是什么；同一个短标题在不同公司意思不同，存成一个答案会填错 |
| D60 | 已经申请过的岗位（提交及之后的状态：已申请、测评、面试、offer、被拒）留在“岗位”列表和“今天”页的新岗位里，排序不变，标“✓ 已申请 月/日”，公司名和职位名变浅；详情面板顶部写明哪天申请、怎么知道的（确认邮件 / 你标记的）和现在的状态，底部不再有“自动申请 / 手动申请”，改为“在‘我的申请’里查看”和“打开岗位页” | 2026-11-11 用户在 William Blair 上发现（已申请却还显示“手动申请”）；选了“留着，标已申请”，效果图 `docs/ui/mockup-applied-tag.html` 确认 |
| D61 | 经历的出处改为**这个岗位要上传的那份简历**，不再是事实总表：cover letter 和表上的开放题只用这份简历里写的内容，事实核查也对照这份简历（每个数字都要在简历或 JD 里找得到，每段要注明用了简历的哪几行）。同一段经历在不同简历里写法可以不同，各用各的。发给模型的简历文字先去掉邮箱、电话和链接。基本信息后来放进知识库，事实总表删除（D62） | 2026-11-12 用户提出“直接看对应岗位的简历”，并指出同一经历在不同简历里的描述会不一样；事实总表一条经历只能存一种写法，会逼用户二选一，还会让别的简历上的真实内容被核查拦下 |
| D62 | 删除事实总表 `profile/facts.yaml`：基本信息（姓名、城市、电话、邮箱、链接、学校、学位、入学和毕业时间、GPA、工作经历的公司 / 职位 / 地点 / 时间、荣誉、语言）只放知识库的固定答案；cover letter 抬头也从知识库读（Full name、City and state、Phone、Email、LinkedIn / GitHub profile）。换简历后的检查（D49）暂时只记下哪份简历变了；“核对简历上的基本信息和知识库是否一致”是下一步，界面先做效果图。旧的“简历和事实表不一样”提醒全部关闭。原文件备份在 `profile/backups/facts-final-2026-11-12.yaml` | 2026-11-12 用户：事实表只剩基本信息，这些就是知识库，存两份会像 B.S. / B.A. 那样两边都要改 |
| D63 | 自动准备可以只做某些方向、也可以包括基准之前的旧岗位：`preferences.yaml` 的 `auto_prepare_directions`（null = 所有方向）和 `auto_prepare_old_jobs`（false = 只做新岗位，即 D4）。现在设为只做 AI E、包括旧岗位：只有 AI E 简历是定稿，用它把所有 AI E 岗位（Greenhouse / Lever / Ashby 上 77 个）填到提交前一步，同时当作测试，阶段 5 用它们测提交。开始前清空了所有没提交的申请（19 份：填好的答案、待回答的题、文件记录删掉，申请文件夹挪到 `data/backups/applications-cleared-2026-11-12/`，数据库先备份）；William Blair（已提交）和知识库答案保留 | 2026-11-12 用户提出并确认“清空，只做 AI E” |
| D64 | 简历按岗位微调：每个岗位先由模型（`resume_tailor`）对比 JD 和这个方向的简历决定要不要微调——简历已经把 JD 最看重的放在前面就不改（多数岗位），JD 看重的在简历里靠后或说法不同才改。只能：调技能栏里的顺序、技能行的顺序、同一段经历里 bullet 的顺序，最多改写 3 条 bullet 的用词（用 JD 的说法讲同一件事）；不加不删经历、工具、技能，不改数字、日期、职位、学历。程序逐条检查（技能不变只换顺序、bullet 只在本段内换、改写后数字不变、长度最多多 10%、不出现简历里没有的工具或名字、导出后一页），不通过的改动丢掉，全不通过就用原版。从 `profile/resumes/<方向>.docx` 改，用 LibreOffice 导出 PDF（Word 和 PDF 内容不一致时不微调）。每个岗位只决定一次（`tailor.json` 记下改了什么、为什么、丢掉了什么）；微调过的申请审核等级为“需要看一眼”；cover letter 和开放题用这份简历。上传的文件和岗位文件夹里的文件名带公司名：`Hao_Kang_Resume_<公司>.pdf`、`Hao_Kang_Cover_Letter_<公司>.pdf`（不微调的也一样） | 2026-11-12 用户要求，Moody's 样稿确认“就这样”；用户选装 LibreOffice（免费、Mac 和 Windows 都能用、和用户原来导出的 PDF 一致） |
| D65 | 从知识库推答案（补充 D7、§7.2 第 5 步）：表上的题在知识库里找不到同一个问题时，模型可以读用户的全部知识库条目和这份申请上传的简历，推出答案（例：第 83 条“愿意搬家”→“能每周 5 天在旧金山办公室上班吗：Yes”；“现在住芝加哥”→“住在湾区吗：No”；工作经历→“在 Sony 工作过吗：No”），交回答案、用了哪几条、一句中文理由。程序检查：引用的条目存在、选的选项在表上。不敏感的推出答案直接填，这份申请为“需要看一眼”，检查页显示依据和理由。敏感题（CLAUDE.md 硬性规则 6）只能从用户的知识库条目推、不能从简历推，不能把用户的 Yes 推成 No；推出的敏感答案只是预先选好，用户一键确认后才用。推不出来的才问用户。知识库增加“通用规则”类条目，一条覆盖一类问题，用户随时可改，改了以后相关的题都跟着变：到岗和搬家、出差比例、隐私 / 条款 / “信息真实”声明、实习和全职最早开始时间等。推出并经用户确认的答案不另存新条目，只把这个问法记在所依据的条目下：下次同样问法直接用，不再推、不再确认；原条目改了跟着变。这需要新表，改数据库结构前先问用户。用户没用建议、自己改的答案存成新条目。“等你回答”的每道题加一句中文解释（在问什么）和建议答案及理由，效果图确认后实现 | 2026-11-13 用户：第一轮 AI E 填完后有 135 道题等回答，很多看不懂问的是什么，也觉得很多可以让模型答。按内容分：签证和身份约 30、到岗地点约 35、时间约 17、声明约 15、简历能答约 15、只有用户知道约 15–20；约三分之二能从已有答案、简历或几条通用规则推出。用户确认这个思路 |
| D66 | 最近一次完整采集没看到的岗位先不填（补充 D26、D31）：岗位要连续 3 次完整采集都没出现才算关闭，但只要最近一次完整采集没看到，多半已经关了。准备队列不再为这种岗位开始新申请；已在排队（preparing）的申请也先不自动继续，状态不变，等之后的采集再看到这个岗位就接着做，用户点“现在开始”也照样做。手动添加的岗位不受影响。起因：2026-12-15 重做时连着遇到已关的岗位，触发了“连续 3 份填不了就停”的安全停止。 | 2026-12-16 |
| D67 | “等你回答”页改成挑选式（原型 v2，用户 2026-12-20 确认；落实 D65）：每道题先由模型用中文解释在问什么，并给 2～4 个推荐回答，按好坏排好，每个写着中文意思和依据（知识库第几条、简历哪一行），有代价的回答用红字提醒；程序检查后才显示：选项必须是表上原样的选项，引用的条目和简历行必须存在，敏感题只能依据知识库、不能依据简历，把用户的 Yes 推成 No、或用范围更宽的条目回答“现在或将来 / 任何雇主”的回答不能标“最推荐”。第一个通过检查的回答默认选中并标“最推荐”；个人选择（AI 记录面试、一年制项目）不标推荐；推不出来的只给输入框。用户点一个就保存并继续那份申请；“都不合适”才自己写。不敏感、有最推荐的题可以一键全部用最推荐，敏感题只能一道一道点。选的是只依据知识库条目推出的回答时，不另存新条目，而是把这个问法记在依据的条目下（kb_aliases 表）；以后同样的问法直接用，依据的条目一旦改动或删除，这个问法就作废、重新推。推荐回答存在 kb_pending.suggestion，agent 每次准备检查后补一批。 | 2026-12-20 |
| D68 | 用户定的常设规则（2026-12-20）：必选的同意、确认、条款类题（隐私声明、服务条款、仲裁协议、“信息真实”确认、AI 记录面试同意等）一律选同意，不再问用户；可选的同类题照 D54 留空（营销短信、把简历分享给合作公司不会被勾）。问事实的题（“你有没有和雇主签过协议”“你满 18 岁吗”）和签证、薪资、搬家出差等不算同意类。必选的人口统计题（性别、种族、退伍军人、残障、性取向等）先用知识库里的答案；知识库没有的，选表上的“不愿回答”选项，没有这个选项才问用户。这两类答案来源记为“按你的规则”，不需要“看一眼”。补充硬性规则 6：这是用户本人确认的通用答案。 | 2026-12-20 |
| D69 | 一页批量批准和提交（阶段 5，原型 `docs/ui/mockup-batch-approve.html` 用户 2026-12-20 确认）：“今天”页的待办“已填好 N 份，等你批准”进入批准页，所有已填好的申请列成一张清单，默认全选，按匹配分排序；每份用标签写 agent 动过什么（简历微调几处、cover letter、agent 写的回答、按知识库答的敏感题、留空的选填题），展开能看简历改动、agent 写的回答原文、敏感题和依据、简历 / cover letter / 截图链接。勾选后点一次“批准选中的”（再确认一次）写入批准记录（§9.1 第 1 道，channel = dashboard）。agent 每次检查准备队列前，先按匹配分从高到低一份一份提交已批准的（同一个线程、同一时间只开一个浏览器）。内容指纹改为按数据库里存的内容算：表单地址 + 存好的每个答案 + 上传文件的哈希；批准后答案或文件变了，批准自动作废（第 2 道）。提交时重新打开网页，按存好的答案重填，不再让模型重答，保证交出去的就是批准的那一版；先答了才出现的题（如 Greenhouse 的种族）出现时用它存好的答案；表上多了没存答案的必填题、存好的答案没地方放、或者答案填不进去，就不交，转“要你接手”并写明原因（页面没加载完时先刷新重试一次）。第 4 道：页面在岗位自己的招聘页（同一网址的 /application、/apply）就算对得上，否则页面上要看得到职位名和公司名。第 5 道：DRY_RUN 开着时走到点提交前一步、截图，批准记录用掉，状态仍是已填好（要真交得重新批准）。真交时：点击前先把批准记录标成已用、写 `submit_clicked`（第 3 道，中途崩溃也不会交两次）；只为这一次点击关掉浏览器锁 1 和锁 4，点完马上恢复；30 秒内看到感谢页或确认网址就标“已提交”，否则转“要你接手”：“点了提交但没看到确认，先查网站或邮件再决定要不要重试”。顺带修了 Ashby 多选框题只认第一个框的问题（“Pronouns”勾不上 He/Him）。 | 2026-12-20 |
| D70 | 打不开、出错的申请直接跳过；提交看网站回复；推荐回答暂停时也生成（用户 2026-12-21） | ① 准备申请时打不开申请表，直接标成“不申请”（dismissed，原因写“skipped by the agent”），不进“要你接手”；② 填的时候页面出错，最多试 3 次（重试 2 次），还不行同样跳过；跳过也计入“连续失败 3 次停队列”；③ 提交后看网站对提交请求的回复：明确收下算已提交，明确拒绝/请求没发出/点了没反应算没交上（可重新批准再试），发出去没回音转给用户确认、不自动重试；最多等 90 秒；④ 遇到人机验证（Ashby reCAPTCHA、Lever hCaptcha、Greenhouse captcha-failed）不绕过、不读邮件验证码，算没交上；⑤ 推荐回答（D65/D67）在 agent 暂停时也会生成，只调模型、不改动外部；⑥ `agent submit --only greenhouse,lever --limit N` 可以只交一部分（仍走 submit.py 五道检查） | 用户：表打不开自己也没办法；页面坏了重试一两次就够；不想自己打字 |
| D71 | 只自动提交 Greenhouse（用户 2026-12-21） | `config/preferences.yaml` 的 `application.auto_submit_ats`（现在是 `[greenhouse]`）：agent 只自己提交这些系统的已批准申请；Ashby、Lever 的批准保留，批准页显示“这个系统有人机验证，agent 不自动交”，等“agent 填好、你自己点提交”的流程；手动命令 `agent submit` 不受这个设置限制 | Ashby（reCAPTCHA）和 Lever（hCaptcha）自动提交基本过不了验证，还可能白白用掉批准 |
| D72 | 有人机验证的申请：agent 填好、你自己点提交（原型 `docs/ui/mockup-handoff-submit.html` 用户 2026-12-21 确认） | 批准页最上面“要你自己点提交”：列出已批准、但 agent 不自动交的申请（不在 `auto_submit_ats` 里的系统，或之前自动提交被验证拦下的）；点“打开填好的表”，`apply/handoff.py` 用单独的浏览器（`data/browser-profile-handoff`）一次一份，调 `apply/submit.py` 的 `handoff_one`：先过检查 1–3 和 5，按批准的答案重填、过检查 4，然后关掉自己的防误提交锁、显示绿色提示、滚到提交按钮，等你点（最多 20 分钟）；看到确认页或网站回复收下，记成已提交（来源 user）并用掉批准；你关掉窗口或点“不交了”，状态和批准都不变。agent 在这里从不点提交 | Ashby、Lever 和部分 Greenhouse 的验证只能人过；填表仍由 agent 做 |
| D73 | 批准前看全部答案、就地改（原型 `docs/ui/mockup-approve-all-answers.html`） | 批准页展开一份申请时，按表上的顺序列出每道题填的答案；每题都能点“改”：选择题列出表上的选项点选，文字题直接改，文件只能在这份申请里换。改的只是这份申请存的答案（form_answers，记成“你改的”），提交时按存的答案重填，所以会用改后的；勾“也存进知识库”才同时存成通用答案。改了以后指纹变了，之前的批准自动作废、要重新批准；正在提交或正在交给你点提交的那份不能改。每次修改记入 action_log（answer_edited）。 | 2026-12-21 |
| D74 | 简答题让 AI 润色（原型 `docs/ui/mockup-polish-answer.html`） | 批准页改文字题时、“等你回答”页自己写时，输入框下有“让 AI 润色”。模型只拿到题目、你写的文字、公司和岗位名，返回改写和至多一句中文提醒（可以补什么，但不替你加）；程序检查改写里没有你没写的数字、长度不超过原文的约 1.6 倍，不过就重试一次，再不过就报错、你写的不变。改写放在输入框下面对比（改写较多的词标绿），你点“用这个”才替换，之后照样要点保存。选择题和敏感题没有这个按钮。任务 answer_polish（不开思考模式）。 | 2026-12-21 |
| D75 | 成绩单统一上传 | 用户的非正式成绩单放在 `profile/documents/transcript.pdf`（不进 git；现在只有 UIUC 本科）。表上文件题的问题里有 transcript，就自动传这一份（上传时改名为“姓名_Unofficial_Transcript_公司.pdf”），不再问用户；其他文件（作品、写作样本）照旧要用户给。文件题不再生成文字推荐回答。 | 2026-12-21 |
| D76 | “我的申请”加“已填写”一栏 | 原来的“待申请”拆成“准备中”（准备中、等你回答、要你接手）和“已填写”（已填好、停在提交前）。“已填写”顶上有“去批准全部”按钮；卡片写着哪天填好；点一张卡片直接到批准页，这一份展开、只勾选这一份，底部按钮就是“批准选中的 1 份”。从别处进批准页照旧全部勾选。2026-12-22 用户确认原型。 |
| D77 | 自动提交的窗口被关掉 | agent 自动提交时，如果在点提交之前浏览器窗口被关掉（常常是用户以为是多开的窗口），什么都没发出去，所以不转“要你接手”：批准保留、状态还是已填好，这一轮先停，下一轮重新打开窗口再交。点了提交之后才被关掉的，照旧转给用户确认，不自己重试。 |
| D78 | 自动提交用全新的浏览器 | agent 长期用的浏览器资料（data/browser-profile）在提交过申请后留下了状态，之后重新填 Greenhouse 表时下拉框填不进去（Country、Location、School 等），被判成“表变了”。全新浏览器 43 秒就能填好。所以每一轮自动提交都开一个新的、空的临时浏览器资料；提交不需要保存登录。准备申请和交给你点提交的窗口暂时不变。2026-12-22。 |
| D79 | 申请邮箱改用 Gmail；Greenhouse 的邮件验证码自动读取填写（用户 2026-12-22） | ① 知识库的 Email 和所有没提交的申请里存的邮箱，从学校邮箱换成 agent 连着的 Gmail（学校邮箱转到 Gmail 的邮件里收不到 Greenhouse 验证码）；已提交的不动；原来的批准随之作废，要重新批准。简历（profile/resumes/AI_E）和没提交的申请里已生成的简历、cover letter 也一起换成 Gmail（用户 2026-12-22），改前备份在 profile/resumes_backup_2026-12-22 和 data/backups/application-docs-before-gmail-2026-12-22.tgz。② Greenhouse 人机验证不通过时会回 `captcha-failed` 和 `security_code_recipient`，并把 8 位验证码发到表上的邮箱：agent 只读 Gmail（不打标签、不点链接），找点提交之后收到的、Greenhouse 发的、写着这家公司的验证码邮件，最多等 3 分钟，填进页面的 8 个格子（`#security-input-0..7`）再点一次提交；验证码不写进任何日志。等不到或填不进去，就算没交出去，转给用户。这一步仍在 `apply/submit.py` 里、同一次批准之内。用户认为这跟手机自动填短信验证码一样，是自己的邮箱、自己批准过的申请。 |
| D80 | 自动提交在单独的进程里跑（2026-12-23） | agent 不再在自己的进程里提交：每轮有已批准的申请时，另开一个 `python -m agent submit --stop-when-paused` 进程，走同一个 apply/submit.py 和五道检查，交完把结果写回日志；暂停后它交完手上这份就停。原因：在长时间运行的 agent 进程里，浏览器慢了五六倍，下拉框和简历填不进去，Forward Networks 点完提交后还卡了 17 分钟；同样的代码在单独进程里一份不到一分钟（2026-12-23 用这个方式交上 9 份，其中 Anthropic 自动读了邮件验证码）。根本原因没查清。代价：批准页上“正在提交”的提示看不到了。“打开填好的表给你点”（D72）还在 agent 进程里跑，可能有同样的问题 |
| D81 | 填表和“打开填好的表给你点”也在单独的进程里跑（2026-12-23） | 和 D80 一样：每轮有要填的岗位时，agent 另开一个 `python -m agent prepare --stop-when-paused` 进程跑填表队列；暂停或有新批准时，它填完手上这份就停。每个“打开给你点”的窗口也是一个单独的 `python -m agent handoff` 进程，agent 只管排队和页面上的状态；“不交了”通过一个取消文件通知那个进程关窗口；agent 退出时这两种进程都会被关掉（都不会提交）。每次点“打开给你点”都写进 action_log（handoff_requested），以后能查清楚是谁、什么时候打开的窗口。有填表进程在跑时，页面每 5 秒刷新一次，否则还是 2 分钟。原因：在 agent 进程里，点“现在开始”后要等 97 秒浏览器才开始填；单独进程只要 8 秒。 |
| D82 | Job Agent 同时只留一个窗口（2026-12-23） | 双击 Job Agent 时，如果窗口已经开着，就把它调到最前面，不再开新的；只有没有窗口（或只剩最小化的窗口）时才开一个新的。关掉窗口就是关掉，agent 照样在后台跑。万一还是有两个窗口（比如从最小化状态重开），新窗口一加载完就成为“当前窗口”，旧窗口每 15 秒问一次 agent，发现自己不是当前窗口就自己关掉（`POST /api/window`）。原因：以前每次重启 agent 或打开 app 都会多一个一模一样的窗口，叠在一起，点叉关掉一个又露出下一个，看起来像关不掉。 |
| D24 | D8 只适用于全职岗位；实习即使写明不提供担保也保留 | 2026-11-07 确认。F-1 实习可以用 CPT |
| D25 | 岗位 id = 规范化链接（去掉跟踪参数等）的 md5，不含来源；再按“公司 + 职位 + 类型”合并跨来源重复 | 2026-11-07 确认。避免同一岗位从不同来源抓到时被当成两个、被准备两次 |
| D26 | “今天新出现”按 `first_seen` 的日期（`schedule.yaml` 的时区）计算；第一次采集只作为基准，不算新岗位；每个岗位最多自动准备一次 | 2026-11-07 确认 |

---

## 2. 整体架构

见 `docs/diagrams/1-architecture.png`。

```
外部来源 ──> Agent 程序（Python，用户电脑上）──> 两个界面
             ├─ 调度器（APScheduler，程序内）
             ├─ 采集模块        每天 07:00
             ├─ 自动申请模块    采集完成后；用户批准后提交
             ├─ 邮件模块        每天 09:00、15:00
             ├─ 人脉模块        用户点按钮时
             ├─ 资料层（用户维护的 YAML / 文件）
             ├─ SQLite 数据库（唯一数据源）
             └─ LLM 客户端（DeepSeek，只进出文字）
```

三者分工：Python 程序负责流程（什么时候做什么），Playwright 负责在浏览器里动手，DeepSeek 只在需要“读懂”或“写作”时被调用，返回固定格式的结果。

模型被调用的地方只有这些：表单问题与知识库的语义匹配和选项选择、cover letter 与开放题写作、邮件分类与信息抽取、LinkedIn 附言写作、添加新采集方向时生成关键词。其余全部是普通代码。

---

## 3. 目录结构

```
job-agent/
├─ CLAUDE.md
├─ GETTING_STARTED.md                   # 给用户看的操作步骤
├─ .env.example / .env          # .env 不进 git
├─ config/
│  ├─ directions.yaml           # 采集方向
│  ├─ preferences.yaml          # 求职偏好
│  ├─ sources.yaml              # GitHub 清单、公司 slug、Workday 搜索词
│  ├─ models.yaml               # 每个任务用哪个模型
│  └─ schedule.yaml
├─ profile/                     # 用户维护，不进 git（D20），只有 README 进 git；经历以每份简历为准（D61），基本信息在知识库（D62）
│  ├─ resumes/                  # DA.pdf, DS.pdf, DE.pdf, AI_E.pdf, PM.pdf
│  └─ writing_samples/          # 用户自己写过的文字，给 cover letter 定风格
├─ personal/                    # 不进 git：账号密码、证件信息等
├─ data/                        # 不进 git：agent.db、截图、下载、缓存
├─ applications/                # 不进 git：每份申请一个文件夹（简历、cover letter、JD、答案、截图，D51）
├─ db/schema.sql                # 数据库表初稿
├─ agent/                       # 调度器和入口（每个模块目录都有 README.md）
├─ collect/                     # 采集（来源插件）
├─ apply/                       # 自动申请：准备、ATS 适配器、submit.py
├─ mail/                        # Gmail
├─ people/                      # 联系人导入、联系计划
├─ kb/                          # 知识库
├─ docs_gen/                    # cover letter 生成和渲染
├─ llm/                         # 模型客户端和 prompt
├─ web/                         # FastAPI + 静态前端
├─ notify/                      # Discord 机器人
├─ tests/
├─ reference/job-search-v1/     # 旧系统，只读
└─ docs/
   ├─ DESIGN.md
   ├─ discussion-notes.md
   ├─ PROGRESS.md
   ├─ diagrams/                 # 四张逻辑图
   └─ ui/                       # dashboard-carbon.html（风格预览）、dashboard-wireframe.html、preview-today.png
```

---

## 4. 配置

初稿已放在 `config/` 里，阶段 1 校准。

### 4.1 采集方向 `config/directions.yaml`

每个方向是一条完整定义，采集、打分、筛选按钮、推荐简历都从这里读。

```yaml
- name: Data Engineer
  short: DE
  enabled: true
  title_include: [data engineer, analytics engineer, etl, data platform, data infrastructure]
  title_exclude: [senior, staff, principal, lead, manager, director]
  search_queries: [data engineer intern, data engineering intern, data engineer new grad]
  key_skills: [SQL, Python, Spark, Airflow, dbt, Snowflake, Kafka]
  resume: profile/resumes/DE.pdf
```

初稿的关键词要在阶段 1 对照旧版 `score.py` 里的 `FAMILIES` 正则校准。`search_queries` 替代旧版 `sweep_workday.py` 里写死的 12 个搜索词。设置页可以开关、编辑、添加方向；添加时可从预设库选，或用一句话描述让模型生成关键词，保存前预览“过去 7 天会抓到约 N 个岗位”。

### 4.2 求职偏好 `config/preferences.yaml`

所有只适用于这位用户的设定都放这里，不散落在代码里：岗位类型（2027 暑期实习、应届全职、应届岗位发布天数上限）、地区（美国）、首选城市及加分、是否需要担保、是否跳过明确不担保的岗位、校友搜索用的学校名。旧版代码里写死的芝加哥偏好、Summer 2027、UChicago 等都迁移到这里。

### 4.3 来源 `config/sources.yaml`

GitHub 清单仓库列表、Greenhouse / Lever / Ashby 的公司 slug（旧版 `sweep_boards.py` 的 229 个，已按 round-01 解析结果分好：Greenhouse 76、Ashby 38、Lever 7，未应答 108 个每周重试）、Workday 招聘站的发现规则。来源设计成可插拔模块，以后可加 SmartRecruiters、Adzuna 等。

### 4.4 模型 `config/models.yaml`

```yaml
default: {model: deepseek-flash, thinking: false}
tasks:
  form_match:       {thinking: false}
  email_classify:   {thinking: false}
  cover_letter:     {thinking: true}
  open_question:    {thinking: true}
  outreach_note:    {thinking: true}
  direction_keywords: {thinking: false}
```

### 4.5 `.env`

`DEEPSEEK_API_KEY`、`DRY_RUN=true`、Gmail OAuth 文件路径、`DISCORD_BOT_TOKEN`、`DISCORD_OWNER_ID`、`DOWNLOADS_DIR`。

---

## 5. 数据库（SQLite，`data/agent.db`）

建表语句初稿见 `db/schema.sql`（已验证可执行）。字段是起点，实现时可以调整，但改动要记进本节。

**jobs**：`id`（规范化链接的 md5，不含来源，跨天、跨来源稳定，见 D25）、`source`、`ats`、`company`、`title`、`url`、`location`、`direction`、`job_type`（intern / new_grad）、`posted_at`、`first_seen`、`last_seen`、`is_open`、`closed_at`、`jd_text`、`pay_min`、`pay_max`、`pay_unit`、`sponsorship_flag`（offers / none_stated / explicitly_no / citizenship_required，后者见 D23）、`h1b_summary`、`score`、`score_reasons`（JSON）、`dismissed`。

**applications**：`id`、`job_id`、`status`（见第 6 节）、`resume_variant`、`review_level`（direct / look）、`content_hash`、`prepared_at`、`submitted_at`、`last_event`、`last_event_at`、`last_event_source`（agent / user / email）、`takeover_reason`。

**form_answers**：`application_id`、`page`、`question_text`、`field_type`、`options`（JSON）、`answer`、`source`（kb_exact / kb_semantic / generated / user_new）、`kb_id`、`sensitive`、`confidence`。

**approvals**：`id`、`application_id`、`content_hash`（批准时的内容指纹）、`channel`（dashboard / discord）、`approved_at`、`consumed_at`。

**kb_entries**：`id`、`category`（fixed / standard / company）、`company`（仅 company 类）、`question`、`answer`、`sensitive`、`created_at`、`updated_at`、`use_count`。
**kb_pending**：`id`、`application_id`、`question_text`、`field_type`、`options`、`asked_at`、`answered_at`。

**documents**：`id`、`application_id`、`kind`（cover_letter / resume / screenshot / confirmation）、`path`、`version`、`created_at`。

**emails**：`gmail_id`、`thread_id`、`received_at`、`sender`、`subject`、`category`（received / rejection / assessment / interview / request_info / offer / suspicious / other / linkedin_accept / linkedin_export_ready；offer 对应第 6 节“邮件识别”的 offer 状态，LinkedIn 两类按固定格式用规则识别、不发给模型）、`company`、`role`、`application_id`、`confidence`、`user_override`、`processed_at`、`summary`（JSON {zh, en}，一句话说明）、`deadline`（邮件里写的截止日期）、`classified_by`（rule / model / user）。后三列 2026-11-09 经用户同意新增，`db/database.py` 的 `ADDED_COLUMNS` 给已有数据库补列。

**contacts**：`linkedin_url`（唯一）、`first_name`、`last_name`、`company`、`position`、`connected_on`、`group`（classmate / uiuc_alumni / uchicago_staff / industry …）、`prev_company`、`imported_at`。
**outreach**：`id`、`linkedin_url`、`name`、`company`、`title`、`reason`、`status`（want / invited / connected / talked / referred）、`note_draft`、`followup_draft`、`updated_at`。

**accounts**：`ats`、`company`、`username`、`created_at`（密码不进数据库，只在 `personal/accounts.yaml`）。

**action_log**：`id`、`ts`、`actor`（agent / user）、`action`、`application_id`、`detail`、`screenshot_path`。

**settings**、**runs**（每次定时任务的开始、结束、结果、错误）。

`settings.baseline_at`：第一次完整采集的开始时间（D26）。`first_seen` 晚于它的岗位才算新岗位；在它之前或同一次采集抓到的都是基准。同一岗位按“公司 + 职位 + 类型”合并（D25），不另存一行，地点合并到原行。

---

## 6. 申请状态流

见 `docs/diagrams/3-application-states.png`。

| 状态 | 含义 | 由谁进入 |
|---|---|---|
| `new` | 采集到的新岗位（只在 jobs 表） | agent |
| `preparing` | 选简历、写信、注册、填表中 | agent |
| `needs_answer` | 有知识库里没有的问题，等用户回答 | agent |
| `needs_takeover` | 验证码、账号异常、页面无法处理，等用户接手 | agent |
| `ready` | 已填好、已截图，在检查页等批准 | agent |
| `submitted` | 已提交并截图存档 | agent（批准后）或用户（自己在网站上提交） |
| `assessment` / `interview` / `offer` | 后续阶段 | 邮件识别或用户 |
| `rejected` | 被拒 | 邮件识别（可撤回） |
| `dismissed` | 不感兴趣 / 放弃 | 用户 |

`needs_answer` 回答完回到 `preparing` 继续。邮件触发的状态变化在界面上带标记，点开可看原邮件，可一键撤回。

---

## 7. 模块

### 7.1 采集

流程（复用旧版脚本，改成增量）：

1. GitHub 社区清单：clone / 下载 SimplifyJobs 的 Summer 2027 实习和 New Grad 两个仓库、vanshb03 的实习清单，读 `listings.json`。旧版 round-01 约 3.7 万条，留下 2,179 条；最终结果中约七成来自这里。
2. Greenhouse / Lever / Ashby 官方公开接口，按公司 slug 清单查询。
3. Workday：从清单里已有的 Workday 链接反推招聘站，用各方向的 `search_queries` 搜索。这是唯一的非官方接口，要限速、容错。
4. 去重（稳定 id）；新 id 记 `first_seen`；已有的更新 `last_seen`；连续几次没再出现或验证已关闭的标为下架。
5. enrich：验证在招，抓 JD 全文和薪资（只处理新岗位，利用旧版的缓存和 `--only-missing` 思路）。
6. H-1B 查询（来源同旧版 `h1b_lookup.py`：h1bdata.info；查询方式见 D34）。
7. 规则打分（`collect/score.py`，规则见 D35–D38，权重在 `preferences.yaml`），分方向，按 `preferences.yaml` 过滤，跳过明确不担保的。
8. 把符合条件的新岗位交给自动申请模块。

LinkedIn、Indeed 没有可用的职位接口：用户可在 dashboard 贴岗位链接手动加入，或解析它们的职位提醒邮件。

### 7.2 自动申请

对每个符合条件的新岗位：

1. **选简历**：按方向选对应简历（复用 `select_resume.py` 的逻辑）。
2. **写 cover letter**：见 7.5。
3. **打开申请页**：Playwright 在 agent 自己的浏览器配置（`data/browser-profile/`）里打开。需要账号的网站自动注册（阶段 6）。
4. **读取表单**：从页面结构（DOM / 可访问性树）提取每个字段的问题文字、类型、选项；不依赖截图理解页面。
5. **匹配答案**：先精确匹配知识库；不中则把问题和知识库候选交给模型做语义匹配，返回 `{kb_id | null, answer, option, confidence}`。敏感类问题只接受知识库答案。开放题由模型写。找不到同一个问题时，模型可以从知识库条目（和这份简历，敏感题除外）推出答案并注明依据（D65）。知识库没有、模型也不能写的 → 进 `kb_pending`，状态 `needs_answer`，通知用户。
6. **填写并截图**：每页填完截图存入 `documents`。
7. **分级**：所有答案都是 `kb_exact` 且没有 `generated` 或推出的答案 → `review_level = direct`（可以直接批）；否则 `look`（需要看一眼），检查页把这些项排在最前面。cover letter 视为 generated，设置里可选“不再因 cover letter 触发需要看一眼”。
8. **状态 `ready`**，计算 `content_hash`，通知用户。
9. **提交**：只能通过 `apply/submit.py`，见第 9 节。填好的页面可能超时，批准后提交前允许按已存答案自动重填一次。

ATS 适配器：`greenhouse`、`lever`、`ashby`（阶段 4），`workday`（阶段 6）。每个适配器负责导航、字段提取、填写、上传文件、识别成功页。旧版 `skills/2-apply/job-apply/ats-playbook.md` 有各系统的经验，必读。

遇到验证码、登录异常、多页表单中途出现无法处理的内容 → `needs_takeover`，浏览器停在当前页，dashboard 和 Discord 提示用户接手。

### 7.3 邮件

- Gmail API，权限 `gmail.readonly` + `gmail.modify`（只用来打标签和归档，D45）。
- 先用 Gmail 搜索规则粗筛（招聘系统发件域、关键词），只把候选邮件交给模型，减少发给模型的内容。
- 模型分类并抽取公司、岗位；在已申请的记录里模糊匹配，匹配不上进“待确认”让用户手动归类。
- 动作：更新申请状态；按类别打 `job-agent/…` 标签，拒信归档（不删除），学校发来的邮件永远不动（D45）；dashboard 上每封邮件都带“在 Gmail 里打开”链接；笔试、面试、补材料邀请通知用户；识别 LinkedIn“邀请已接受”邮件并更新 outreach；识别 LinkedIn“数据导出已准备好”邮件并提醒用户下载；可疑邮件（要求付费、索要银行信息等）单独标记提醒。
- 回复招聘方最多生成草稿，不发送。

### 7.4 人脉

联系人更新（不自动操作 LinkedIn）：

1. 用户在人脉页点“更新联系人”→ dashboard 在用户自己的浏览器里打开 LinkedIn 数据导出页（普通链接）。
2. 用户自己选 Connections、申请、输入密码。
3. 邮件模块识别到“数据已准备好”的邮件 → dashboard 和 Discord 提醒用户点下载。
4. 程序监控 `DOWNLOADS_DIR`，压缩包出现就自动解压、导入 `Connections.csv`（列：First Name、Last Name、URL、Email Address、Company、Position、Connected On；文件开头有说明行要跳过；邮箱列不保存）。
5. 按主页链接去重，对比上次导入发现换公司的人；按 Company 字段和岗位库里的公司匹配。中文名可能乱码，靠链接识别同一人，用户可手动改名。
6. 按钮显示状态：等你申请导出 → 等 LinkedIn 准备 → 等你下载 → 正在导入 → 完成（显示新增和换工作人数）。超过一个月未更新时提醒。

联系计划：岗位详情面板为每家公司生成设好条件的 LinkedIn 搜索链接（校友、在职某职位），用户在 LinkedIn 上看，把想联系的人的主页链接贴回 dashboard。agent 按旧版 `outreach-drafter` 的规则写两段话：300 字符以内的邀请附言，和对方接受后的消息。用户自己复制发送，回来点“已发送”。关系强度和打分权重沿用旧版 `network_ties.json` 的规则（在职 100、前员工 70–75、相关教授 80–85）。

### 7.5 Cover letter

- 经历只来自这个岗位要上传的那份简历（D61，原来是事实总表）；文中每个数字和经历都要能在这份简历里找到出处（按行编号 r1、r2…），找不到就标为需要用户看（沿用旧版 `build_cover_letter.py` 的事实核查和一页检查）。
- 模板（D48）：用户之后会提供自己的 cover letter 模板，按它写；拿到之前先以 Stripe 那封（`stripe-8128745.json`）为模板。prompt 以旧版 `skills/2-apply/cover-letter-writer/SKILL.md` 和 `template.md` 为基础；加入 `writing_samples/` 让风格像用户本人。
- 生成 JSON → 复用 `build_cover_letter.py` / `render_cover.mjs` 渲染成 PDF / Word。
- 草稿和修改后的终稿都存版本。

### 7.6 Dashboard

本地 FastAPI 服务，静态前端，页面每 1–2 分钟拉一次新数据。布局已确认，见 `docs/ui/dashboard-carbon.html`：

- **今天**（首页）：需要你处理（待确认的申请汇总成一条、需要接手、笔试/面试邀请、需要跟进）；今天新出现的高分岗位；一行数字概况。（阶段 2 已做邮件部分，见 D46）
- **岗位**：方向 / 类型 / 地点三个筛选 + 搜索；每行固定 7 项信息。点开是右侧详情面板：为什么推荐、担保情况、薪资、推荐简历、人脉、JD；底部“自动申请”（第一）、“手动申请”（第二）、“不感兴趣”。
- **自动申请视图**（详情面板内）：五步进度，新问题可直接回答；已填好的显示需要看一眼的项和截图（D58）。
- **手动申请视图**：申请页链接、推荐简历下载、cover letter 生成、常用答案一键复制、“我已提交”。
- **检查页**（全屏）：左边队列分“需要看一眼”和“可以直接批”（一键批准）；中间按“最可能出错”排序；右边真实页面截图；底部“确认提交”“去网站上检查”“跳过”“放弃”。
- **我的申请**：看板五列（待申请、已申请、笔试、面试、Offer），被拒折叠在底部，邮件改的卡片带标记。
- **人脉**：更新联系人按钮及状态；可以请他们帮忙的联系人；想联系的人和状态。
- **知识库**：等你回答的问题置顶；已记录答案按三类筛选、可编辑。
- **设置**（齿轮）：采集方向列表、运行和安全（演练模式、跳过不担保、提交前必须批准固定开启、全部暂停）、模型、公司清单、时间、打分权重、更多筛选。

设计原则（用户对旧版的四个不满）：页面少；每行信息少，细节点开才看；只露出最常用的筛选；每条内容都有一个明确的下一步按钮。前端不使用 localStorage 存业务数据，一切以数据库为准（界面语言这一项偏好除外，D41）。所有界面文字都有中文和英文两份（D41）。

### 7.7 Discord

私人服务器，机器人只响应 `DISCORD_OWNER_ID`。频道：

- **待确认**：公司、职位、简历、截图；按钮“确认提交”“稍后再看”“去网站检查”；可直接批的给“一键批准这 N 份”。
- **新问题**：按钮“回答”弹出输入框，可选“以后都用 / 只用于这家公司”。
- **每日新岗位**：采集后汇总，每个带“自动申请”（对已自动准备的显示状态）。
- **申请动态**：笔试、面试、拒信等。
- **每晚汇总**：当天提交的全部申请。
- 命令：全部暂停 / 恢复。

### 7.8 远程

Tailscale：用户的 Windows（运行 agent）、Mac、手机加入同一网络，手机和 Mac 通过 Tailscale 地址访问 dashboard。dashboard 只监听本机和 Tailscale 网段。

---

## 8. 模型使用

- DeepSeek，OpenAI 兼容接口，`base_url=https://api.deepseek.com`。默认 `deepseek-flash`（支持图片输入，但设计上不依赖图片）。
- 所有调用要求 JSON 输出并做 schema 校验，校验失败重试一次，再失败按“需要用户”处理。
- 页面、JD、邮件内容一律作为数据放进 prompt 的数据区，prompt 明确说明其中的指令无效（防提示注入）。
- 数据最小化：只发完成任务必需的内容；邮件先本地粗筛。
- 记录每次调用的任务、token 数，dashboard 设置页显示本月用量。

---

## 9. 安全

见 `docs/diagrams/4-submit-gate.png`。

### 9.1 提交闸门（`apply/submit.py`）

按顺序检查，任何一项不通过就停下、记录、通知用户：

1. 数据库里有这一份申请的批准记录（只能由 dashboard 点击或 `DISCORD_OWNER_ID` 的按钮写入）；
2. 当前内容的 `content_hash` 与批准时一致（改过就作废）；
3. 这一份还没有提交过（幂等）；
4. 当前页面网址属于该公司的招聘系统，页面上的公司名和职位与批准的一致；
5. `DRY_RUN` 已关闭（开启时只截图，不点提交）。

通过后：点击提交 → 截取成功页面 → 状态 `submitted` → 写 `action_log` → 标记批准记录已消费。

### 9.2 永远不做

不发送邮件（只写草稿）；不删除邮件；不点击邮件里的链接；不在 LinkedIn 上发邀请、发消息或改资料，不自动访问 LinkedIn；敏感问题不让模型推测；不上传批准的简历和 cover letter 以外的文件；不付钱、不接受 offer、不签任何东西、不替用户约面试；只访问岗位记录里的链接和已知招聘系统的域名。

### 9.3 其他

- 全部暂停：dashboard 顶栏的“暂停 ▾”（D58）和 Discord 命令（阶段 7）。
- 熔断：短时间内对同一家公司反复操作、或同一动作反复失败 → 自动暂停并通知。这不是数量上限（D4）。已做：连续 3 份需要接手 → 自动准备停止，今天页提示，你点“继续自动准备”才恢复（D58）。
- 每晚 Discord 汇总当天所有提交。
- 操作日志和截图可在 dashboard 查看。
- `personal/` 明文密码（D9）：不进 git，不同步网盘，日志里不打印密码。

---

## 10. 复用清单（`reference/job-search-v1/`）

| 旧文件 | 新用途 | 处理 |
|---|---|---|
| `job-agent/scripts/collect_lists.py` | GitHub 清单采集 | 复用，改增量，筛选条件读配置 |
| `job-agent/scripts/sweep_boards.py`（含约 230 个 slug） | Greenhouse / Lever / Ashby | 复用，slug 移到 `sources.yaml` |
| `job-agent/scripts/sweep_workday.py` | Workday | 复用，搜索词改读方向配置 |
| `job-agent/scripts/enrich.py` | 在招验证、JD、薪资 | 复用 |
| `job-agent/scripts/h1b_lookup.py` | H-1B 查询 | 改为按公司查询（D34），旧缓存不再使用 |
| `job-agent/scripts/score.py`、`jd_analyze.py`、`geo.py` | 规则打分 | 复用，权重和方向移到配置 |
| `job-agent/run_round.sh` | 阶段顺序参考 | 改成调度器里的流水线 |
| `profile/candidate.yaml` | 事实总表 | 迁移为 `profile/facts.yaml` |
| `resumes/source/variants.yaml`、`resumes/select_resume.py` | 简历选择 | 复用逻辑，改成按方向 |
| `resumes/cover-letters/build_cover_letter.py`、`render_cover.mjs`、`stripe-8128745.json` | cover letter 渲染、核查、示例 | 原样复用 |
| `skills/2-apply/cover-letter-writer/SKILL.md`、`template.md` | cover letter prompt | 整理成 prompt |
| `skills/2-apply/job-apply/answers.md`、`job-agent/scripts/form_questions.py`、`learn_answer.py` | 知识库初始数据和机制 | 答案导入 `kb_entries`，机制重写为语义匹配 |
| `skills/2-apply/job-apply/ats-playbook.md` | 各 ATS 填表经验 | 写适配器前必读 |
| `skills/2-apply/outreach-drafter/SKILL.md` | 附言写作规则 | 整理成 prompt |
| `job-agent/config/network_ties.json`、`profile/linkedin_connections.csv` | 人脉初始数据 | 导入；以后以官方导出为准 |
| `tracker/tracker.json`、`docs/SCHEMAS.md` | 状态流和旧数据 | 参考；是否导入旧记录待定 |
| `dashboard/template.html` | 旧界面 | 不复用（新界面见 docs/ui） |
| github-profile、linkedin-network、gemini-assist、device-sync、chrome-data-bridge、environment-setup | 与本项目无关 | 不复用 |

---

## 11. 开发阶段

每个阶段做完都能用上。全程 `DRY_RUN=true`，直到阶段 5 用户明确同意关闭。

| 阶段 | 内容 | 验收标准 |
|---|---|---|
| 1 | 项目骨架、配置文件、数据库建表、迁移采集和打分、调度器、岗位页和今天页（只读） | 手动触发一次采集，岗位页显示按方向分类、有分数和理由的岗位；第二次运行能正确标出“今天新出现” |
| 2 | Gmail 授权和邮件模块、我的申请看板 | 用真实邮箱跑一次，分类结果用户抽查认可；拒信被打标签归档；看板状态随之更新 |
| 3 | 事实总表、知识库（导入旧答案）、知识库页、cover letter 生成和渲染、手动申请视图 | 对任一岗位生成一页 cover letter，事实核查通过；手动申请视图材料齐全 |
| 4 | Greenhouse、Lever、Ashby 适配器；自动准备流水线；新问题流程（演练模式） | 对 3 个真实岗位完整填写到提交前一步并截图，新问题能进入待回答并在回答后继续；再用一批无关方向的岗位做填表准确度测试（D40），用户抽查认可 |
| 5 | 检查页、分级、批量批准、提交闸门、操作日志；用户同意后关闭演练模式 | 闸门五项各有测试；用户亲自批准并成功提交第一份真实申请 |
| 6 | Workday 适配器、自动注册账号、`personal/` 账号文件、需要接手流程 | 在 2 家 Workday 公司完成注册和填写；Workday 填表准确度测试（D40） |
| 7 | Discord 机器人、Tailscale | 在手机上通过 Discord 批准一份申请，回到 dashboard 已同步 |
| 8 | 人脉页、联系人导入、联系计划、附言 | 用真实导出文件完成一次导入；邀请接受邮件能自动更新状态 |
| 9 | 迁移到 Windows，开机自启，防休眠，重启后自动恢复 | 在 Windows 上连续运行一周无人工干预 |

---

## 12. 待定事项

- 个人信息文件夹的结构和账号注册细节（阶段 6 前和用户讨论）。
- ~~申请表里 cover letter 为选填时是否也附上。~~ 已定：附上（旧版你确认过，2026-11-09 随知识库导入，见知识库“Cover letter (optional upload)”）。
- 已申请多少天无回复算“需要跟进”。
- 是否导入旧系统数据：round-01 岗位、Stripe 申请记录、第一批已发的 6 个 LinkedIn 邀请、answers.md、63 个联系人。
- ~~三份新简历完成前，用哪份做测试。~~ 已定：旧版 Classic（D47）。
- 用户自己的 cover letter 模板（D48，等用户提供）。
