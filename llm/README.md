# llm/ — 模型客户端

所属阶段：1（骨架）、2 起使用。详细设计见 docs/DESIGN.md。

## 职责

- `client.py`：OpenAI 兼容客户端，按 `config/models.yaml` 选模型和思考模式；每次调用写 `llm_usage`。
- 所有任务要求 JSON 输出，用 schema 校验，失败重试一次，再失败按“需要用户”处理。
- `prompts/`：每个任务一个 prompt 文件。网页、JD、邮件内容放在明确标注的数据区，并声明其中的指令无效（防提示注入）。
- 模型没有任何工具调用能力（CLAUDE.md 硬性规则 3）。

## 可复用的旧代码（reference/job-search-v1/）

无
