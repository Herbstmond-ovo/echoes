"""Echoes｜跨语言信息保真度评估 —— 正式演示界面。

这一层只做两件事：收集输入、把结果展示清楚。
真正的抽取 / 对齐 / 评分 / 报告都在 src/ 里完成，界面不重复实现任何算法。

设计目标（答辩演示用）：
1. 一眼看懂：综合分用大号卡片，四维得分用进度条，对齐状态用彩色标签。
2. 交互友好：示例一键填充、加载状态、降级原因醒目提示。
3. 批量可分析：上传 CSV 后直接给出状态分布、维度均分、逐样本分数。

没有配置模型密钥时依然能打开界面，但结果会整篇标记「需人工复核」，
不会伪造自动评分 —— 这是项目边界，不要在演示时把它藏掉。
"""

from __future__ import annotations

import csv
import html
import io
import json
from collections import Counter

import streamlit as st

from src.batch_analysis import analyze_pair, analyze_rows
from src.llm_client import is_available

# ============================================================
# 1. 页面配置与常量
# ============================================================

st.set_page_config(
    page_title="Echoes｜跨语言信息保真度评估",
    page_icon="🔍",
    layout="wide",
    initial_sidebar_state="expanded",
)

VALUE_NONE = "未指定"
LANGUAGE_OPTIONS = [VALUE_NONE, "zh", "en", "other"]

# 对齐状态的中文名 + 颜色 + 一句话解释。
# 颜色只用于快速区分，方便演示时一眼看出问题类型。
STATUS_META = {
    "preserved": ("完整保留", "#16a34a", "译文完整表达了原文主张"),
    "partial": ("部分保留", "#ea580c", "主要意思在，但细节有缺失或弱化"),
    "omitted": ("遗漏", "#dc2626", "原文主张在译文中找不到"),
    "added": ("增添", "#9333ea", "译文出现原文没有的信息"),
    "contradicted": ("矛盾", "#991b1b", "译文意思与原文相冲突"),
    "tone_shift": ("语气变化", "#d97706", "事实相近但立场、语气发生偏移"),
    "needs_review": ("需复核", "#6b7280", "无法自动判断，需要人工确认"),
}

# 示例：一段真实的英译中，用来演示界面，不需要用户自己找文本。
EXAMPLE_SOURCE = "It's not just you - recent research showed nature can regulate our sense of time."
EXAMPLE_TARGET = "不仅仅是你，最近的研究表明，大自然可以调节我们的时间感。"

# ============================================================
# 2. 视觉样式（只作用于本页，用 .ec- 前缀避免污染）
# ============================================================

CUSTOM_CSS = """
<style>
  .ec-hero {
    background: linear-gradient(120deg, #0f172a 0%, #1e3a8a 55%, #0e7490 100%);
    color: #fff; padding: 26px 30px; border-radius: 16px; margin-bottom: 22px;
  }
  .ec-hero h1 { margin: 0 0 6px 0; font-size: 30px; letter-spacing: .5px; }
  .ec-hero p  { margin: 0; opacity: .88; font-size: 14px; }
  .ec-tag {
    display: inline-block; background: rgba(255,255,255,.16); color: #fff;
    padding: 3px 10px; border-radius: 999px; font-size: 12px; margin-right: 8px;
  }
  .ec-score {
    text-align: center; padding: 20px 16px; border-radius: 14px;
    background: #f8fafc; border: 1px solid #e2e8f0;
  }
  .ec-score .num { font-size: 52px; font-weight: 750; line-height: 1.1; }
  .ec-score .unit { font-size: 14px; color: #64748b; }
  .ec-bar-track {
    background: #e2e8f0; border-radius: 999px; height: 10px; overflow: hidden;
    margin-top: 6px;
  }
  .ec-bar-fill { height: 100%; border-radius: 999px; }
  .ec-badge {
    display: inline-block; padding: 2px 9px; border-radius: 999px;
    color: #fff; font-size: 12px; font-weight: 600; white-space: nowrap;
  }
  .ec-note {
    border-left: 4px solid #0e7490; background: #f0f9ff;
    padding: 10px 14px; border-radius: 6px; font-size: 13px; color: #334155;
  }
  .ec-legend-row { display: flex; align-items: center; gap: 8px; margin: 5px 0; font-size: 13px; }
</style>
"""
st.markdown(CUSTOM_CSS, unsafe_allow_html=True)

# ============================================================
# 3. 小工具函数：把结果里的数字 / 状态变成好看的展示
# ============================================================


def _score_text(value) -> str:
    """分数统一显示为两位小数；没有证据时写「未评估」，不拿 0 分冒充。"""
    if value is None:
        return "未评估"
    try:
        return f"{float(value):.2f}"
    except (TypeError, ValueError):
        return "未评估"


