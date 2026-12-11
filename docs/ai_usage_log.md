> 此文档用来记录AI使用和开发过程记录，您需要填写使用环节、AI模型名称、参与方式、人工工作、最终结果（是否采用ai建议、是否通过测试）

# AI 使用与开发过程记录

| 日期 | 使用环节 | AI 模型名称 | 参与方式 | 人工工作 | 是否采用 AI 建议 | 是否通过测试 | 最终结果 / 备注 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2026-12-11 | 阶段A-1：模型客户端与主张抽取骨架 | DeepSeek Harness（deepseek-flash） | 生成 `src/llm_client.py`、`src/claim_extractor.py` 的骨架、docstring 与单元测试 | 确认两模块职责边界（客户端不放业务 prompt）；确定 kind 五类枚举与启发式降级策略；逐文件审阅后提交 | 部分采用：结构与错误处理采用，抽取 prompt 待用真实样本重写 | 是（`pytest tests/test_claim_extractor.py` → 11 passed） | 已推送 `a/llm-client`；prompt 尚未经真实模型与样本验证，抽取质量未评估 |

## 待办

- 拿到 `OPENAI_API_KEY` 后：用 `data/sample.csv` 跑一次真实抽取，人工比对、改写 prompt，并补记第二行。
