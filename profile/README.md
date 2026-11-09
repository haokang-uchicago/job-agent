# profile/ — 用户维护的资料

- `facts.yaml`：事实总表，所有经历、项目、技能、数字的唯一来源。阶段 3 从 reference/job-search-v1/profile/candidate.yaml 迁移，用户校对。
- `resumes/`：DA.pdf、DS.pdf、DE.pdf、AI_E.pdf、PM.pdf。2026-11-09 起全部暂用旧版 Classic 样式（D47，来自 reference/job-search-v1/resumes/output/；DA 用 Data Scientist 那份）。用户写好新的 DA、DS、DE 后替换同名文件；agent 会发现文件变了，列出和事实总表不一样的地方让用户确认；简历里没写的经历会问保留还是删除（D49）。事实总表每次被改之前备份到 `backups/`。
- cover letter 模板：等用户提供（D48）；之前用旧版 Stripe 那封。
- `writing_samples/`：用户自己写过的文字（求职信、个人陈述），让 cover letter 风格像用户本人。

这里的内容**不进 git**（D20），只有本 README 和不含个人信息的 `*.example.yaml` 格式样例进 git。密码和证件信息放 personal/。
