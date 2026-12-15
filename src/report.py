"""Markdown 评估报告生成模块。

把 evaluate 的评估结果与 align_claims 的对齐明细渲染为人类可读的
Markdown 报告，供 app.py 展示与导出。

报告只陈述"译文相对原文保留了什么/丢失了什么"，不对原文主张真假下结论。
降级原因会单独列出，避免把 needs_review 或启发式结果误读成自动评分。
"""

from __future__ import annotations

import html
from typing import Optional

STATUS_LABELS = {
    "preserved": "保留",
    "partial": "部分保留",
    "omitted": "遗漏",
    "added": "增添",
    "contradicted": "矛盾",
    "tone_shift": "语气变化",
    "needs_review": "需复核",
}


def _text(value) -> str:
    return str(value).strip() if value is not None else ""


def _cell(value) -> str:
    text = html.escape(_text(value) or "—", quote=False)
    return text.replace("|", "\\|").replace("\n", " ").replace("\r", " ")


def _claim_texts(claims: list[dict]) -> dict[str, str]:
    texts: dict[str, str] = {}
    for claim in claims or []:
        if not isinstance(claim, dict):
            continue
        claim_id = _text(claim.get("id"))
        if claim_id:
            texts[claim_id] = _text(claim.get("text"))
    return texts


def _score(value, digits: int = 1) -> str:
    if value is None:
        return "未评估"
    try:
        return f"{float(value):.{digits}f}"
    except (TypeError, ValueError):
        return "未评估"


def _optional(value, digits: int = 2) -> str:
    if value is None:
        return "—"
    try:
        return f"{float(value):.{digits}f}"
    except (TypeError, ValueError):
        return "—"


def _side(claim_id: Optional[str], text: str, missing_label: str) -> str:
    if claim_id is None:
        return f"—（{missing_label}）"
    return text or "—（主张文本缺失）"


