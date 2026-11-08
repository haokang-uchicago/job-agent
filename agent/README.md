# agent/ — 调度器和程序入口

所属阶段：1。详细设计见 docs/DESIGN.md。

## 职责

- `main.py`：启动 FastAPI（web/）和 APScheduler，读取 `config/schedule.yaml`。
- 任务：collect（07:00，完成后触发 prepare）、email（09:00、15:00）、daily_summary（21:00）。
- 每个任务开始和结束写 `runs` 表；`settings.paused = true` 时所有任务跳过。
- `catch_up_on_start`：开机时检查错过的任务并补跑。
- 熔断（DESIGN 9.3）：同一公司短时间反复操作、同一动作反复失败 → 写 `settings.paused`，通知用户。

## 可复用的旧代码（reference/job-search-v1/）

reference/job-search-v1/job-agent/run_round.sh（阶段顺序参考）