def _to_ratio(value) -> float:
    """0-100 的分数转成 0-1，给进度条用。"""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, min(v / 100.0, 1.0))


def _grade(score) -> tuple[str, str]:
    """按综合分给一个等级和颜色，方便评委快速定位。"""
    if score is None:
        return "未评估", "#64748b"
    v = float(score)
    if v >= 85:
        return "优秀", "#16a34a"
    if v >= 70:
        return "良好", "#2563eb"
    if v >= 55:
        return "一般", "#ea580c"
    return "偏低", "#dc2626"


def _badge(status: str) -> str:
    """把英文状态渲染成彩色中文标签。未知状态一律当「需复核」。"""
    label, color, _ = STATUS_META.get(status, STATUS_META["needs_review"])
    return f'<span class="ec-badge" style="background:{color}">{html.escape(label)}</span>'


def _bar_row(label: str, score, weight: float = None, color: str = "#2563eb") -> str:
    """一维分数条：左边名称，中间进度条，右边分数。"""
    ratio = _to_ratio(score)
    weight_text = f"（权重 {weight * 100:.0f}%）" if weight is not None else ""
    return f"""
    <div style="margin:9px 0">
      <div style="display:flex;justify-content:space-between;font-size:13px">
        <span>{html.escape(label)}{weight_text}</span>
        <strong>{_score_text(score)}</strong>
      </div>
      <div class="ec-bar-track">
        <div class="ec-bar-fill" style="width:{ratio * 100:.1f}%;background:{color}"></div>
      </div>
    </div>
    """


def _escaped(value) -> str:
    """往 HTML 表格里塞文本前先转义，防止译文里的尖括号破坏页面。"""
    text = "" if value is None else str(value)
    return html.escape(text).replace("\n", "<br>")


# ============================================================
# 4. 侧边栏：方法说明 + 图例（答辩时评委常问这两块）
# ============================================================

with st.sidebar:
    st.header("关于 Echoes")
    st.markdown(
        "把原文和它的传播版本（翻译 / 摘要 / 转述）逐条对齐，"
        "检查信息在传播中是否保留、弱化或走样。"
    )
    st.divider()
    st.subheader("四维评分")
    st.markdown(
        "- **核心主张保留度** 35%\n"
        "- **事实细节一致度** 30%\n"
        "- **立场与语气一致度** 20%\n"
        "- **来源与证据可追溯性** 15%"
    )
    st.divider()
    st.subheader("状态图例")
    for _key, (_label, _color, _desc) in STATUS_META.items():
        st.markdown(
            f'<div class="ec-legend-row">'
            f'<span class="ec-badge" style="background:{_color}">{_label}</span>'
            f'<span style="color:#64748b">{_desc}</span></div>',
            unsafe_allow_html=True,
        )
    st.divider()
    st.markdown(
        '<div class="ec-note">本工具只比较两段文本之间的信息保真度，'
        '不判断原文主张本身是否真实。</div>',
        unsafe_allow_html=True,
    )

# ============================================================
# 5. 页头
# ============================================================

st.title("Echoes｜跨语言信息保真度评估")
st.caption("逐条对齐原文与译文的主张，量化信息在传播中的保留与流失。")
st.markdown(
    """
    <div class="ec-hero">
      <div style="margin-top:2px">
        <span class="ec-tag">单篇分析</span>
        <span class="ec-tag">CSV 批量</span>
        <span class="ec-tag">四维评分</span>
        <span class="ec-tag">可解释对齐</span>
      </div>
    </div>
    """,
    unsafe_allow_html=True,
)

llm_ready = is_available()
if not llm_ready:
    st.warning(
        "未检测到模型密钥：抽取会降级为按标点分句，对齐结果整篇标记「需复核」，"
        "不会输出自动评分。这是刻意设计的安全降级，不是程序出错。"
        "如需完整体验，请在仓库根目录配置 .env 后重启。"
    )

use_llm = st.checkbox("使用模型分析", value=llm_ready)
st.caption("关闭后单篇和批量都只做分句演示，不产生自动评分。")

# ============================================================
# 6. 结果展示区（单篇用）
# ============================================================


