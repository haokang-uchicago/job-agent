# agent/ — 调度器和程序入口

所属阶段：1。详细设计见 docs/DESIGN.md。

## 职责

- `scheduler.py`：APScheduler（程序内，不用 cron / launchd / 任务计划程序），读取 `config/schedule.yaml`。`uv run python -m agent run` 启动，和 FastAPI 网页（web/）在同一个程序里运行。
- 任务：collect（07:00：采集 + enrich + H-1B + 打分；阶段 4 起完成后触发 prepare）、email（09:00、15:00，阶段 2）、daily_summary（21:00，阶段 7）。还没做的任务不注册。
- `resume_watch.py` + `facts_edit.py`（D49）：每 5 分钟检查一次简历指纹（调度器里的 resume-watch，开机也查一次），变了就和事实总表对比，差别等用户在 dashboard 上处理；只有用户点了才改 facts.yaml（先备份、改完校验、保留注释）。命令 `agent resume-check`。
- 同一个任务不会同时跑两份；任务失败只记日志和 `runs`，不影响下一次。日志在 `data/logs/agent.log`。
- 每个任务开始和结束写 `runs` 表；`settings.paused = true` 时所有任务跳过。
- `catch_up_on_start`：启动时检查每个任务最近一次的预定时间之后有没有成功运行过（collect 要求是完整采集，手动只跑部分来源的不算），没有就马上补跑一次；上次没跑完就被关掉的运行记为失败（D39）。
- 熔断（DESIGN 9.3）：同一公司短时间反复操作、同一动作反复失败 → 写 `settings.paused`，通知用户。

## 可复用的旧代码（reference/job-search-v1/）

reference/job-search-v1/job-agent/run_round.sh（阶段顺序参考）
