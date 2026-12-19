# Echoes

Echoes 是一个面向中英文文献与新闻的跨语言语义偏移评估工具。通过提取和对齐原文与译文中的事实主张，识别信息在翻译、摘要和转述过程中出现的遗漏、增添、矛盾及语气变化。

> 原文：The tool **may** shorten reading time.  
> 译文：该工具**一定会**缩短阅读时间。

两句话描述了相同的事件，但译文将原文的可能性转化为了确定性。Echoes 提供逐条对齐结果与判断依据，帮助使用者定位此类偏差。

## 快速开始

需要 Python 3.10 或更高版本，建议使用虚拟环境。

```bash
git clone https://github.com/Herbstmond-ovo/echoes.git
cd echoes
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

启动后，通过浏览器打开终端显示的本地地址。

## 模型配置

将 [.env.example](.env.example) 复制为 `.env`，填写 API 密钥、模型名称及对应的服务地址，重启应用即可启用模型分析。

未配置密钥时，仍可使用基础分句和人工复核功能，系统不会生成自动评分。

启用模型分析后，文本将发送至所配置的外部服务，可能产生调用费用。请勿提交包含真实密钥的 `.env` 文件。

## 使用方法

- **单篇分析**：输入原文和译文，查看逐条对齐结果、四维评分及判断依据，支持导出 Markdown 报告。
- **批量分析**：上传 UTF-8 编码的 CSV 文件，查看样本统计与评分结果，支持导出 JSON 文件。

CSV 文件需包含 `source_text` 和 `translated_text` 两列，格式见 [示例文件](data/sample.csv)。

## 评分说明

系统从四个维度评估跨语言信息保真度。

| 评价维度 | 权重 |
| --- | ---: |
| 核心主张保留度 | 35% |
| 事实细节一致度 | 30% |
| 立场与语气一致度 | 20% |
| 来源与证据可追溯性 | 15% |

缺少有效评分依据的维度不参与加权，其余权重重新归一化。译文增添项单独统计，不直接扣分。当对齐结果不完整时，系统暂停自动评分并提示人工复核。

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
- [测试用例](tests)
