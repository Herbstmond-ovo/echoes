"""四维偏差评估模块。

基于对齐结果计算译文相对原文的信息保留评分。分数只反映信息保留程度，
不评价原文真假或译文语言质量。
"""

from __future__ import annotations

from collections import Counter
from typing import Optional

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

NOTE = "本评分衡量两段文本间的信息保真度，不验证原文主张的真实性。"

_CLAIM_STATUS_SCORES = {
    "preserved": 1.0,
    "partial": 0.5,
    "tone_shift": 0.75,
    "omitted": 0.0,
    "contradicted": 0.0,
}

_DETAIL_STATUS_DEFAULTS = {
    "preserved": 1.0,
    "partial": 0.5,
    "tone_shift": 1.0,
    "contradicted": 0.0,
    "omitted": 0.0,
}


def _number(value) -> Optional[float]:
    """把评分规范为 0-1 浮点数；bool、非数值或无法解析时返回 None。"""
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number:  # NaN
        return None
    return max(0.0, min(1.0, number))


def _average(values: list[Optional[float]]) -> Optional[float]:
    """对非 None 值求平均；全部为 None 时返回 None（未评估）。"""
    scored = [value for value in values if value is not None]
    if not scored:
        return None
    return sum(scored) / len(scored)


def _source_side(item) -> bool:
    if not isinstance(item, dict):
        return False
    source_id = item.get("source_id")
    return source_id is not None and str(source_id).strip() != ""


def _status(item) -> str:
    if not isinstance(item, dict):
        return ""
    return str(item.get("status") or "").strip().lower()


def evaluate(
    source_claims: list[dict],
    target_claims: list[dict],
    alignments: list[dict],
    traceability_score: Optional[float] = None,
    traceability_reason: str = "",
    source_metadata: Optional[dict] = None,
) -> dict:
    """按四个维度评估对齐结果，返回 evaluation 字典。

    评分规则（见 docs/evaluation_criteria.md）：
    - claim_preservation（35%）：每个有明确判断的原文侧对齐项按状态赋值
      （preserved=1、partial=0.5、tone_shift=0.75、omitted/contradicted=0），
      needs_review 不参与平均；维度分 = 平均值 * 100（0-100）。
    - detail_consistency（30%）：优先用对齐项的 detail_score；模型未给分时
      按状态取默认值；仅对原文侧对齐项求平均。
    - stance_tone（20%）：用对齐项的 tone_score 对原文侧可评分项取平均；
      tone_shift 且无分值计 0，其余缺分值保持未评估。
    - traceability（15%）：直接采用 traceability_score * 100；无评分则未评估。
    - 缺失维度从分子和权重总和中同时排除，其余维度按剩余权重归一化；
      overall_score = 加权平均（0-100），evaluated_weight = 参与评估的权重和。
    - 所有维度都无证据时 overall_score 为 None（未评估），不以 0 分代替。
    - source_metadata 目前仅为兼容调用方保留，不参与评分计算。

    返回结构严格与 data/mock_result.json 的 evaluation 一致，不增加必填字段：
    {
      "overall_score": float | None,
      "evaluated_weight": float,
      "dimensions": {
        "<key>": {"label": str, "weight": float, "score": float | None}
        （key 为 claim_preservation / detail_consistency / stance_tone / traceability）
      },
      "counts": {<status>: int},   # 各对齐状态计数（仅出现过的状态）
      "note": str,                  # 面向读者的说明/免责声明
    }
    """
    items = alignments if isinstance(alignments, list) else []
    source_items = [item for item in items if _source_side(item)]

    claim_values: list[Optional[float]] = []
    detail_values: list[Optional[float]] = []
    tone_values: list[Optional[float]] = []
    for item in source_items:
        status = _status(item)

        claim_values.append(_CLAIM_STATUS_SCORES.get(status))

        detail_value = _number(item.get("detail_score"))
        if detail_value is None:
            detail_value = _DETAIL_STATUS_DEFAULTS.get(status)
        detail_values.append(detail_value)

        tone_value = _number(item.get("tone_score"))
        if tone_value is None and status == "tone_shift":
            tone_value = 0.0
        tone_values.append(tone_value)

    def _scale(values: list[Optional[float]]) -> Optional[float]:
        average = _average(values)
        return None if average is None else round(average * 100, 1)

    traceability = _number(traceability_score)
    scores = {
        "claim_preservation": _scale(claim_values),
        "detail_consistency": _scale(detail_values),
        "stance_tone": _scale(tone_values),
        "traceability": None if traceability is None else round(traceability * 100, 1),
    }

    dimensions = {
        key: {"label": LABELS[key], "weight": WEIGHTS[key], "score": scores[key]}
        for key in WEIGHTS
    }

    available = [
        (scores[key] / 100.0, WEIGHTS[key]) for key in WEIGHTS if scores[key] is not None
    ]
    if available:
        total_weight = sum(weight for _, weight in available)
        overall_score = round(sum(score * weight for score, weight in available) / total_weight * 100, 2)
        evaluated_weight = round(total_weight, 4)
    else:
        overall_score = None
        evaluated_weight = 0.0

    counts = Counter()
    for item in items:
        status = _status(item)
        if status:
            counts[status] += 1

    return {
        "overall_score": overall_score,
        "evaluated_weight": evaluated_weight,
        "dimensions": dimensions,
        "counts": dict(counts),
        "note": NOTE,
    }
