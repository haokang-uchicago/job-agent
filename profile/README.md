# profile/ — 用户维护的资料

- `facts.yaml`：事实总表，所有经历、项目、技能、数字的唯一来源。阶段 3 从 reference/job-search-v1/profile/candidate.yaml 迁移，用户校对。
- `resumes/`：DA.pdf、DS.pdf、DE.pdf（用户在写），AI_E.pdf、PM.pdf（暂用旧版，来自 reference/job-search-v1/resumes/output/）。
- `writing_samples/`：用户自己写过的文字（求职信、个人陈述），让 cover letter 风格像用户本人。

这里的内容**不进 git**（D20），只有本 README 和不含个人信息的 `*.example.yaml` 格式样例进 git。密码和证件信息放 personal/。
