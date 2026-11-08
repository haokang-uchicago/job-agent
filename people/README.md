# people/ — LinkedIn 联系人和联系计划

所属阶段：8。详细设计见 docs/DESIGN.md。

## 职责

- 不自动访问 LinkedIn（D16）。“更新联系人”只是在用户浏览器里打开导出页链接。
- `watch_downloads.py`：监控 `DOWNLOADS_DIR`，发现 LinkedIn 导出压缩包后解压。
- `import_contacts.py`：读 Connections.csv（跳过开头说明行；不保存邮箱列），按主页链接去重，记录换公司的人。
- `match.py`：按公司字段匹配岗位库；关系强度规则沿用旧版 network_ties。
- `outreach.py`：生成 LinkedIn 搜索链接；为想联系的人写邀请附言（≤300 字符）和接受后的消息。

## 可复用的旧代码（reference/job-search-v1/）

skills/2-apply/outreach-drafter/SKILL.md, job-agent/config/network_ties.json, profile/linkedin_connections.csv, job-agent/data/rounds/round-01/outreach/README.md（第一批 6 个邀请已于 11/05 发出）
