# profile/ — 用户维护的资料

- 经历以每份简历为准（D61）：cover letter 和开放题只用这份申请要上传的简历。基本信息（姓名、联系方式、学历、工作经历的公司和时间等）在知识库（D62）。原来的事实总表 `facts.yaml` 已删除，备份在 `backups/facts-final-2026-11-12.yaml`。
- `resumes/`：DA.pdf、DS.pdf、DE.pdf、AI_E.pdf、PM.pdf。2026-11-09 起全部暂用旧版 Classic 样式（D47，来自 reference/job-search-v1/resumes/output/；DA 用 Data Scientist 那份）。用户写好新的 DA、DS、DE 后替换同名文件；agent 会发现文件变了，列出和事实总表不一样的地方让用户确认；简历里没写的经历会问保留还是删除（D49）。事实总表每次被改之前备份到 `backups/`。
- cover letter 模板：等用户提供（D48）；之前用旧版 Stripe 那封。
- `writing_samples/`：用户自己写过的文字（求职信、个人陈述），让 cover letter 风格像用户本人。

这里的内容**不进 git**（D20），只有本 README 进 git。密码和证件信息放 personal/。
