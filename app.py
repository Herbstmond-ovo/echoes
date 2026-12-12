"""Echoes Streamlit 入口：单篇分析与 CSV 批量分析。

界面层只负责收集文本和展示结果；抽取、对齐、评分、报告全部在 src/ 内完成。
没有模型密钥时仍可启动，但结果会整篇标记为需复核，并显示降级原因。
"""

from __future__ import annotations

import csv
import io
import json

import streamlit as st

from src.batch_analysis import analyze_pair, analyze_rows
from src.llm_client import is_available

st.set_page_config(page_title="Echoes 跨语言信息保真度", layout="wide")
st.title("Echoes｜跨语言信息保真度评估")
st.caption("比较原文与译文的信息保留情况；不判断原文主张本身是否真实。")

if not is_available():
    st.warning(
        "未检测到 OPENAI_API_KEY。抽取会降级为启发式分句，对齐整篇退回待复核，"
        "不会输出自动评分。请在仓库根目录的 .env 中配置后重启。"
    )

VALUE_NONE = "未指定"
LANGUAGE_OPTIONS = [VALUE_NONE, "zh", "en", "other"]


def _optional_language(value: str):
    return None if value == VALUE_NONE else value


def _score_text(value):
    return "未评估" if value is None else f"{float(value):.2f}"


def _render_result(result: dict) -> None:
    evaluation = result.get("evaluation", {})
    overall = evaluation.get("overall_score")
    st.metric("综合分（0-100）", _score_text(overall))

    if result.get("degraded"):
        reasons = result.get("degraded_reasons") or []
        st.warning("本次结果已整篇退回待复核：" + ("；".join(reasons) or "存在降级"))

    dimensions = evaluation.get("dimensions", {})
    st.subheader("维度得分")
    st.dataframe(
        [
            {
                "维度": item.get("label", key),
                "权重": f"{float(item.get('weight', 0)) * 100:.0f}%",
                "得分": _score_text(item.get("score")),
            }
            for key, item in dimensions.items()
        ],
        use_container_width=True,
        hide_index=True,
    )

    st.subheader("对齐明细")
    source_texts = {claim.get("id"): claim.get("text", "") for claim in result.get("source_claims", [])}
    target_texts = {claim.get("id"): claim.get("text", "") for claim in result.get("target_claims", [])}
    st.dataframe(
        [
            {
                "原文": source_texts.get(item.get("source_id"), "—"),
                "译文": target_texts.get(item.get("target_id"), "—"),
                "状态": item.get("status"),
                "置信度": item.get("confidence"),
                "细节": item.get("detail_score"),
                "语气": item.get("tone_score"),
                "理由": item.get("reason"),
            }
            for item in result.get("alignments", [])
        ],
        use_container_width=True,
        hide_index=True,
    )

    markdown = result.get("report_markdown", "")
    st.download_button(
        "下载 Markdown 报告",
        data=markdown.encode("utf-8"),
        file_name="echoes_report.md",
        mime="text/markdown",
    )
    with st.expander("查看完整报告"):
        st.markdown(markdown)


tab_single, tab_batch = st.tabs(["单篇分析", "CSV 批量"])

with tab_single:
    col_left, col_right = st.columns(2)
    with col_left:
        source_title = st.text_input("原文标题（可选）")
        source_url = st.text_input("原文链接（可选）")
        source_language = st.selectbox("原文语言", LANGUAGE_OPTIONS, index=0)
    with col_right:
        target_language = st.selectbox("译文语言", LANGUAGE_OPTIONS, index=0)
        use_llm = st.checkbox("使用模型分析", value=is_available())

    source_text = st.text_area("原文", height=180)
    translated_text = st.text_area("译文", height=180)

    if st.button("开始分析", type="primary"):
        try:
            result = analyze_pair(
                source_text,
                translated_text,
                source_title=source_title,
                source_url=source_url,
                source_language=_optional_language(source_language),
                target_language=_optional_language(target_language),
                use_llm=use_llm,
            )
        except Exception as exc:  # 界面层显示错误，不吞掉原因
            st.error(f"分析失败：{exc}")
        else:
            _render_result(result)

with tab_batch:
    uploaded = st.file_uploader("上传 CSV（需含 source_text、translated_text）", type=["csv"])
    if uploaded is not None:
        try:
            text = uploaded.getvalue().decode("utf-8-sig")
            rows = list(csv.DictReader(io.StringIO(text)))
        except Exception as exc:
            st.error(f"CSV 读取失败：{exc}")
        else:
            st.caption(f"共 {len(rows)} 条样本")
            if st.button("开始批量分析"):
                try:
                    results = analyze_rows(rows, use_llm=is_available())
                except Exception as exc:
                    st.error(f"批量分析失败：{exc}")
                else:
                    st.dataframe(
                        [
                            {
                                "样本": item.get("sample_id"),
                                "综合分": _score_text(item.get("evaluation", {}).get("overall_score")),
                                "降级": "是" if item.get("degraded") else "否",
                                "原因": "；".join(item.get("degraded_reasons") or []),
                            }
                            for item in results
                        ],
                        use_container_width=True,
                        hide_index=True,
                    )
                    payload = json.dumps(results, ensure_ascii=False, indent=2)
                    st.download_button(
                        "下载 JSON 结果",
                        data=payload.encode("utf-8"),
                        file_name="echoes_batch.json",
                        mime="application/json",
                    )