def generate_report(
    evaluation: dict,
    alignments: list[dict],
    source_claims: list[dict],
    target_claims: list[dict],
    source_metadata: Optional[dict] = None,
    degraded_reasons: Optional[list[str]] = None,
    alignment_method: Optional[str] = None,
    unstable: bool = False,
    stability: Optional[dict] = None,
    traceability_reason: str = "",
) -> str:
    """生成 Markdown 评估报告，返回完整报告文本。

    报告结构（自上而下）：
    1. 综合分：overall_score 与 evaluated_weight；overall_score 为 None 时
       显示"未评估"而非 0 分，并说明原因。
    2. 维度表：四个维度的中文标签、权重、得分（0-100 或"未评估"）。
    3. 对齐表：逐条列出对齐项——原文主张文本、译文主张文本、状态中文标签、
       detail/tone 评分与 reason；单侧项缺失的一边显示占位符。
    4. 人工复核提示：汇总 needs_review 项、低置信度项和降级原因，提醒结论需
       双语审核者逐条核对；附上 counts 统计与 note。
    """
    evaluation = evaluation if isinstance(evaluation, dict) else {}
    alignments = alignments if isinstance(alignments, list) else []
    source_texts = _claim_texts(source_claims)
    target_texts = _claim_texts(target_claims)
    reasons = [str(reason).strip() for reason in (degraded_reasons or []) if str(reason).strip()]
    stability = stability if isinstance(stability, dict) else {}

    lines: list[str] = ["# 跨语言信息保真度评估报告", ""]

    metadata = source_metadata if isinstance(source_metadata, dict) else {}
    title = _text(metadata.get("title"))
    url = _text(metadata.get("url"))
    if title:
        lines.append(f"- 原文标题：{title}")
    if url:
        lines.append(f"- 原文链接：{url}")
    if alignment_method:
        lines.append(f"- 对齐方法：{alignment_method}")
    if lines and lines[-1].startswith("- "):
        lines.append("")

    overall = evaluation.get("overall_score")
    evaluated_weight = evaluation.get("evaluated_weight")
    if overall is None:
        lines.append("**综合分：未评估**（没有足够证据支持自动评分，不以 0 分代替）")
    else:
        weight_text = _score(evaluated_weight, 2)
        try:
            weight_text = f"{float(evaluated_weight) * 100:.0f}%"
        except (TypeError, ValueError):
            pass
        lines.append(f"**综合分：{_score(overall, 2)} / 100**（参与评估权重：{weight_text}）")
    lines.append("")

    lines.extend(["## 维度得分", "", "| 维度 | 权重 | 得分 |", "| --- | ---: | ---: |"])
    dimensions = evaluation.get("dimensions") if isinstance(evaluation.get("dimensions"), dict) else {}
    for key, item in dimensions.items():
        item = item if isinstance(item, dict) else {}
        label = _text(item.get("label")) or key
        weight = item.get("weight")
        lines.append(
            f"| {_cell(label)} | {_score(float(weight) * 100, 0) if isinstance(weight, (int, float)) else '—'}% | "
            f"{_score(item.get('score'))} |"
        )
    if not dimensions:
        lines.append("| — | — | 未评估 |")
    if _text(traceability_reason):
        lines.append("")
        lines.append(f"- 来源可追溯性依据：{_text(traceability_reason)}")
    lines.append("")

    lines.extend(
        [
            "## 对齐明细",
            "",
            "| 原文主张 | 译文主张 | 状态 | 置信度 | 细节 | 语气 | 依据 | 方法 |",
            "| --- | --- | --- | ---: | ---: | ---: | --- | --- |",
        ]
    )
    for item in alignments:
        if not isinstance(item, dict):
            continue
        source_id = _text(item.get("source_id")) or None
        target_id = _text(item.get("target_id")) or None
        status = _text(item.get("status"))
        lines.append(
            "| {source} | {target} | {status} | {confidence} | {detail} | {tone} | {reason} | {method} |".format(
                source=_cell(_side(source_id, source_texts.get(source_id, ""), "仅译文")),
                target=_cell(_side(target_id, target_texts.get(target_id, ""), "仅原文")),
                status=_cell(STATUS_LABELS.get(status, status or "—")),
                confidence=_optional(item.get("confidence")),
                detail=_optional(item.get("detail_score")),
                tone=_optional(item.get("tone_score")),
                reason=_cell(item.get("reason")),
                method=_cell(item.get("method")),
            )
        )
    if not alignments:
        lines.append("| — | — | 无对齐项 | — | — | — | — | — |")
    lines.append("")

    review_items = [item for item in alignments if isinstance(item, dict) and item.get("status") == "needs_review"]
    low_confidence = []
    for item in alignments:
        if not isinstance(item, dict):
            continue
        confidence = item.get("confidence")
        if isinstance(confidence, (int, float)) and confidence < 0.6:
            low_confidence.append(item)

    lines.extend(["## 人工复核提示", ""])
    if review_items:
        lines.append(f"- 有 {len(review_items)} 条对齐项标记为“需复核”，不能直接当作自动结论。")
        for item in review_items:
            source_id = _text(item.get("source_id")) or "—"
            target_id = _text(item.get("target_id")) or "—"
            lines.append(f"  - {source_id} ↔ {target_id}：{_text(item.get('reason')) or '无说明'}")
    else:
        lines.append("- 没有 `needs_review` 项；仍建议抽样人工核对。")
    if low_confidence:
        lines.append(f"- 有 {len(low_confidence)} 条对齐项置信度低于 0.60，建议优先复核。")
    if unstable:
        runs = stability.get("attempted") or stability.get("runs") or "多"
        status_changes = stability.get("status_changes", "?")
        score_changes = stability.get("score_changes", "?")
        lines.append(
            f"- 多轮对齐结果不一致（运行 {runs} 轮，状态变化 {status_changes} 处，"
            f"分数变化 {score_changes} 处）；分数为聚合值，必须逐条复核。"
        )

    counts = evaluation.get("counts")
    if isinstance(counts, dict) and counts:
        count_text = "，".join(
            f"{STATUS_LABELS.get(status, status)} {number}"
            for status, number in counts.items()
        )
        lines.append(f"- 状态统计：{count_text}。")

    note = _text(evaluation.get("note"))
    if note:
        lines.append(f"- 说明：{note}")
    lines.append("")

    if reasons:
        lines.extend(["## 降级提示", ""])
        for reason in reasons:
            lines.append(f"- {reason}")
        lines.extend(
            [
                "",
                "本次结果已整篇退回待复核，不输出自动评分结论；请先修复抽取/对齐链路后重跑。",
                "",
            ]
        )

    lines.extend(
        [
            "## 评估边界",
            "",
            "本报告衡量译文相对原文的信息保真度，不验证原文主张的真实性，也不评价译文语言是否优美。"
            "所有分数都必须与对齐明细和原文证据一起阅读。",
            "",
        ]
    )
    return "\n".join(lines)
