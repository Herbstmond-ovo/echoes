> 此文档用来记录AI使用和开发过程记录，您需要填写使用环节、AI模型名称、参与方式、人工工作、最终结果（是否采用ai建议、是否通过测试）

# AI 使用与开发过程记录

| 日期 | 使用环节 | AI 模型名称 | 参与方式 | 人工工作 | 是否采用 AI 建议 | 是否通过测试 | 最终结果 / 备注 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2026-12-11 | 阶段A-1：模型客户端与主张抽取骨架 | DeepSeek Harness（deepseek-flash） | 生成 `src/llm_client.py`、`src/claim_extractor.py` 的骨架、docstring 与单元测试 | 确认两模块职责边界（客户端不放业务 prompt）；确定 kind 五类枚举与启发式降级策略；逐文件审阅后提交 | 部分采用：结构与错误处理采用，抽取 prompt 待用真实样本重写 | 是（`pytest tests/test_claim_extractor.py` → 11 passed） | 已推送 `a/llm-client`；prompt 尚未经真实模型与样本验证，抽取质量未评估 |
| 2026-12-11 | 阶段A-2：真实样本验证与 prompt 修正 | DeepSeek Harness（deepseek-flash）；被测模型 deepseek-flash（DeepSeek API） | 用 `data/sample.csv` 跑真实抽取；定位「引述句与被引述内容被拆成两条」的重复问题；新增去重后处理 `drop_contained` 与一条 prompt 规则 | 审阅抽取结果，判断 S3/S4 属同一条信息的重复而非两条独立主张；确认修复后原文/译文两侧呈 3:3 对称；补 2 个单元测试 | 采用 | 是（`pytest tests/` → 13 passed；真实 API 调用 1 次成功，method 由 heuristic 变为 llm） | 仅 2 句样本，尚不足以评估整体抽取质量；已知瑕疵：限定条件与 object 有重复（如 T1 的 "in 2024"） |

## 待办

- 扩样本：用 5–10 对中英文本（覆盖数字错误、否定反转、遗漏、增添、语气变化）人工抽检抽取质量。
- 与 B 确认：启发式路径下 `kind` 为 `null` 时，其统计逻辑是否可接受。
- 与 B 联调：`sample.csv → claims → alignment → evaluator` 端到端跑通。
