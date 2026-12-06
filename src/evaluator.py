WEIGHTS = {
    "claim_preservation": 0.35,
    "detail_consistency": 0.30,
    "stance_tone": 0.20,
    "traceability": 0.15,
}

LABELS = {
    "claim_preservation": "核心主张保留度",
    "detail_consistency": "事实细节一致度",
    "stance_tone": "立场与语气一致度",
    "traceability": "来源与证据可追溯性",
}

CORE_VALUES = {
    "preserved": 1.0,
    "partial": 0.5,
    "tone_shift": 0.75,
    "contradicted": 0.0,
    "omitted": 0.0,
}

DETAIL_VALUES = {
    "preserved": 1.0,
    "partial": 0.5,
    "tone_shift": 1.0,
    "contradicted": 0.0,
    "omitted": 0.0,
}


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return max(0.0, min(1.0, float(value)))


def _average(values):
    usable = [value for value in values if value is not None]
    if not usable:
        return None
    return sum(usable) / len(usable)


def _dimension(key, score, evidence):
    return {
        "key": key,
        "label": LABELS[key],
        "weight": WEIGHTS[key],
        "score": None if score is None else round(score * 100, 1),
        "evidence": evidence,
    }


def evaluate(
    source_claims,
    target_claims,
    alignments,
    traceability_score=None,
    traceability_reason="",
    source_metadata=None,
):
    """Score available evidence on four 0..100 dimensions; unknown evidence stays unscored."""
    source_rows = [row for row in alignments if row.get("source_id")]
    core_values = []
    detail_values = []
    tone_values = []

    for row in source_rows:
        status = row.get("status", "needs_review")
        if status in CORE_VALUES:
            core_values.append(CORE_VALUES[status])
        else:
            core_values.append(None)

        detail_score = _number(row.get("detail_score"))
        if detail_score is None and status in DETAIL_VALUES:
            detail_score = DETAIL_VALUES[status]
        detail_values.append(detail_score)

        tone_score = _number(row.get("tone_score"))
        if tone_score is None and status == "tone_shift":
            tone_score = 0.0
        tone_values.append(tone_score)

    trace_value = _number(traceability_score)
    dimensions = {
        "claim_preservation": _dimension(
            "claim_preservation",
            _average(core_values),
            "按原文主张统计：保留计 1，部分保留计 0.5，语气变化计 0.75；遗漏或矛盾计 0。需复核项不计入。",
        ),
        "detail_consistency": _dimension(
            "detail_consistency",
            _average(detail_values),
            "基于模型返回的细节评分；模型未给分时，仅使用明确的保留、部分保留、遗漏或矛盾标签。",
        ),
        "stance_tone": _dimension(
            "stance_tone",
            _average(tone_values),
            "使用模型对立场与语气一致性的评分；没有证据的对齐项不计入。",
        ),
        "traceability": _dimension(
            "traceability",
            trace_value,
            traceability_reason.strip()
            or "没有可用的来源归属保留评估。",
        ),
    }

    available = [
        (dimension["score"] / 100, dimension["weight"])
        for dimension in dimensions.values()
        if dimension["score"] is not None
    ]
    weight_sum = sum(weight for _, weight in available)
    overall = (
        sum(score * weight for score, weight in available) / weight_sum
        if weight_sum
        else None
    )

    counts = {}
    for row in alignments:
        status = row.get("status", "needs_review")
        counts[status] = counts.get(status, 0) + 1

    return {
        "overall_score": None if overall is None else round(overall * 100, 2),
        "evaluated_weight": round(weight_sum, 4),
        "dimensions": dimensions,
        "counts": counts,
        "source_claim_count": len(source_claims),
        "target_claim_count": len(target_claims),
        "metadata_provided": bool(
            source_metadata
            and any(str(value).strip() for value in source_metadata.values())
        ),
        "notice": "本评分衡量两段文本间的信息保真度，不验证原文主张的真实性。",
    }
