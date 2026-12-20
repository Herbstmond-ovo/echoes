# Echoes

Echoes 是一个面向中英文文献与新闻的跨语言语义偏移评估工具。通过提取和对齐原文与译文中的事实主张，识别信息在翻译、摘要和转述过程中出现的遗漏、增添、矛盾及语气变化。

> 原文：The tool **may** shorten reading time.  
> 译文：该工具**一定会**缩短阅读时间。

两句话描述了相同的事件，但译文将原文的可能性转化为了确定性。Echoes 提供逐条对齐结果与判断依据，帮助使用者定位此类偏差。

## 快速开始

需要 Python 3.11 或更高版本，建议使用虚拟环境。

```bash
git clone https://github.com/Herbstmond-ovo/echoes.git
cd echoes
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

启动后，通过浏览器打开终端显示的本地地址。

## 模型配置

将 [.env.example](.env.example) 复制为 `.env`，填写 API 密钥、模型名称及对应的服务地址，重启应用即可启用模型分析。

也可以在启动后点击工作台顶部的「⚙ 配置模型与参数」，在配置窗口中填写模型连接与推理参数、测试连接并调整四维权重：

- **保存并应用**：把模型连接与推理参数写入仓库根目录 `.env`（保留注释与其他键），立即生效；
- **仅本次会话**：只覆盖当前会话，不改动 `.env`，刷新页面后失效；
- **恢复环境默认**：清除会话覆盖，重新读取 `.env` 与环境变量。

未配置密钥时，仍可使用基础分句和人工复核功能，系统不会生成自动评分。

启用模型分析后，文本将发送至所配置的外部服务，可能产生调用费用。请勿提交包含真实密钥的 `.env` 文件。

## 使用方法

启动后在首页点击「进入翻译评估 →」进入工作台，包含两个页签：

- **单篇分析**：输入原文和译文（可选填来源标题、链接与语言），查看四维评分、逐条对齐结果及判断依据；「评分溯源与证据链」可在总分合成链路、维度逐条明细、主张与原文定位、多轮与运行溯源四个视角间切换，支持下载 Markdown 报告、复制报告摘要与下载评分溯源 JSON。
- **批量分析**：上传 UTF-8 编码的 CSV 文件，查看对齐状态分布、各维度平均分、逐样本结果与单样本下钻溯源，支持下载全部结果的 JSON 文件。

CSV 文件需包含 `source_text` 和 `translated_text` 两列，可选 `sample_id`（或 `id`）、`source_title`、`source_url`、`source_language`、`target_language` 列，格式见 [示例文件](data/sample.csv)。

## 评分说明

系统从四个维度评估跨语言信息保真度。

| 评价维度 | 权重 |
| --- | ---: |
| 核心主张保留度 | 35% |
| 事实细节一致度 | 30% |
| 立场与语气一致度 | 20% |
| 来源与证据可追溯性 | 15% |

四个维度的权重可在配置窗口中自定义，未调整时使用上表默认值。对齐默认进行多轮（`ALIGNMENT_RUNS`，默认 2 轮）并聚合多数状态；多轮结果不一致时标记为不稳定，并在运行溯源中展示各轮差异。缺少有效评分依据的维度不参与加权，其余权重重新归一化。译文增添项单独统计，不直接扣分。当对齐结果不完整时，系统暂停自动评分并提示人工复核。

评分反映文本之间的信息保留程度，原文所述事实的真实性仍需另行核验。

## 测试

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

推送或提交 Pull Request 后，GitHub Actions 会在 Python 3.11–3.14 上自动运行同一套测试（见 [.github/workflows/ci.yml](.github/workflows/ci.yml)）。

## 相关文档

- [技术设计](docs/technical_design.md)
- [评分规则](docs/evaluation_criteria.md)
- [主张抽取质量分析](docs/extraction_quality.md)
- [AI 使用记录](docs/ai_usage_log.md)
- [测试用例](tests)
