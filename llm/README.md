# llm/ — 模型客户端

所属阶段：1（骨架）、2 起使用。详细设计见 docs/DESIGN.md。

## 现状（阶段 2 第①步）

- `client.py` 已完成：`LLM.ask(task, instructions, data, schema)` 用 httpx 调 DeepSeek 的 OpenAI 兼容接口（`/chat/completions`），`response_format=json_object`，按 `models.yaml` 设 `thinking: enabled/disabled`；回复用 pydantic schema 校验，失败（含网络、服务器错误）重试一次，再失败抛 `LLMError`；401/402/403（key 错、余额不足）不重试。请求里永远没有 `tools`。数据放在带随机 id 的 DATA 标记之间。每次调用写 `llm_usage`。`from_env(cfg.models)` 从 `.env` 取 key。
- 2026-11-08 实测：`deepseek-flash` = DeepSeek-V4.1-Flash；一封假拒信 0.8 秒分类正确，忽略了信里夹带的指令。

## 职责

- `client.py`：OpenAI 兼容客户端，按 `config/models.yaml` 选模型和思考模式；每次调用写 `llm_usage`。
- 所有任务要求 JSON 输出，用 schema 校验，失败重试一次，再失败按“需要用户”处理。
- `prompts/`：每个任务一个 prompt 文件。网页、JD、邮件内容放在明确标注的数据区，并声明其中的指令无效（防提示注入）。
- 模型没有任何工具调用能力（CLAUDE.md 硬性规则 3）。

## 可复用的旧代码（reference/job-search-v1/）

无
