import json

from .llm_client import request_json


SYSTEM_PROMPT = (
    "你负责比较原文主张与译文主张，不判断原文真假。"
    "为主张做一对一对齐，允许一侧没有对应项。status 只能是 preserved、partial、omitted、"
    "added、contradicted、tone_shift、needs_review。"
    "每个对齐项返回 source_id、target_id、status、confidence、detail_score、tone_score、reason。"
    "confidence、detail_score、tone_score 为 0 到 1 的数字；没有证据时评分为 null。"
    "同时返回 traceability_score（0 到 1 或 null）和 traceability_reason，评估来源归属及引用线索"
    "是否从原文保留到译文。仅返回 JSON 对象，格式为 {alignments:[...],traceability_score:...,traceability_reason:...}。"
)

VALID_STATUSES = {
    "preserved",
    "partial",
    "omitted",
    "added",
    "contradicted",
    "tone_shift",
    "needs_review",
}


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return max(0.0, min(1.0, float(value)))


def _fallback(source_claims, target_claims):
    rows = []
    count = max(len(source_claims), len(target_claims))
    for index in range(count):
        source = source_claims[index] if index < len(source_claims) else None
        target = target_claims[index] if index < len(target_claims) else None
        rows.append(
            {
                "source_id": source["id"] if source else None,
                "target_id": target["id"] if target else None,
                "status": "needs_review",
                "confidence": 0.0,
                "detail_score": None,
                "tone_score": None,
                "reason": "未获得模型语义判断；此处仅按文本顺序配对，需人工复核。",
                "method": "heuristic",
            }
        )
    return {
        "alignments": rows,
        "traceability_score": None,
        "traceability_reason": "未获得模型评估。",
        "method": "heuristic",
    }


def align_claims(source_claims, target_claims):
    """Align two claim lists and preserve uncertainty when model analysis is unavailable."""
    if not source_claims and not target_claims:
        return _fallback([], [])

    source_ids = {claim["id"] for claim in source_claims}
    target_ids = {claim["id"] for claim in target_claims}
    payload = {
        "source_claims": source_claims,
        "target_claims": target_claims,
    }

    try:
        result = request_json(
            SYSTEM_PROMPT,
            "比较以下两组主张。确保所有主张都被对齐或标记为单侧项，不要推测缺失内容。\n\n"
            + json.dumps(payload, ensure_ascii=False),
        )
    except Exception:
        result = None

    if not isinstance(result, dict) or not isinstance(result.get("alignments"), list):
        return _fallback(source_claims, target_claims)

    alignments = []
    used_source = set()
    used_target = set()
    for item in result["alignments"]:
        if not isinstance(item, dict):
            continue
        source_id = item.get("source_id")
        target_id = item.get("target_id")
        if source_id not in source_ids:
            source_id = None
        if target_id not in target_ids:
            target_id = None
        if source_id is None and target_id is None:
            continue
        if source_id in used_source or target_id in used_target:
            continue

        status = str(item.get("status", "needs_review")).strip().lower()
        if status not in VALID_STATUSES:
            status = "needs_review"
        alignments.append(
            {
                "source_id": source_id,
                "target_id": target_id,
                "status": status,
                "confidence": _number(item.get("confidence")),
                "detail_score": _number(item.get("detail_score")),
                "tone_score": _number(item.get("tone_score")),
                "reason": str(item.get("reason", "")).strip(),
                "method": "llm",
            }
        )
        if source_id:
            used_source.add(source_id)
        if target_id:
            used_target.add(target_id)

    for claim in source_claims:
        if claim["id"] not in used_source:
            alignments.append(
                {
                    "source_id": claim["id"],
                    "target_id": None,
                    "status": "omitted",
                    "confidence": None,
                    "detail_score": 0.0,
                    "tone_score": None,
                    "reason": "模型未返回该原文主张的对应项。",
                    "method": "llm",
                }
            )
    for claim in target_claims:
        if claim["id"] not in used_target:
            alignments.append(
                {
                    "source_id": None,
                    "target_id": claim["id"],
                    "status": "added",
                    "confidence": None,
                    "detail_score": None,
                    "tone_score": None,
                    "reason": "模型未找到对应的原文主张。",
                    "method": "llm",
                }
            )

    return {
        "alignments": alignments,
        "traceability_score": _number(result.get("traceability_score")),
        "traceability_reason": str(result.get("traceability_reason", "")).strip(),
        "method": "llm",
    }
