> 此文档用来记录AI使用和开发过程记录，您需要填写使用环节、AI模型名称、参与方式、人工工作、最终结果（是否采用ai建议、是否通过测试）

# AI 使用与开发过程记录

| 日期 | 使用环节 | AI 模型名称 | 参与方式 | 人工工作 | 是否采用 AI 建议 | 是否通过测试 | 最终结果 / 备注 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2026-12-11 | 阶段A-1：模型客户端与主张抽取骨架 | DeepSeek Harness（deepseek-flash） | 生成 `src/llm_client.py`、`src/claim_extractor.py` 的骨架、docstring 与单元测试 | 确认两模块职责边界（客户端不放业务 prompt）；确定 kind 五类枚举与启发式降级策略；逐文件审阅后提交 | 部分采用：结构与错误处理采用，抽取 prompt 待用真实样本重写 | 是（`pytest tests/test_claim_extractor.py` → 11 passed） | 已推送 `a/llm-client`；prompt 尚未经真实模型与样本验证，抽取质量未评估 |
| 2026-12-11 | 阶段A-2：真实样本验证与 prompt 修正 | DeepSeek Harness（deepseek-flash）；被测模型 deepseek-flash（DeepSeek API） | 用 `data/sample.csv` 跑真实抽取；定位「引述句与被引述内容被拆成两条」的重复问题；新增去重后处理 `drop_contained` 与一条 prompt 规则 | 审阅抽取结果，判断 S3/S4 属同一条信息的重复而非两条独立主张；确认修复后原文/译文两侧呈 3:3 对称；补 2 个单元测试 | 采用 | 是（`pytest tests/` → 13 passed；真实 API 调用 1 次成功，method 由 heuristic 变为 llm） | 仅 2 句样本，尚不足以评估整体抽取质量；已知瑕疵：限定条件与 object 有重复（如 T1 的 "in 2024"） |
| 2026-12-12 | 阶段A-3：拆分标准确定与 prompt 迭代 | DeepSeek Harness（deepseek-flash）；被测模型 deepseek-flash | 把人工判断改写成可执行标准「一条主张 = 一个谓词框架 + 论元」；补「引述链每层单独成条」「作者/载体/资助各自成条」「证据性引导与结论合并」三条规则；四轮迭代后用 16 条样本回归 | 逐条判断 16 条样本：V1 切得对、V8 应拆两条、V11 三条更合适、整体偏细但不拆包含关系；指出 V5/V9 因新规则出现过拆分 | 采用（按人工判断改写规则；V2 的过拆未采纳，记为已知问题） | 是（`pytest tests/` → 19 passed；16 条样本 15 条达标） | 新增 `docs/extraction_quality.md`；V2 在 1/2/3 条之间浮动，属模型随机性 |
| 2026-12-12 | 阶段A-4：降级可见性与解析重试 | DeepSeek Harness（deepseek-flash） | 定位「模型调用失败被 `except LLMError: pass` 吞掉、静默退回分句」的问题；改为打印 `[warn]` 并保留失败原因；`complete_json` 对「返回非法 JSON」重试一次；新增 6 个测试 | 确认降级与「模型返回 0 条」都会触发警告；确认显式关闭模型时不误报；补充 10 条边界样本并逐条判断 | 采用 | 是（19 passed；再跑 16 条样本，启发式 0 条） | 静默降级已解决；解析重试只覆盖 JSON 层，网络重试仍由 `_chat` 负责 |

## 待办

- **等 B 的 `alignment.py`**：目前整条链断在对齐器，`claims → 分数` 跑不通。
- 与 B 确认契约：每条 source claim 必须产出一行对齐；无对应项时 `target_id=null`、`status="omitted"`，否则 `evaluator` 会漏计、分数虚高。
- 对齐器就位后，用这 16 条样本做端到端回归。
- 低优先级：英文兜底分句（`split_sentences` 目前只识别中文标点）。
- V2 的不稳定性：在实验章节如实说明，或采用“同一文本跑两次取稳定结果”。
