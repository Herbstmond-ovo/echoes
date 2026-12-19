# 技术设计

## 目标与边界

Echoes 比较同一信息在原文与译文或转述中的呈现差异。系统输出结构化主张、对齐关系、维度分数和文本理由。它不验证来源文本所述事实是否真实，也不把语言流畅度当作信息保真度。

## 组件

- app.py：Streamlit 网页入口，提供双文本输入、来源元数据、CSV 上传、结果展示和下载。
- src/llm_client.py：读取环境变量并调用兼容 JSON 模式的 OpenAI Chat Completions 接口。没有密钥时抛出配置错误，由上层降级为启发式/待复核结果。
- src/claim_extractor.py：优先让模型把文本拆成原子主张；模型不可用时按中英文标点和换行分句，并将结果标为启发式提取；超长单段会硬切分块。
- src/alignment.py：让模型对齐主张并评估细节、语气及来源归属。固定输入顺序和 ID，按来源/译文 ID 排序输出；非法 ID、配对不一致或覆盖率不完整时整篇降级，不把模型漏项推断为遗漏/增添。多轮对齐不一致时标记 unstable。
- src/evaluator.py：根据有证据的对齐结果计算四个维度的分数和归一化总分。
- src/report.py：生成包含分数、对齐理由和复核提示的 Markdown 报告。
- src/batch_analysis.py：处理单篇文本和 CSV 批次，统一使用相同的分析流程。

## 数据流

1. 接收原文、译文及可选来源标题和 URL。
2. 对两段文本分别抽取主张，并为主张生成稳定的 S1、T1 等编号。
3. 对齐器为每项主张返回对应项、状态、置信度、细节分数、语气分数和理由；同时给出来源可追溯性评分。
4. 评分器按原文主张聚合保留度和细节一致度，聚合可用的语气分数，并读取全局来源可追溯性分数。
5. 评分器排除没有证据的维度，再按剩余权重归一化综合分。
6. 报告和界面展示分数、证据及需人工复核的内容。

## 结构化数据

主张字段包括 id、text、kind、subject、predicate、object、qualifiers 和 method。对齐字段包括 source_id、target_id、status、confidence、detail_score、tone_score、reason 和 method。评分字段为 0 到 1 的比例，展示时转换为 0 到 100。

模型输出状态限定为 preserved、partial、omitted、added、contradicted、tone_shift 和 needs_review。缺失评分保持为空，不自动改为零分。没有模型密钥或调用失败时，分句基线可供整理文本，但跨语言语义判断显示为待复核。

## 配置与运行

Python 3.10+ 环境安装 requirements.txt 中的依赖后，在仓库根目录运行 streamlit run app.py。复制 .env.example 为 .env 并设置 OPENAI_API_KEY 可启用模型分析；OPENAI_MODEL 用于指定模型；使用中转、DeepSeek 等兼容服务时必须填写 OPENAI_BASE_URL。ALIGNMENT_RUNS 控制对齐轮数（默认 2，设为 1 可降低成本），OPENAI_MAX_TOKENS 控制输出上限，OPENAI_TEMPERATURE 控制采样温度（默认 0，范围 0-2）。若端点不支持 temperature 或取值范围更窄，客户端会先降为 0，仍被拒绝时去除该参数重试。未设置密钥时应用仍可启动。

启用模型后，输入文本会发送到配置的模型服务。不要将密钥、机密文本或未经授权的数据放进示例文件或提交记录。

## 失败处理

模型调用失败、无效 JSON 或空响应会回退到启发式主张拆分和待复核对齐。对齐结果存在非法 ID、单侧状态不一致或覆盖率缺口时整篇降级，不输出自动评分。此回退不会声称文本语义相同，也不生成缺乏证据的自动评分。CSV 缺少必需列时会在上传后立即提示并阻止运行。批量分析中单行缺少文本或处理失败时，该样本记为失败项并标明原因，其余样本继续分析；界面通过进度回调逐条显示处理进度。
