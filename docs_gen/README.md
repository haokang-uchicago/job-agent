# docs_gen/ — cover letter 生成和渲染

所属阶段：3。详细设计见 docs/DESIGN.md。

## 职责

- `cover_letter.py`：调用 llm 的 cover_letter 任务生成 JSON；事实只来自 `profile/facts.yaml`，加入 `profile/writing_samples/` 定风格。
- 事实核查：每个数字和经历必须能在 facts.yaml 找到出处，找不到标为“需要看一眼”。
- 渲染：复用旧版 build_cover_letter.py / render_cover.mjs 输出 PDF 和 Word，带一页检查。
- 草稿和终稿都存版本（documents 表）。

## 可复用的旧代码（reference/job-search-v1/）

resumes/cover-letters/build_cover_letter.py, render_cover.mjs, stripe-8128745.json, skills/2-apply/cover-letter-writer/SKILL.md, template.md
