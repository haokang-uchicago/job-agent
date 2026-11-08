# collect/ — 岗位采集，来源可插拔

所属阶段：1。详细设计见 docs/DESIGN.md。

## 职责

- `sources/github_lists.py`、`sources/boards.py`（greenhouse / lever / ashby）、`sources/workday.py`：都输出统一的 job dict。
- `pipeline.py`：抓取 → 去重（稳定 id）→ 写 first_seen / last_seen → enrich（只处理新岗位）→ H-1B → 打分归类 → 按 preferences 过滤 → 返回今天的新岗位。
- 所有筛选条件读 `config/directions.yaml`、`config/preferences.yaml`、`config/sources.yaml`。
- Workday 是非官方接口：限速、超时、失败不影响其他来源。

## 可复用的旧代码（reference/job-search-v1/）

collect_lists.py, sweep_boards.py, sweep_workday.py, enrich.py, h1b_lookup.py + data/h1b_employers.json, score.py, jd_analyze.py, geo.py
