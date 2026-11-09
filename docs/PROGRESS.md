# 开发进度

| 阶段 | 状态 | 完成日期 | 备注 |
|---|---|---|---|
| 1 项目骨架、采集、岗位页 | 完成 | 2026-11-08 | 九个小步骤见下表 |
| 2 Gmail、我的申请 | 进行中 | | 开始前先加了界面中英文切换（D41，2026-11-08） |
| 3 资料库、知识库、cover letter | 未开始 | | |
| 4 Greenhouse / Lever / Ashby 自动准备（演练） | 未开始 | | |
| 5 检查页、批准、提交闸门 | 未开始 | | |
| 6 Workday、自动注册 | 未开始 | | |
| 7 Discord、Tailscale | 未开始 | | |
| 8 人脉 | 未开始 | | |
| 9 迁移到 Windows | 未开始 | | |

## 阶段 1 小步骤

| 步骤 | 状态 | 说明 |
|---|---|---|
| ① 骨架 | 完成 | uv 环境（`pyproject.toml`）、`agent/config.py` 校验五个配置文件、`agent/env.py`（DRY_RUN 只有明确写 false 才关闭）、`db/database.py` 建库；`uv run python -m agent check-config` / `init-db`；35 个测试通过 |
| ② GitHub 清单采集 | 完成 | `collect/sources/github_lists.py`：HTTPS 下载 listings.json（不再需要 git clone）；vanshb03 短链接解析成真实地址并缓存；`collect/urls.py` 规范化链接算 id（D25）；`collect/filters.py` 按方向归类和硬排除；`collect/store.py` 写 jobs 表。首次真实运行：1,199 个岗位（DA 411、AI E 246、DS 237、PM 201、DE 104；实习 750、全职 449），第二次运行新增 0。配置校准：资深规则不再误伤 Product Manager / Leadership Program，方向词条改为从词首匹配（"data scien" 能匹配 "Data Scientist"），修了标注类规则，新增 `field_regex`（非目标领域）。88 个测试通过 |
| ③ 公司官网 + Workday | 完成 | `collect/sources/boards.py`（Greenhouse / Lever / Ashby 官方接口，按 `sources.yaml` 公司清单；未应答的每周重试一次）、`collect/sources/workday.py`（从清单链接反推招聘站，用各方向搜索词搜索，限速 D29）；职位名判断实习/应届的关键词在 `preferences.yaml`；公司名沿用清单里的写法；职位名里的非美国地点也会排除。真实运行（2026-11-08）：公司官网 126 家应答、留下 62 个；Workday 589 个站、8,166 次请求、留下 937 个；合并后共 1,839 个岗位（Workday 新增 617）。整轮约 85 分钟。每周重试找到 6 家，已移入对应系统。118 个测试通过 |
| ④ 增量和下架 | 完成 | `collect/store.py`：同一链接更新；同公司、同职位名、同类型的不同链接合并成一行，地点合并（D25）；连续 3 次完整采集都没出现就下架，再出现就重新上架（D31，`sources.yaml` 的 `close_after_missed_runs`）；只有三个来源都跑完、清单都下载成功才算完整采集；第一次完整采集是基准，之后按首次出现日期算“今天新出现”（D26）；每次采集写入 `runs` 表。基准运行（2026-11-08，83 分钟）：1,808 个岗位合并成 1,603 行（合并 205 条），新增 0、下架 0。核对时补全了海外地名（欧洲小国、Czechia、几十个城市、SGP- 这类国家代码前缀），并规定地点带美国州缩写（如 Dublin, OH）时算美国；库里因此有 36 行海外岗位不会再被采集，3 次完整采集后自动下架。135 个测试通过 |
| ⑤ 补全信息（enrich、H-1B） | 完成 | `collect/enrich.py`：用各招聘系统的公开接口（其他网站直接打开页面）确认是否还在招、抓 JD 全文和薪资，从 JD 里识别担保说法（只招公民/需要安全许可、明确不担保、提供担保，证据最强的为准，D33）；每个岗位只查一次，验证已下架又出现在清单里的会再查（D32）。`collect/h1b.py`：按公司查 h1bdata.info（美国劳工部 H-1B 申请数据），每家每年一次请求，本地按职位归类（D34）。已接进每天的采集流程，也可以用 `enrich` 命令单独跑。首次运行（2026-11-08）：1,603 个岗位约 4 分钟，确认在招 1,111、下架 8、页面需要 JavaScript 无法判断 472（JD 文字仍然拿到大部分）、被网站拒绝 9（每天重试）；有薪资 612 个；担保说法：明确不担保 287、只招公民/需安全许可 72、提供担保 11。H-1B：719 家公司里 504 家近两年担保过，397 家担保过类似岗位，1,605 个在招岗位中约 1,230 个来自担保过的公司。核对时修了薪资单位、ITAR 误匹配“military”等规则。188 个测试通过 |
| ⑥ 打分和归类 | 完成 | `collect/score.py`：每次采集后给所有在招岗位打 0–100 分并写理由（好的、要注意的、匹配到的技能、是否不自动准备）。六项加权：匹配度、担保、人脉（阶段 8 前不计）、地点、薪资、新鲜度，权重和地点分在 `preferences.yaml`（D35–D36）；只招 MBA/本科不特殊处理（D37）；每次都用当前配置重新套用标题和地点规则（D38）。归类校准：AI E 排除产品经理/分析师/设计师/策略/运营类标题（“AI Agent Product Manager” 归 PM），PM 去掉会误收 “Associate Product Designer/Engineer” 的词条，DA 新增 `title_core`（标题没有数据类词的扣 10 分），排除 PCB 和 Vice President。真实数据（2026-11-08）：1,556 个打分（AI E 260、DA 710、DS 234、PM 241、DE 111），70 分以上 279 个，145 个留在列表但不自动准备（只招公民或全职写明不担保），49 个按新规则隐藏（主要是之前留下的海外岗位）。新增 `score` 命令。226 个测试通过 |
| ⑦ 调度器 | 完成 | `agent/scheduler.py`（APScheduler 3，程序内定时）：按 `schedule.yaml` 的时间和时区每天 07:00 跑采集（含 enrich、H-1B、打分）；设置里暂停时跳过并记录；同一任务不会同时跑两份；任务出错只记日志，不影响程序继续运行；启动时补跑错过的任务，上次没跑完的记为中断（D39）。日志写到 `data/logs/agent.log`。新增 `run` 命令。邮件（阶段 2）和每晚汇总（阶段 7）到时再加。实测：设定一分钟后的任务准时触发。234 个测试通过 |
| ⑧ 网页（先给用户看） | 完成 | `web/app.py`（FastAPI 只读接口）+ `web/static/`（原生 HTML/CSS/JS，样式取自已确认的原型，深浅色都支持，每 2 分钟刷新）。“今天”页：需要你处理（阶段 4 前为空）、今天新出现的岗位（基准之后首次出现，前 5 个）、四个数字；“岗位”页：方向/类型/地点筛选 + 搜索，按分数排序，新岗位同分排前；详情面板：为什么推荐、需要注意、担保、薪资、推荐简历、JD、打开岗位页。和原型的差别（只有两页、显示演练模式、地点没有加州、多了“需要注意”、底部只有打开岗位页）已给用户看过并确认（2026-11-08）。`run` 同时启动调度器和网页；`web` 只开网页。246 个测试通过 |
| ⑨ 验收 | 完成 | 基准之后又跑了一次完整采集（2026-11-08 17:22–18:48，86 分钟，演练模式）：清单、公司官网、Workday 全部跑完（Workday 588 个站中 581 个应答），合并后 1,792 个岗位，新增 18、下架 0；补全检查 34 个，其中 9 个页面每次都打不开（多数被公司官网拒绝访问，每次采集重试，仍留在列表里）。打分 1,574 个（DA 800、AI E 303、DS 279、PM 278、DE 132），70 分以上 283 个，全部有方向、分数和理由。网页核对：“岗位已更新”时间正确，“今天”页显示 28 个今天新出现的岗位（下午的清单采集 10 个 + 这次 18 个），岗位页和详情面板正常。符合阶段 1 验收标准。246 个测试通过 |

