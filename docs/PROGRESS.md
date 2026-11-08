# 开发进度

| 阶段 | 状态 | 完成日期 | 备注 |
|---|---|---|---|
| 1 项目骨架、采集、岗位页 | 进行中 | | 第①步骨架完成（2026-11-07） |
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
| ② GitHub 清单采集 | 未开始 | |
| ③ 公司官网 + Workday | 未开始 | |
| ④ 增量和下架 | 未开始 | |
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
```
