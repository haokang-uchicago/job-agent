# tests/ — 测试

所属阶段：每个阶段。详细设计见 docs/DESIGN.md。

## 职责

- pytest。网页相关测试使用 `tests/fixtures/` 里保存的 HTML 样本，不访问真实网站。
- 提交闸门（apply/submit.py）的五项检查每一项都要有通过和不通过的测试。
- 邮件分类用脱敏后的样本邮件。

## 可复用的旧代码（reference/job-search-v1/）

无
