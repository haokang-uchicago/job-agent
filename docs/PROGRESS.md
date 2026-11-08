# 开发进度

| 阶段 | 状态 | 完成日期 | 备注 |
|---|---|---|---|
| 1 项目骨架、采集、岗位页 | 进行中 | | 第①②③④步完成（2026-11-08） |
| 2 Gmail、我的申请 | 未开始 | | |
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
| ⑤ 补全信息（enrich、H-1B） | 未开始 | |
| ⑥ 打分和归类 | 未开始 | |
| ⑦ 调度器 | 未开始 | |
| ⑧ 网页（先给用户看） | 未开始 | |
| ⑨ 验收 | 未开始 | |

## 常用命令

```
uv sync                                 # 安装依赖
uv run pytest                           # 运行测试
uv run python -m agent check-config     # 检查配置
uv run python -m agent init-db          # 建库（可重复运行）
uv run python -m agent collect          # 手动跑一次完整采集（含 Workday，约 1.5 小时）
uv run python -m agent collect --sources lists,boards   # 只跑清单和公司官网（约半分钟）
```
