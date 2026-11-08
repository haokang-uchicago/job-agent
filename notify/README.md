# notify/ — Discord 机器人

所属阶段：7。详细设计见 docs/DESIGN.md。

## 职责

- 只响应 `DISCORD_OWNER_ID`。
- 频道：待确认（截图 + 确认提交 / 稍后 / 去网站检查，批量“一键批准”）、新问题（弹窗回答）、每日新岗位、申请动态、每晚汇总。
- 命令：全部暂停 / 恢复。
- 批准按钮和 dashboard 走同一个批准接口。

## 可复用的旧代码（reference/job-search-v1/）

无
