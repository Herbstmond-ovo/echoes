"""四维偏差评估模块。

基于对齐结果计算译文相对原文的信息保留评分。分数只反映信息保留程度，
不评价原文真假或译文语言质量。
"""

from __future__ import annotations

from collections import Counter
import re
from typing import Any, Optional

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

_CLAIM_RULE_LABELS = {
    "preserved": "完整保留 = 1.00",
    "partial": "部分保留 = 0.50",
    "tone_shift": "语气变化 = 0.75",
    "omitted": "遗漏 = 0.00",
    "contradicted": "矛盾 = 0.00",
    "needs_review": "需复核（不计入平均）",
    "added": "仅译文增添（不计入原文分母）",
}

_EXCLUDE_REASONS = {
    "claim_preservation": "所有原文侧对齐项均为需复核或无可评分项",
    "detail_consistency": "没有可评分的原文侧细节证据",
    "stance_tone": "原文为中性陈述或缺乏可比较的立场/语气证据",
    "traceability": "原文未包含明确的引述对象或引用线索，或模型未给分",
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


def _text(value) -> str:
    return str(value).strip() if value is not None else ""


def resolve_weights(weights: Optional[dict[str, float]] = None) -> dict[str, float]:
    """规范化四维权重；支持自定义比例并自动归一化到总和 1.0。"""
    if not isinstance(weights, dict):
        return dict(WEIGHTS)

    parsed: dict[str, float] = {}
    for key, default_val in WEIGHTS.items():
        raw = weights.get(key, default_val)
        if isinstance(raw, bool):
            parsed[key] = default_val
            continue
        try:
            num = float(raw)
        except (TypeError, ValueError):
            num = default_val
        if num != num or num < 0:
            num = 0.0
        parsed[key] = num

    total = sum(parsed.values())
    if total <= 0:
        return dict(WEIGHTS)
    return {key: round(val / total, 6) for key, val in parsed.items()}


def _claim_text_map(claims: list[dict]) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for claim in claims or []:
        if not isinstance(claim, dict):
            continue
        claim_id = _text(claim.get("id"))
        if claim_id:
            mapping[claim_id] = _text(claim.get("text"))
    return mapping


def _compute_dimension_ledger(
    source_claims: list[dict],
    target_claims: list[dict],
    alignments: list[dict],
    traceability_score: Optional[float] = None,
) -> dict[str, Any]:
    """计算四维分数与逐条计分明细，保证 evaluate 与评分溯源使用同一套规则。"""
    items = alignments if isinstance(alignments, list) else []
    source_texts = _claim_text_map(source_claims)
    target_texts = _claim_text_map(target_claims)

    claim_values: list[Optional[float]] = []
    detail_values: list[Optional[float]] = []
    tone_values: list[Optional[float]] = []

    claim_entries: list[dict[str, Any]] = []
    detail_entries: list[dict[str, Any]] = []
    tone_entries: list[dict[str, Any]] = []

    for item in items:
        if not isinstance(item, dict):
            continue
        source_id = _text(item.get("source_id")) or None
        target_id = _text(item.get("target_id")) or None
        status = _status(item)
        has_source = _source_side(item)
        base = {
            "source_id": source_id,
            "target_id": target_id,
            "source_text": source_texts.get(source_id or "", "—（仅译文）" if source_id is None else ""),
            "target_text": target_texts.get(target_id or "", "—（仅原文）" if target_id is None else ""),
            "status": status,
            "reason": _text(item.get("reason")),
            "confidence": _number(item.get("confidence")),
        }

        if not has_source:
            claim_entries.append(
                {
                    **base,
                    "included": False,
                    "value": None,
                    "value_source": "excluded",
                    "rule_note": _CLAIM_RULE_LABELS.get(status, "无原文侧主张，不计入原文分母"),
                }
            )
            detail_entries.append(
                {
                    **base,
                    "included": False,
                    "value": None,
                    "value_source": "excluded",
                    "rule_note": "仅译文侧项，不参与原文细节一致度平均",
                }
            )
            tone_entries.append(
                {
                    **base,
                    "included": False,
                    "value": None,
                    "value_source": "excluded",
                    "rule_note": "仅译文侧项，不参与原文语气一致度平均",
                }
            )
            continue

        # 1. 核心主张保留度
        claim_val = _CLAIM_STATUS_SCORES.get(status)
        claim_values.append(claim_val)
        claim_entries.append(
            {
                **base,
                "included": claim_val is not None,
                "value": claim_val,
                "value_source": "status_rule" if claim_val is not None else "excluded",
                "rule_note": _CLAIM_RULE_LABELS.get(status, "未知状态（不计入平均）"),
            }
        )

        # 2. 事实细节一致度
        explicit_detail = _number(item.get("detail_score"))
        if explicit_detail is not None:
            detail_val: Optional[float] = explicit_detail
            detail_source = "model"
            detail_note = f"采用模型 detail_score = {explicit_detail:.2f}"
        else:
            detail_val = _DETAIL_STATUS_DEFAULTS.get(status)
            if detail_val is not None:
                detail_source = "status_default"
                detail_note = f"模型未给分，按状态 {status} 取默认值 {detail_val:.2f}"
            else:
                detail_source = "excluded"
                detail_note = "模型未给分且状态无默认值（不计入平均）"
        detail_values.append(detail_val)
        detail_entries.append(
            {
                **base,
                "included": detail_val is not None,
                "value": detail_val,
                "value_source": detail_source,
                "rule_note": detail_note,
            }
        )

        # 3. 立场与语气一致度
        explicit_tone = _number(item.get("tone_score"))
        if explicit_tone is not None:
            tone_val: Optional[float] = explicit_tone
            tone_source = "model"
            tone_note = f"采用模型 tone_score = {explicit_tone:.2f}"
        elif status == "tone_shift":
            tone_val = 0.0
            tone_source = "tone_shift_default"
            tone_note = "状态为 tone_shift 且模型未给分，按规则计 0.00"
        else:
            tone_val = None
            tone_source = "excluded"
            tone_note = "无明确语气对比证据，保持未评估（不拉低平均分）"
        tone_values.append(tone_val)
        tone_entries.append(
            {
                **base,
                "included": tone_val is not None,
                "value": tone_val,
                "value_source": tone_source,
                "rule_note": tone_note,
            }
        )

    def _avg_and_scale(values: list[Optional[float]]) -> tuple[Optional[float], Optional[float]]:
        avg = _average(values)
        return avg, None if avg is None else round(avg * 100, 1)

    claim_avg, claim_score = _avg_and_scale(claim_values)
    detail_avg, detail_score = _avg_and_scale(detail_values)
    tone_avg, tone_score = _avg_and_scale(tone_values)
    traceability = _number(traceability_score)
    traceability_scaled = None if traceability is None else round(traceability * 100, 1)

    counts = Counter()
    for item in items:
        status = _status(item)
        if status:
            counts[status] += 1

    return {
        "scores": {
            "claim_preservation": claim_score,
            "detail_consistency": detail_score,
            "stance_tone": tone_score,
            "traceability": traceability_scaled,
        },
        "averages": {
            "claim_preservation": claim_avg,
            "detail_consistency": detail_avg,
            "stance_tone": tone_avg,
            "traceability": traceability,
        },
        "entries": {
            "claim_preservation": claim_entries,
            "detail_consistency": detail_entries,
            "stance_tone": tone_entries,
        },
        "counts": dict(counts),
    }


def evaluate(
    source_claims: list[dict],
    target_claims: list[dict],
    alignments: list[dict],
    traceability_score: Optional[float] = None,
    traceability_reason: str = "",
    source_metadata: Optional[dict] = None,
    weights: Optional[dict[str, float]] = None,
) -> dict:
    """按四个维度评估对齐结果，返回 evaluation 字典。

    评分规则（见 docs/evaluation_criteria.md）：
    - claim_preservation（默认 35%）：每个有明确判断的原文侧对齐项按状态赋值
      （preserved=1、partial=0.5、tone_shift=0.75、omitted/contradicted=0），
      needs_review 不参与平均；维度分 = 平均值 * 100（0-100）。
    - detail_consistency（默认 30%）：优先用对齐项的 detail_score；模型未给分时
      按状态取默认值；仅对原文侧对齐项求平均。
    - stance_tone（默认 20%）：用对齐项的 tone_score 对原文侧可评分项取平均；
      tone_shift 且无分值计 0，其余缺分值保持未评估。
    - traceability（默认 15%）：直接采用 traceability_score * 100；无评分则未评估。
    - 缺失维度从分子和权重总和中同时排除，其余维度按剩余权重归一化；
      overall_score = 加权平均（0-100），evaluated_weight = 参与评估的权重和。
    - 所有维度都无证据时 overall_score 为 None（未评估），不以 0 分代替。
    - source_metadata 目前仅为兼容调用方保留，不参与评分计算。
    """
    resolved_weights = resolve_weights(weights)
    ledger = _compute_dimension_ledger(
        source_claims,
        target_claims,
        alignments,
        traceability_score=traceability_score,
    )
    scores = ledger["scores"]

    dimensions = {
        key: {"label": LABELS[key], "weight": resolved_weights[key], "score": scores[key]}
        for key in WEIGHTS
    }

    available = [
        (scores[key] / 100.0, resolved_weights[key]) for key in WEIGHTS if scores[key] is not None
    ]
    if available:
        total_weight = sum(weight for _, weight in available)
        overall_score = round(sum(score * weight for score, weight in available) / total_weight * 100, 2)
        evaluated_weight = round(total_weight, 4)
    else:
        overall_score = None
        evaluated_weight = 0.0

    return {
        "overall_score": overall_score,
        "evaluated_weight": evaluated_weight,
        "dimensions": dimensions,
        "counts": ledger["counts"],
        "note": NOTE,
    }


def locate_claim_span(passage: str, claim_text: str) -> Optional[tuple[int, int]]:
    """在原文或译文中定位主张的连续片段位置；无法直接定位时返回 None。"""
    if not passage or not claim_text:
        return None
    idx = passage.find(claim_text)
    if idx != -1:
        return idx, idx + len(claim_text)

    lower_passage = passage.lower()
    lower_claim = claim_text.lower()
    idx = lower_passage.find(lower_claim)
    if idx != -1:
        return idx, idx + len(claim_text)

    stripped_claim = lower_claim.strip().rstrip("。！？!?.,;；:：\"'”’")
    if len(stripped_claim) >= 3:
        idx = lower_passage.find(stripped_claim)
        if idx != -1:
            return idx, idx + len(stripped_claim)

    # 剥离空白与常见标点后做一次连续子串定位（并映射回原串下标）
    punct_re = re.compile(r"[\s，。！？、；：“”‘’（）()\[\]【】,.!?;:'\"-]+")
    norm_chars: list[str] = []
    index_map: list[int] = []
    for pos, ch in enumerate(passage):
        if not punct_re.match(ch):
            norm_chars.append(ch.lower())
            index_map.append(pos)
    norm_passage = "".join(norm_chars)
    norm_claim = punct_re.sub("", claim_text).lower()
    if len(norm_claim) >= 4:
        norm_idx = norm_passage.find(norm_claim)
        if norm_idx != -1:
            start = index_map[norm_idx]
            end = index_map[norm_idx + len(norm_claim) - 1] + 1
            return start, end
    return None


def _build_multi_run_trace(stability: dict, alignments: list[dict]) -> dict[str, Any]:
    raw_records = stability.get("run_records") if isinstance(stability, dict) else None
    run_records = [rec for rec in (raw_records or []) if isinstance(rec, dict)]
    if not run_records:
        return {"has_runs": False, "runs": [], "rows": []}

    run_nums = [int(rec.get("run", idx + 1)) for idx, rec in enumerate(run_records)]
    pair_lookup: dict[tuple[Optional[str], Optional[str]], dict[int, dict]] = {}
    for idx, rec in enumerate(run_records):
        run_no = int(rec.get("run", idx + 1))
        if not rec.get("ok"):
            continue
        for item in rec.get("alignments") or []:
            if not isinstance(item, dict):
                continue
            key = (_text(item.get("source_id")) or None, _text(item.get("target_id")) or None)
            pair_lookup.setdefault(key, {})[run_no] = item

    rows: list[dict[str, Any]] = []
    for final_item in alignments or []:
        if not isinstance(final_item, dict):
            continue
        key = (_text(final_item.get("source_id")) or None, _text(final_item.get("target_id")) or None)
        per_run = pair_lookup.get(key, {})
        statuses = {
            per_run[r].get("status")
            for r in run_nums
            if r in per_run and per_run[r].get("status") is not None
        }
        details = {
            None if per_run[r].get("detail_score") is None else round(float(per_run[r]["detail_score"]), 4)
            for r in run_nums
            if r in per_run
        }
        tones = {
            None if per_run[r].get("tone_score") is None else round(float(per_run[r]["tone_score"]), 4)
            for r in run_nums
            if r in per_run
        }
        rows.append(
            {
                "source_id": key[0],
                "target_id": key[1],
                "final_status": _status(final_item),
                "final_detail_score": _number(final_item.get("detail_score")),
                "final_tone_score": _number(final_item.get("tone_score")),
                "status_diverged": len(statuses) > 1 or (len(per_run) < len([r for r in run_records if r.get("ok")])),
                "score_diverged": len(details) > 1 or len(tones) > 1,
                "per_run": per_run,
            }
        )

    return {
        "has_runs": True,
        "runs": run_records,
        "rows": rows,
    }


def build_score_trace(result: dict) -> dict[str, Any]:
    """根据完整分析结果重建端到端的评分溯源链。

    覆盖：综合分合成公式与权重重归一化、四维逐条计分明细、
    主张与原文/译文位置映射、以及多轮对齐一致性轨迹。
    """
    result = result if isinstance(result, dict) else {}
    evaluation = result.get("evaluation") if isinstance(result.get("evaluation"), dict) else {}
    alignments = result.get("alignments") if isinstance(result.get("alignments"), list) else []
    source_claims = result.get("source_claims") if isinstance(result.get("source_claims"), list) else []
    target_claims = result.get("target_claims") if isinstance(result.get("target_claims"), list) else []
    degraded = bool(result.get("degraded"))
    degraded_reasons = list(result.get("degraded_reasons") or [])
    stability = result.get("stability") if isinstance(result.get("stability"), dict) else {}
    source_meta = result.get("source") if isinstance(result.get("source"), dict) else {}
    translation_meta = result.get("translation") if isinstance(result.get("translation"), dict) else {}

    dims_eval = evaluation.get("dimensions") if isinstance(evaluation.get("dimensions"), dict) else {}
    weights_from_eval = {
        key: (
            float(dims_eval[key]["weight"])
            if isinstance(dims_eval.get(key), dict)
            and isinstance(dims_eval[key].get("weight"), (int, float))
            else WEIGHTS[key]
        )
        for key in WEIGHTS
    }

    traceability_score = result.get("traceability_score")
    if traceability_score is None and not degraded:
        dim_trace = dims_eval.get("traceability") if isinstance(dims_eval.get("traceability"), dict) else {}
        if isinstance(dim_trace.get("score"), (int, float)):
            traceability_score = float(dim_trace["score"]) / 100.0
    traceability_reason = _text(result.get("traceability_reason"))

    ledger = _compute_dimension_ledger(
        source_claims,
        target_claims,
        alignments,
        traceability_score=traceability_score,
    )

    contributions: list[dict[str, Any]] = []
    included_dims: list[tuple[str, float, float]] = []
    for key in WEIGHTS:
        dim_info = dims_eval.get(key) if isinstance(dims_eval.get(key), dict) else {}
        raw_weight = weights_from_eval[key]
        reported_score = None if degraded else dim_info.get("score")
        if reported_score is None and not degraded:
            reported_score = ledger["scores"][key]
        if isinstance(reported_score, (int, float)) and not isinstance(reported_score, bool):
            included_dims.append((key, float(reported_score), raw_weight))

    total_evaluated_weight = sum(weight for _, _, weight in included_dims)
    raw_weight_sum = sum(weights_from_eval.values())
    formula_terms: list[str] = []

    for key in WEIGHTS:
        dim_info = dims_eval.get(key) if isinstance(dims_eval.get(key), dict) else {}
        label = _text(dim_info.get("label")) or LABELS[key]
        raw_weight = weights_from_eval[key]
        reported_score = None if degraded else dim_info.get("score")
        if reported_score is None and not degraded:
            reported_score = ledger["scores"][key]
        is_included = (
            not degraded
            and isinstance(reported_score, (int, float))
            and not isinstance(reported_score, bool)
            and total_evaluated_weight > 0
        )
        if is_included:
            score_num = float(reported_score)
            effective_weight = raw_weight / total_evaluated_weight
            weighted_points = score_num * effective_weight
            formula_terms.append(f"{score_num:.1f} × {raw_weight:.2f}")
            exclude_reason = ""
        else:
            score_num = None
            effective_weight = 0.0
            weighted_points = 0.0
            exclude_reason = (
                "本次分析已降级退回人工复核，自动评分已置空"
                if degraded
                else _EXCLUDE_REASONS[key]
            )
        contributions.append(
            {
                "key": key,
                "label": label,
                "raw_weight": raw_weight,
                "effective_weight": effective_weight,
                "score": score_num,
                "weighted_points": weighted_points,
                "included": is_included,
                "exclude_reason": exclude_reason,
            }
        )

    overall_score = evaluation.get("overall_score")
    renormalized = bool(included_dims and total_evaluated_weight < raw_weight_sum - 1e-6)
    if degraded:
        formula_text = "因抽取或对齐链路触发安全降级，自动评分已清零置空（未评估），不以 0 分替代。"
    elif overall_score is not None and formula_terms:
        joined = " + ".join(formula_terms)
        suffix = "（缺失维度已从分子与分母同步剔除并重归一化）" if renormalized else ""
        formula_text = f"（{joined}）÷ {total_evaluated_weight:.2f} = {float(overall_score):.2f}{suffix}"
    else:
        formula_text = "四个维度均无可用评估证据，综合分保持「未评估」。"

    # 构建主张与原文/译文片段定位索引
    source_passage = _text(source_meta.get("text"))
    target_passage = _text(translation_meta.get("text"))
    alignment_by_source = {
        _text(item.get("source_id")): item
        for item in alignments
        if isinstance(item, dict) and _text(item.get("source_id"))
    }
    alignment_by_target = {
        _text(item.get("target_id")): item
        for item in alignments
        if isinstance(item, dict) and _text(item.get("target_id"))
    }

    def _trace_claims(claims: list[dict], passage: str, align_map: dict[str, dict]) -> list[dict[str, Any]]:
        traced: list[dict[str, Any]] = []
        for claim in claims:
            if not isinstance(claim, dict):
                continue
            cid = _text(claim.get("id"))
            ctext = _text(claim.get("text"))
            span = locate_claim_span(passage, ctext)
            linked = align_map.get(cid)
            traced.append(
                {
                    "id": cid,
                    "text": ctext,
                    "kind": claim.get("kind"),
                    "method": claim.get("method") or "unknown",
                    "subject": claim.get("subject"),
                    "predicate": claim.get("predicate"),
                    "object": claim.get("object"),
                    "qualifiers": list(claim.get("qualifiers") or []),
                    "span": span,
                    "alignment_status": _status(linked) if linked else None,
                    "paired_id": (
                        _text(linked.get("target_id")) if cid.startswith("S") else _text(linked.get("source_id"))
                    )
                    if linked
                    else "",
                }
            )
        return traced

    source_traced = _trace_claims(source_claims, source_passage, alignment_by_source)
    target_traced = _trace_claims(target_claims, target_passage, alignment_by_target)

    dim_rule_summaries = {
        "claim_preservation": "原文侧有效对齐项按状态赋分（preserved=1.0, tone_shift=0.75, partial=0.5, omitted/contradicted=0.0），needs_review 与仅译文 added 项不参与平均。",
        "detail_consistency": "优先采用对齐模型给出的 detail_score (0–1)；缺失时按状态默认值回退（preserved/tone_shift=1.0, partial=0.5, contradicted/omitted=0.0），仅对原文侧有分值项求平均。",
        "stance_tone": "采用对齐模型给出的 tone_score (0–1)；tone_shift 且缺失分值时计 0.0；其余缺失分值保持未评估并排除出平均。",
        "traceability": "直接采用对齐器评估的引述对象、来源归属与引用线索保留度 (0–1) × 100；原文无明确引述线索时保持未评估。",
    }

    return {
        "overall": {
            "overall_score": overall_score,
            "evaluated_weight": evaluation.get("evaluated_weight", 0.0),
            "raw_weight_sum": round(raw_weight_sum, 4),
            "renormalized": renormalized,
            "degraded": degraded,
            "degraded_reasons": degraded_reasons,
            "formula_text": formula_text,
            "contributions": contributions,
        },
        "dimensions": {
            "claim_preservation": {
                "label": LABELS["claim_preservation"],
                "rule_summary": dim_rule_summaries["claim_preservation"],
                "score": None if degraded else ledger["scores"]["claim_preservation"],
                "raw_average": ledger["averages"]["claim_preservation"],
                "included_count": sum(1 for e in ledger["entries"]["claim_preservation"] if e["included"]),
                "excluded_count": sum(1 for e in ledger["entries"]["claim_preservation"] if not e["included"]),
                "items": ledger["entries"]["claim_preservation"],
            },
            "detail_consistency": {
                "label": LABELS["detail_consistency"],
                "rule_summary": dim_rule_summaries["detail_consistency"],
                "score": None if degraded else ledger["scores"]["detail_consistency"],
                "raw_average": ledger["averages"]["detail_consistency"],
                "included_count": sum(1 for e in ledger["entries"]["detail_consistency"] if e["included"]),
                "excluded_count": sum(1 for e in ledger["entries"]["detail_consistency"] if not e["included"]),
                "items": ledger["entries"]["detail_consistency"],
            },
            "stance_tone": {
                "label": LABELS["stance_tone"],
                "rule_summary": dim_rule_summaries["stance_tone"],
                "score": None if degraded else ledger["scores"]["stance_tone"],
                "raw_average": ledger["averages"]["stance_tone"],
                "included_count": sum(1 for e in ledger["entries"]["stance_tone"] if e["included"]),
                "excluded_count": sum(1 for e in ledger["entries"]["stance_tone"] if not e["included"]),
                "items": ledger["entries"]["stance_tone"],
            },
            "traceability": {
                "label": LABELS["traceability"],
                "rule_summary": dim_rule_summaries["traceability"],
                "score": None if degraded else (
                    dims_eval.get("traceability", {}).get("score")
                    if isinstance(dims_eval.get("traceability"), dict)
                    else ledger["scores"]["traceability"]
                ),
                "raw_score": _number(traceability_score),
                "reason": traceability_reason,
                "source_metadata": {
                    "title": source_meta.get("title"),
                    "url": source_meta.get("url"),
                },
                "source_attribution_claims": [
                    c for c in source_traced if c.get("kind") == "attribution"
                ],
                "target_attribution_claims": [
                    c for c in target_traced if c.get("kind") == "attribution"
                ],
            },
        },
        "claims": {
            "source": source_traced,
            "target": target_traced,
            "source_text": source_passage,
            "target_text": target_passage,
        },
        "multi_run": _build_multi_run_trace(stability, alignments),
        "run_config": result.get("run_config") or {},
    }
