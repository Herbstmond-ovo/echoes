STATUS_LABELS = {
    "preserved": "保留",
    "partial": "部分保留",
    "omitted": "遗漏",
    "added": "增添",
    "contradicted": "矛盾",
    "tone_shift": "语气变化",
    "needs_review": "需复核",
}


def _cell(value):
    return str(value or "").replace("|", "\\|").replace("\n", " ")


def _score(value):
    return "未评估" if value is None else f"{value:.1f} / 100"


def generate_report(
    evaluation,
    alignments,
    source_claims,
    target_claims,
    source_metadata=None,
):
    source_by_id = {claim["id"]: claim["text"] for claim in source_claims}
    target_by_id = {claim["id"]: claim["text"] for claim in target_claims}
    metadata = source_metadata or {}
    lines = [
        "# Echoes 分析报告",
        "",
        evaluation["notice"],
        "",
        f"**综合分：** {_score(evaluation['overall_score'])}",
        "",
        f"**已纳入维度权重：** {evaluation['evaluated_weight'] * 100:.0f}%",
        "",
        "## 评分维度",
        "",
        "| 维度 | 权重 | 得分 | 说明 |",
        "| --- | ---: | ---: | --- |",
    ]
    for dimension in evaluation["dimensions"].values():
        lines.append(
            f"| {dimension['label']} | {dimension['weight'] * 100:.0f}% | "
            f"{_score(dimension['score'])} | {_cell(dimension['evidence'])} |"
        )

    if metadata.get("source_title"):
        lines.extend(["", f"**来源标题：** {_cell(metadata['source_title'])}"])
    if metadata.get("source_url"):
        lines.extend(["", f"**来源链接：** {_cell(metadata['source_url'])}"])

    lines.extend(
        [
            "",
            "## 主张对齐",
            "",
            "| 原文主张 | 译文主张 | 判断 | 置信度 | 理由 |",
            "| --- | --- | --- | ---: | --- |",
        ]
    )
    if not alignments:
        lines.append("| — | — | — | — | 没有可比较的主张。 |")
    for item in alignments:
        status = item.get("status", "needs_review")
        label = STATUS_LABELS.get(status, "需复核")
        confidence = item.get("confidence")
        confidence_text = "—" if confidence is None else f"{confidence:.2f}"
        lines.append(
            f"| {_cell(source_by_id.get(item.get('source_id')))} | "
            f"{_cell(target_by_id.get(item.get('target_id')))} | {label} | "
            f"{confidence_text} | {_cell(item.get('reason'))} |"
        )

    lines.extend(
        [
            "",
            "## 解释",
            "",
            "未评估的维度表示当前没有足够证据，不等同于零分。请根据原文和译文片段人工复核，"
            "尤其留意数字、日期、否定、因果、条件、适用范围、引述对象和来源归属。",
            "",
        ]
    )
    return "\n".join(lines)
