# Echoes

## Cross-lingual Information Intelligence

Echoes 是一个跨语言信息传播分析原型，用于比较原文与译文中的事实主张、细节、立场语气和来源线索。它帮助读者发现传播过程中的保留、遗漏、增添或变化；评分概括文本之间的信息保真度，不判断原文主张本身是真是假。

## 当前功能

- 从原文与译文中提取原子主张。
- 对齐两侧主张，并标注保留、部分保留、遗漏、增添、矛盾、语气变化或需复核。
- 按四个维度生成带证据的评估：核心主张保留度（35%）、事实细节一致度（30%）、立场与语气一致度（20%）、来源与证据可追溯性（15%）。
- 提供 Streamlit 网页界面和 CSV 批量分析。
- 未配置模型密钥时仍可运行分句基线；跨语言判断会标为需人工复核，不会伪造模型评分。

## 本地运行

需要 Python 3.10 或更新版本。在仓库根目录安装 requirements.txt 中的依赖，然后运行 streamlit run app.py，网页会在本机打开。

如需启用 LLM 分析，将 .env.example 复制为 .env，填入 OPENAI_API_KEY；可通过 OPENAI_MODEL 指定模型。配置密钥后，文本会发送给所配置的模型服务进行分析。请勿提交包含真实密钥的 .env 文件。

## CSV 格式

批处理 CSV 至少包含 source_text 和 translated_text 两列；可选列为 source_title 和 source_url。示例见 data/sample.csv。

## 项目结构

- app.py：网页入口。
- src/：模型客户端、主张提取、对齐、评分、报告和批处理模块。
- tests/test_evaluator.py：评分公式的单元测试。
- docs/technical_design.md：技术设计和数据流。
- docs/evaluation_criteria.md：评分维度、权重及解释规则。

## 评分说明

维度仅在存在可用评估证据时计分。缺少证据的维度会从总分加权计算中排除，并对其余维度重新归一化。没有可评估证据时，总分显示为“未评估”。报告应与文本证据一起阅读，不能替代人工核查或事实核验。