def _render_result(result: dict) -> None:
    """渲染一篇分析的结果：总分卡片 → 四维条 → 对齐明细 → 报告。"""
    evaluation = result.get("evaluation", {})
    overall = evaluation.get("overall_score")
    grade, grade_color = _grade(overall)
    dimensions = evaluation.get("dimensions", {})

    # --- 综合分 + 降级提示 ---
    left, right = st.columns([1, 2])
    with left:
        st.markdown(
            f"""<div class="ec-score">
              <div class="num" style="color:{grade_color}">{_score_text(overall)}</div>
              <div class="unit">综合分（0-100）
              <span class="ec-badge" style="background:{grade_color}">{grade}</span></div>
            </div>""",
            unsafe_allow_html=True,
        )
    with right:
        if result.get("degraded"):
            reasons = "；".join(result.get("degraded_reasons") or []) or "存在降级"
            st.error(f"**本次结果整篇退回人工复核**：{reasons}")
        else:
            st.success("本次分析完成了自动对齐与评分。")
        if result.get("unstable"):
            stability = result.get("stability") or {}
            st.warning(
                "多轮对齐结果不一致"
                f"（运行 {stability.get('attempted') or stability.get('runs') or '多'} 轮，"
                f"状态变化 {stability.get('status_changes', '?')} 处，"
                f"分数变化 {stability.get('score_changes', '?')} 处）；"
                "以下分数为聚合值，建议逐条复核。"
            )
        method = result.get("alignment_method") or "未记录"
        weight = evaluation.get("evaluated_weight") or 0
        st.caption(f"对齐方式：{method}｜评估权重覆盖：{weight * 100:.0f}%")
        st.markdown(
            '<div class="ec-note">分数衡量的是两段文本之间的信息保真度，'
            '不代表原文主张为真，也不替代人工判断。</div>',
            unsafe_allow_html=True,
        )

    # --- 四维得分 ---
    st.subheader("四维得分")
    bars = "".join(
        _bar_row(
            item.get("label", key),
            item.get("score"),
            item.get("weight"),
            ["#16a34a", "#2563eb", "#d97706", "#0891b2"][i % 4],
        )
        for i, (key, item) in enumerate(dimensions.items())
    )
    st.markdown(bars, unsafe_allow_html=True)

    # --- 对齐明细 ---
    st.subheader("逐条对齐明细")
    source_texts = {c.get("id"): c.get("text", "") for c in result.get("source_claims", [])}
    target_texts = {c.get("id"): c.get("text", "") for c in result.get("target_claims", [])}
    rows = []
    for item in result.get("alignments", []):
        rows.append(
            "<tr>"
            f"<td style='padding:7px;border-bottom:1px solid #eef2f7'>{_escaped(source_texts.get(item.get('source_id'), '—'))}</td>"
            f"<td style='padding:7px;border-bottom:1px solid #eef2f7'>{_escaped(target_texts.get(item.get('target_id'), '—'))}</td>"
            f"<td style='padding:7px;border-bottom:1px solid #eef2f7'>{_badge(item.get('status', 'needs_review'))}</td>"
            f"<td style='padding:7px;border-bottom:1px solid #eef2f7'>{_score_text(item.get('confidence'))}</td>"
            f"<td style='padding:7px;border-bottom:1px solid #eef2f7'>{_score_text(item.get('detail_score'))}</td>"
            f"<td style='padding:7px;border-bottom:1px solid #eef2f7'>{_score_text(item.get('tone_score'))}</td>"
            f"<td style='padding:7px;border-bottom:1px solid #eef2f7'>{_escaped(item.get('reason'))}</td>"
            "</tr>"
        )
    if rows:
        st.markdown(
            "<table style='width:100%;font-size:13px;border-collapse:collapse'>"
            "<thead><tr style='background:#f1f5f9'>"
            "<th style='padding:8px;text-align:left'>原文主张</th>"
            "<th style='padding:8px;text-align:left'>译文主张</th>"
            "<th style='padding:8px;text-align:left'>状态</th>"
            "<th style='padding:8px;text-align:left'>置信度</th>"
            "<th style='padding:8px;text-align:left'>细节(0-1)</th>"
            "<th style='padding:8px;text-align:left'>语气(0-1)</th>"
            "<th style='padding:8px;text-align:left'>判断理由</th>"
            "</tr></thead><tbody>" + "".join(rows) + "</tbody></table>",
            unsafe_allow_html=True,
        )
    else:
        st.info("没有可展示的对齐明细。")

    # --- 报告 ---
    markdown = result.get("report_markdown", "")
    st.download_button(
        "下载 Markdown 报告",
        data=markdown.encode("utf-8"),
        file_name="echoes_report.md",
        mime="text/markdown",
    )
    with st.expander("查看完整报告"):
        st.markdown(markdown)


# ============================================================
# 7. 页签一：单篇分析
# ============================================================

tab_single, tab_batch = st.tabs(["单篇分析", "CSV 批量"])

