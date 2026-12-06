import pandas as pd
import streamlit as st
from dotenv import load_dotenv

from src.batch_analysis import analyze_batch_csv, analyze_document
from src.llm_client import is_configured

load_dotenv()
st.set_page_config(page_title="Echoes", page_icon="🔎", layout="wide")

st.title("Echoes")
st.caption("跨语言信息传播分析 · 对照原文与译文中的主张、细节、语气和来源线索。")

if not is_configured():
    st.info(
        "当前未配置 OPENAI_API_KEY。界面仍可使用本地分句基线；"
        "跨语言匹配会标记为需人工复核，也不会生成推测性的自动评分。"
    )

left, right = st.columns(2)
with left:
    source_text = st.text_area(
        "原文",
        height=260,
        placeholder="粘贴原文。支持中文、英文及其他语言。",
        key="source_text",
    )
with right:
    translated_text = st.text_area(
        "译文或转述",
        height=260,
        placeholder="粘贴需要比较的译文或转述。",
        key="translated_text",
    )

meta_left, meta_right = st.columns(2)
with meta_left:
    source_title = st.text_input("来源标题（可选）", key="source_title")
with meta_right:
    source_url = st.text_input("来源链接（可选）", key="source_url")

if st.button(
    "分析文本",
    type="primary",
    disabled=not (source_text.strip() and translated_text.strip()),
):
    with st.spinner("正在提取主张并比较两段文本…"):
        st.session_state["echoes_result"] = analyze_document(
            source_text=source_text,
            translated_text=translated_text,
            source_title=source_title,
            source_url=source_url,
        )

result = st.session_state.get("echoes_result")
if result:
    evaluation = result["evaluation"]
    alignment = result["alignment"]
    used_fallback = (
        alignment.get("method") != "llm"
        or any(claim.get("method") != "llm" for claim in result["source_claims"])
        or any(claim.get("method") != "llm" for claim in result["target_claims"])
    )
    if used_fallback:
        st.warning(
            "本次分析使用了本地基线。跨语言语义判断、细节评分和语气评分需要人工复核。"
        )

    dimensions = evaluation["dimensions"]
    metric_columns = st.columns(5)
    metric_values = [
        ("综合分", evaluation["overall_score"]),
        ("主张保留", dimensions["claim_preservation"]["score"]),
        ("细节一致", dimensions["detail_consistency"]["score"]),
        ("立场与语气", dimensions["stance_tone"]["score"]),
        ("来源可追溯", dimensions["traceability"]["score"]),
    ]
    for column, (label, score) in zip(metric_columns, metric_values):
        value = "未评估" if score is None else f"{score:.1f} / 100"
        column.metric(label, value)

    if evaluation["overall_score"] is None:
        st.caption("当前证据不足以生成总分。请配置模型或人工复核主张对齐结果。")
    else:
        st.caption(
            f"总分只汇总已有证据的维度；已纳入权重 "
            f"{evaluation['evaluated_weight'] * 100:.0f}%。"
        )

    st.subheader("主张对齐")
    source_by_id = {claim["id"]: claim["text"] for claim in result["source_claims"]}
    target_by_id = {claim["id"]: claim["text"] for claim in result["target_claims"]}
    table_rows = []
    for item in alignment["alignments"]:
        table_rows.append(
            {
                "原文主张": source_by_id.get(item.get("source_id"), ""),
                "译文主张": target_by_id.get(item.get("target_id"), ""),
                "判断": item.get("status", "needs_review"),
                "置信度": item.get("confidence"),
                "理由": item.get("reason", ""),
            }
        )
    if table_rows:
        st.dataframe(pd.DataFrame(table_rows), use_container_width=True, hide_index=True)
    else:
        st.write("没有提取到可比较的主张。")

    st.subheader("各维度说明")
    for key, dimension in dimensions.items():
        score = dimension["score"]
        label = "未评估" if score is None else f"{score:.1f} / 100"
        st.markdown(f"**{dimension['label']}（权重 {dimension['weight'] * 100:.0f}%）**：{label}")
        if dimension.get("evidence"):
            st.caption(dimension["evidence"])

    st.download_button(
        "下载 Markdown 报告",
        data=result["report"],
        file_name="echoes_report.md",
        mime="text/markdown",
    )

st.divider()
st.subheader("CSV 批量分析")
st.caption(
    "CSV 需要 source_text 和 translated_text 两列；source_title 与 source_url 为可选列。"
)
uploaded_csv = st.file_uploader("选择 CSV 文件", type=["csv"], key="batch_csv")
if uploaded_csv and st.button("分析 CSV", key="analyze_csv"):
    try:
        csv_text = uploaded_csv.getvalue().decode("utf-8-sig")
        with st.spinner("正在逐行分析 CSV…"):
            batch_rows = analyze_batch_csv(csv_text)
        st.session_state["echoes_batch"] = batch_rows
    except (UnicodeDecodeError, ValueError) as error:
        st.error(str(error))

batch_rows = st.session_state.get("echoes_batch")
if batch_rows is not None:
    st.dataframe(pd.DataFrame(batch_rows), use_container_width=True, hide_index=True)
    csv_data = pd.DataFrame(batch_rows).to_csv(index=False).encode("utf-8-sig")
    st.download_button(
        "下载批量结果 CSV",
        data=csv_data,
        file_name="echoes_batch_results.csv",
        mime="text/csv",
        key="download_batch",
    )