## 阶段 2 小步骤

| 步骤 | 状态 | 说明 |
|---|---|---|
| ① 模型客户端 | 完成 | `llm/client.py`：只收发文字、JSON 输出加 schema 校验、失败重试一次、DATA 区防提示注入、每次调用记 `llm_usage`；不带任何工具调用。用户已建 `.env` 填好 DeepSeek key，Google Cloud 项目 `job-agent` 已开 Gmail API、建桌面客户端（Testing 状态，D44），授权文件在 `personal/gmail_credentials.json`。实测一次真实调用正常。255 个测试通过 |
| ② Gmail 授权和读取 | 完成 | `mail/gmail.py`（只读 + 改标签两种权限，回调用 127.0.0.1）、`mail/fetch.py`（搜索粗筛、从首次授权开始增量读取、正文转纯文字限 4000 字）；新命令 `gmail-auth`、`mail-preview`。2026-11-08 23:15 授权成功，从此刻开始读邮件。最近 30 天粗筛出 16 封，排除 Canvas 课程通知后 10 封（5 封 LinkedIn 邀请接受，其余是学院邮件列表等），没有误收大量无关邮件。264 个测试通过 |
| ③ 邮件分类 | 完成 | `mail/classify.py` + `llm/prompts/email_classify.md`：LinkedIn 两类用规则，其余用模型（不开思考），返回类别、公司、岗位、截止日期、置信度和中英文说明；新增 offer 类别（对应申请状态 offer）。24 封编造样本（覆盖全部 10 类，含诈骗和夹带指令的邮件）：类别 24/24，公司名第一次错 1 个（只写在发件人名里），改提示词后 0 错，24 封约 30 秒。真实最近 30 天 10 封只分类不改动：5 封 LinkedIn 邀请接受、5 封学院/推广邮件归“其他”，全部正确。新命令 `mail-eval`、`mail-preview --classify`。270 个测试通过 |
| ④ 对号入座和动作 | 完成 | 用户决定 Gmail 完全不动（D45）：不打标签、不归档，只在 dashboard 更新并给“在 Gmail 里打开”链接；授权改为只读，CLAUDE.md 硬性规则 4 同步修改。经用户同意给 `emails` 表加 summary、deadline、classified_by 三列（改前备份了数据库）。`mail/match.py`、`mail/actions.py`、`mail/check.py`：确认邮件建“已申请”记录（D42），拒信/笔试/面试/offer 更新状态（只往前走），对不上的进待确认，所有改动写 `action_log`。写测试时发现同公司第二个岗位的确认邮件会挂到第一条申请上，已修。新命令 `mail-check`；真实运行一次正常（授权后还没有新的求职邮件）。297 个测试通过 |
| ⑤ 定时（09:00、15:00） | 未开始 | |
| ⑥ “我的申请”看板、待确认、“我已申请”（先给用户看） | 未开始 | |
| ⑦ 验收（含 30 天试分类，D43） | 未开始 | |

## 常用命令

```
uv sync                                 # 安装依赖
uv run pytest                           # 运行测试
uv run python -m agent check-config     # 检查配置
uv run python -m agent init-db          # 建库（可重复运行）
uv run python -m agent collect          # 手动跑一次完整采集（含 Workday，约 1.5 小时）
uv run python -m agent collect --sources lists,boards   # 只跑清单和公司官网（约半分钟）
uv run python -m agent enrich          # 只补全还没检查过的岗位 + H-1B
uv run python -m agent score           # 用当前配置给所有在招岗位重新打分
uv run python -m agent run             # 一直运行：按时间表自动跑任务 + 网页 http://127.0.0.1:8000（Ctrl+C 停止）
uv run python -m agent web             # 只开网页，不跑定时任务
uv run python -m agent gmail-auth      # 连接 Gmail（只读 + 改标签）；7 天过期后重跑（D44）
uv run python -m agent mail-preview --days 30 [--classify]   # 列出（并分类）候选邮件，不改任何东西
uv run python -m agent mail-eval       # 用编造的样本邮件测分类准确率（真实调用模型）
uv run python -m agent mail-check      # 立刻检查一次新邮件并更新申请（Gmail 只读）
```
