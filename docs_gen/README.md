# docs_gen/ — cover letter 生成和渲染

所属阶段：3。详细设计见 docs/DESIGN.md。

## 现状（阶段 3 第④步）

- `letter.py`：同一份内容出 Word（python-docx）和 PDF（reportlab 直接生成，不需要 Word 或 LibreOffice，Mac 用 Word 自带的 Cambria，Windows 用系统自带的）。版式照旧版 Stripe 那封（D48）；联系方式那一行自动缩小字号保证在一行；一页检查和预览图用 PDF。
- `resume_source.py`（D61）：把这份申请要上传的简历读成按行编号的文字（r1、r2…；一条 bullet 换行了也算一行），去掉邮箱、电话、链接；cover letter 和开放题只能用它。
- `factcheck.py`：数字只能来自这份简历（不算日期）或岗位 JD；引用的简历行号必须存在；有关于用户的数字的段落必须注明出处、全文至少引用 2 行；不能提签证、担保、薪资；280-400 字。
- `cover_letter.py` + `agent cover-letter <岗位 id 或公司关键词>`：岗位 + 要上传的简历（不发电话、邮箱、链接）+ 模板 → 模型（开思考）→ 事实核查，不通过就把问题告诉模型重写一次 → 写进 `applications/<岗位>/`（D51）：终稿 PDF / Word、`drafts/` 里每版的 JSON 和预览图、`job.md`、简历副本；documents 表记录路径。两次都不通过的照样保存，标为“需要看一眼”。
- 提示词分两半：通用规则在 `llm/prompts/cover_letter.md`（进 git，不含个人信息）；用户的模板和示例信在 `profile/cover_letter_template.md`（不进 git，D48 新模板到了替换这个文件）。
- 自动检查管不到措辞：模型偶尔会写一句简历里没有的泛泛之谈，要用户看一眼。

## 职责

- `cover_letter.py`：调用 llm 的 cover_letter 任务生成 JSON；经历只来自要上传的那份简历（D61），抬头来自知识库（D62），加入 `profile/writing_samples/` 定风格。
- 事实核查：每个数字和经历必须能在这份简历里找到出处，找不到标为“需要看一眼”。
- 渲染：复用旧版 build_cover_letter.py / render_cover.mjs 输出 PDF 和 Word，带一页检查。
- 草稿和终稿都存版本（documents 表）。

## 可复用的旧代码（reference/job-search-v1/）

resumes/cover-letters/build_cover_letter.py, render_cover.mjs, stripe-8128745.json, skills/2-apply/cover-letter-writer/SKILL.md, template.md