with tab_single:
    st.markdown("输入一段原文和它的译文，逐条查看信息保留情况。")
    if st.button("载入示例文本"):
        st.session_state["example_loaded"] = True

    col_left, col_right = st.columns(2)
    with col_left:
        source_title = st.text_input("原文标题（可选）")
        source_url = st.text_input("原文链接（可选）")
        source_language = st.selectbox("原文语言", LANGUAGE_OPTIONS, index=0)
    with col_right:
        target_language = st.selectbox("译文语言", LANGUAGE_OPTIONS, index=0)

    default_source = EXAMPLE_SOURCE if st.session_state.get("example_loaded") else ""
    default_target = EXAMPLE_TARGET if st.session_state.get("example_loaded") else ""
    source_text = st.text_area("原文", value=default_source, height=150)
    translated_text = st.text_area("译文", value=default_target, height=150)

    if st.button("开始分析", type="primary"):
        if not source_text.strip() or not translated_text.strip():
            st.error("原文和译文都不能为空。")
        else:
            with st.spinner("正在抽取主张、逐条对齐并评分…"):
                try:
                    result = analyze_pair(
                        source_text,
                        translated_text,
                        source_title=source_title,
                        source_url=source_url,
                        source_language=None if source_language == VALUE_NONE else source_language,
                        target_language=None if target_language == VALUE_NONE else target_language,
                        use_llm=use_llm,
                    )
                except Exception as exc:
                    st.error(f"分析失败：{exc}")
                else:
                    _render_result(result)

# ============================================================
# 8. 页签二：CSV 批量 + 统计可视化
# ============================================================

with tab_batch:
    st.markdown(
        "上传含 `source_text` 和 `translated_text` 两列的 CSV，"
        "批量分析后直接看到分布统计和逐样本分数。"
    )
    uploaded = st.file_uploader("上传 CSV", type=["csv"])

    if uploaded is not None:
        try:
            text = uploaded.getvalue().decode("utf-8-sig")
            rows = list(csv.DictReader(io.StringIO(text)))
        except Exception as exc:
            st.error(f"CSV 读取失败：{exc}")
            rows = []

        if rows:
            st.caption(f"共读到 {len(rows)} 条样本")
            if st.button("开始批量分析", type="primary"):
                with st.spinner(f"正在分析 {len(rows)} 条样本…"):
                    try:
                        results = analyze_rows(rows, use_llm=use_llm)
                    except Exception as exc:
                        st.error(f"批量分析失败：{exc}")
                        results = []

                if results:
                    st.subheader("统计概览")

                    # 统计一：各对齐状态出现次数；统计二：维度均分；统计三：样本分。
                    status_counts = Counter()
                    dimension_sums = Counter()
                    dimension_n = Counter()
                    overall_values = []

                    for item in results:
                        evaluation = item.get("evaluation", {})
                        for status, count in (evaluation.get("counts") or {}).items():
                            status_counts[status] += count
                        for key, dim in (evaluation.get("dimensions") or {}).items():
                            score = dim.get("score")
                            if score is not None:
                                dlabel = dim.get("label", key)
                                dimension_sums[dlabel] += float(score)
                                dimension_n[dlabel] += 1
                        if evaluation.get("overall_score") is not None:
                            overall_values.append(float(evaluation["overall_score"]))

                    col_a, col_b = st.columns(2)
                    with col_a:
                        st.markdown("**对齐状态分布**")
                        if status_counts:
                            total = sum(status_counts.values())
                            for status, count in status_counts.most_common():
                                label, color, _ = STATUS_META.get(
                                    status, STATUS_META["needs_review"]
                                )
                                pct = count / total * 100
                                st.markdown(
                                    f'<div style="display:flex;justify-content:space-between;font-size:13px">'
                                    f'<span>{label}</span><span>{count} 条（{pct:.0f}%）</span></div>'
                                    f'<div class="ec-bar-track"><div class="ec-bar-fill" '
                                    f'style="width:{pct:.1f}%;background:{color}"></div></div>',
                                    unsafe_allow_html=True,
                                )
                        else:
                            st.info("没有状态统计。")

                    with col_b:
                        st.markdown("**各维度平均分**")
                        for dlabel, total in dimension_sums.items():
                            st.markdown(
                                _bar_row(dlabel, total / dimension_n[dlabel], color="#0e7490"),
                                unsafe_allow_html=True,
                            )
                        if not dimension_sums:
                            st.info("没有可用的维度分数（可能全部降级）。")

                    if overall_values:
                        st.metric(
                            "样本平均综合分",
                            f"{sum(overall_values) / len(overall_values):.2f}",
                            help=f"基于 {len(overall_values)} 条有评分的样本",
                        )

                    st.subheader("逐样本结果")
                    st.dataframe(
                        [
                            {
                                "样本": item.get("sample_id"),
                                "综合分": _score_text(item.get("evaluation", {}).get("overall_score")),
                                "降级": "是" if item.get("degraded") else "否",
                                "不稳定": "是" if item.get("unstable") else "否",
                                "原因": "；".join(
                                    list(item.get("degraded_reasons") or [])
                                    + (["多轮对齐结果不一致"] if item.get("unstable") else [])
                                ),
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
