"""跨语言主张对齐模块。

比较 source_claims（原文主张）与 target_claims（译文主张），为每对主张
给出对齐状态与 0-1 的细节/语气评分。本模块只判断译文相对原文的信息保留
情况，不判断原文主张本身的真假。

对齐优先由模型完成；模型不可用或输出不可解析时回退为按文本顺序配对，
并把全部配对标记为 needs_review，不推断遗漏或一致。

自动评分的前提是两侧主张都由模型抽取（method == "llm"）。只要任一侧
是启发式分句，本模块就不调用对齐模型，直接返回 needs_review，并把降级
原因写入 degraded_reasons，供报告展示。

稳定性约定
----------
- 发给模型的 claim 顺序、ID 和 JSON 序列化顺序固定。
- 返回结果按 source_id/target_id 排序，不依赖模型输出顺序。
- 可配置多轮对齐（ALIGNMENT_RUNS，默认 2）；多轮状态或分数不一致时
  标记 unstable，并把可比较的结果聚合为多数状态/中位数分数。
- 模型漏返回、非法 ID、配对与 status 不一致、覆盖率不完整都会触发降级，
  不允许把“模型没返回”直接伪装成 omitted/added 自动评分。
"""

from __future__ import annotations

import json
from typing import Optional, TypedDict

from .llm_client import LLMError, complete_json

ALIGNMENT_STATUSES = (
    "preserved",
    "partial",
    "omitted",
    "added",
    "contradicted",
    "tone_shift",
    "needs_review",
)

COVERAGE_METHOD = "coverage"

# status 与配对必须一致：这些状态要求两侧都有 id。
_BILATERAL_STATUSES = {"preserved", "partial", "contradicted", "tone_shift"}


class AlignmentItem(TypedDict):
    """单条对齐结果。

    - source_id / target_id: 主张 id；单侧项（omitted/added）对应一侧为 None。
    - status: ALIGNMENT_STATUSES 之一。
    - confidence: 模型对该对齐判断的置信度（0-1），无模型证据时为 None。
    - detail_score / tone_score: 细节一致度与语气一致度（0-1），无证据时为 None。
    - reason: 面向人工复核的中文解释。
    - method: 产生该项的方法（"llm" / "heuristic" / "coverage"）。
    """

    source_id: Optional[str]
    target_id: Optional[str]
    status: str
    confidence: Optional[float]
    detail_score: Optional[float]
    tone_score: Optional[float]
    reason: str
    method: str


class AlignmentResult(TypedDict):
    """align_claims 的返回值。

    - alignments: AlignmentItem 列表，覆盖全部原文主张与译文主张（允许单侧）。
    - traceability_score: 来源归属/引用线索保留情况的总体评分（0-1），无证据为 None。
    - traceability_reason: 可追溯性判断的中文解释。
    - method: 整体对齐所用方法（"llm" 或 "heuristic"）。
    - degraded: 是否因抽取/对齐失败而整篇退回待复核。
    - degraded_reasons: 降级原因，报告据此提示读者。
    """

    alignments: list[AlignmentItem]
    traceability_score: Optional[float]
    traceability_reason: str
    method: str
    degraded: bool
    degraded_reasons: list[str]


def _number(value) -> Optional[float]:
    """把模型返回值规范为 0-1 浮点数；bool、非数值或无法解析时返回 None。"""
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number:  # NaN
        return None
    return max(0.0, min(1.0, number))


def _claim_id(claim) -> Optional[str]:
    """取主张字典的 id 并转为非空字符串；无法取得时返回 None。"""
    if not isinstance(claim, dict):
        return None
    claim_id = claim.get("id")
    if claim_id is None:
        return None
    text = str(claim_id).strip()
    return text or None


def _claim_text(claim) -> str:
    if not isinstance(claim, dict):
        return ""
    text = claim.get("text")
    return str(text).strip() if text is not None else ""


def _text(value) -> str:
    return str(value).strip() if value is not None else ""


def _dedupe_reasons(reasons: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for reason in reasons:
        text = _text(reason)
        if text and text not in seen:
            seen.add(text)
            result.append(text)
    return result


def _fallback(
    source_claims: list[dict],
    target_claims: list[dict],
    degraded_reasons: Optional[list[str]] = None,
) -> AlignmentResult:
    """无模型可用或模型输出不可解析时的回退对齐。

    按文本顺序把原文主张与译文主张一一配对，全部标记为 needs_review，
    detail_score/tone_score/traceability_score 均为 None；不推断遗漏或增添。
    """
    reasons = _dedupe_reasons(list(degraded_reasons or []))
    pair_count = max(len(source_claims), len(target_claims))
    alignments: list[AlignmentItem] = []
    for index in range(pair_count):
        source_id = _claim_id(source_claims[index]) if index < len(source_claims) else None
        target_id = _claim_id(target_claims[index]) if index < len(target_claims) else None
        alignments.append(
            {
                "source_id": source_id,
                "target_id": target_id,
                "status": "needs_review",
                "confidence": 0.0,
                "detail_score": None,
                "tone_score": None,
                "reason": "无模型判断，按文本顺序配对，需熟悉两种语言的审核者逐条复核。",
                "method": "heuristic",
            }
        )
    return {
        "alignments": alignments,
        "traceability_score": None,
        "traceability_reason": "无模型判断，来源可追溯性未评估。",
        "method": "heuristic",
        "degraded": bool(reasons),
        "degraded_reasons": reasons,
    }


def _validate(result, source_ids: set[str], target_ids: set[str]) -> Optional[dict]:
    """严格校验并规范化模型返回的对齐结果。

    非法 status、非法 ID、重复使用主张 ID、单侧 status 与配对不一致，
    都会把对应项改为 needs_review 并记录问题；整批没有有效项时返回 None。
    """
    if not isinstance(result, dict):
        return None
    raw_items = result.get("alignments")
    if not isinstance(raw_items, list):
        return None

    alignments: list[AlignmentItem] = []
    issues: list[str] = []
    used_sources: set[str] = set()
    used_targets: set[str] = set()

    for index, raw in enumerate(raw_items, 1):
        if not isinstance(raw, dict):
            issues.append(f"第 {index} 条对齐项不是对象，已丢弃。")
            continue

        raw_status = _text(raw.get("status")).lower()
        status = raw_status if raw_status in ALIGNMENT_STATUSES else "needs_review"
        if raw_status not in ALIGNMENT_STATUSES:
            issues.append(f"第 {index} 条 status 非法，已改为 needs_review。")

        raw_source = _text(raw.get("source_id"))
        source_id = raw_source if raw_source in source_ids else None
        raw_target = _text(raw.get("target_id"))
        target_id = raw_target if raw_target in target_ids else None

        if raw_source and source_id is None:
            issues.append(f"第 {index} 条 source_id 不存在，整条改为 needs_review。")
            status = "needs_review"
        if raw_target and target_id is None:
            issues.append(f"第 {index} 条 target_id 不存在，整条改为 needs_review。")
            status = "needs_review"

        if source_id is None and target_id is None:
            issues.append(f"第 {index} 条没有有效的主张 ID，已丢弃。")
            continue
        if source_id is not None and source_id in used_sources:
            issues.append(f"第 {index} 条重复使用 source_id={source_id}，已丢弃。")
            continue
        if target_id is not None and target_id in used_targets:
            issues.append(f"第 {index} 条重复使用 target_id={target_id}，已丢弃。")
            continue

        if status == "omitted" and target_id is not None:
            issues.append(f"第 {index} 条 status=omitted 却带有 target_id，已改为 needs_review。")
            status = "needs_review"
        elif status == "added" and source_id is not None:
            issues.append(f"第 {index} 条 status=added 却带有 source_id，已改为 needs_review。")
            status = "needs_review"
        elif status in _BILATERAL_STATUSES and (source_id is None or target_id is None):
            issues.append(f"第 {index} 条 status={status} 缺少一侧 ID，已改为 needs_review。")
            status = "needs_review"

        if source_id is not None:
            used_sources.add(source_id)
        if target_id is not None:
            used_targets.add(target_id)

        reason = _text(raw.get("reason"))
        if status == "needs_review" and raw_status != "needs_review":
            reason = (reason + "；" if reason else "") + "模型输出配对或状态不合法，已标记为需复核。"

        alignments.append(
            {
                "source_id": source_id,
                "target_id": target_id,
                "status": status,
                "confidence": _number(raw.get("confidence")),
                "detail_score": _number(raw.get("detail_score")),
                "tone_score": _number(raw.get("tone_score")),
                "reason": reason,
                "method": "llm",
            }
        )

    if not alignments:
        return None

    return {
        "alignments": alignments,
        "traceability_score": _number(result.get("traceability_score")),
        "traceability_reason": _text(result.get("traceability_reason")),
        "method": "llm",
        "issues": _dedupe_reasons(issues),
    }


def _summarize_ids(ids: list[str]) -> str:
    if len(ids) <= 5:
        return "、".join(ids)
    return "、".join(ids[:5]) + f" 等 {len(ids)} 条"


def _complete_coverage(
    alignments: list[AlignmentItem],
    source_claims: list[dict],
    target_claims: list[dict],
) -> tuple[list[AlignmentItem], list[str]]:
    """为模型未返回对应项的主张补 needs_review，并报告覆盖率缺口。

    这里绝不补 omitted/added：模型漏项不等于译文遗漏或增添。补全项使用
    method="coverage"，并触发整篇降级。
    """
    completed = list(alignments)
    covered_sources = {item["source_id"] for item in alignments if item.get("source_id")}
    covered_targets = {item["target_id"] for item in alignments if item.get("target_id")}
    missing_sources: list[str] = []
    missing_targets: list[str] = []

    seen_sources: set[str] = set()
    for claim in source_claims:
        claim_id = _claim_id(claim)
        if claim_id is None or claim_id in covered_sources or claim_id in seen_sources:
            continue
        seen_sources.add(claim_id)
        missing_sources.append(claim_id)
        completed.append(
            {
                "source_id": claim_id,
                "target_id": None,
                "status": "needs_review",
                "confidence": None,
                "detail_score": None,
                "tone_score": None,
                "reason": "模型未返回对应项，覆盖检查标记为需复核，不推断为遗漏。",
                "method": COVERAGE_METHOD,
            }
        )

    seen_targets: set[str] = set()
    for claim in target_claims:
        claim_id = _claim_id(claim)
        if claim_id is None or claim_id in covered_targets or claim_id in seen_targets:
            continue
        seen_targets.add(claim_id)
        missing_targets.append(claim_id)
        completed.append(
            {
                "source_id": None,
                "target_id": claim_id,
                "status": "needs_review",
                "confidence": None,
                "detail_score": None,
                "tone_score": None,
                "reason": "模型未返回对应项，覆盖检查标记为需复核，不推断为增添。",
                "method": COVERAGE_METHOD,
            }
        )

    issues: list[str] = []
    if missing_sources:
        issues.append(
            "对齐覆盖率不完整：模型未返回原文 "
            + _summarize_ids(missing_sources)
            + " 的对齐项，已整篇降级。"
        )
    if missing_targets:
        issues.append(
            "对齐覆盖率不完整：模型未返回译文 "
            + _summarize_ids(missing_targets)
            + " 的对齐项，已整篇降级。"
        )
    return completed, issues


def _degradation_reasons(
    source_claims: list[dict],
    target_claims: list[dict],
    source_text: Optional[str],
    target_text: Optional[str],
) -> list[str]:
    """检查两侧抽取是否全部由模型完成；返回需要降级的原因。"""
    reasons: list[str] = []
    sides = (
        ("原文", source_claims, source_text),
        ("译文", target_claims, target_text),
    )
    for label, claims, text in sides:
        if text is not None and str(text).strip() and not claims:
            reasons.append(f"{label}没有抽取到任何主张，无法自动对齐。")
            continue

        methods = {
            str(claim.get("method") or "unknown").strip().lower()
            for claim in claims
            if isinstance(claim, dict)
        }
        non_llm = sorted(method for method in methods if method != "llm")
        if non_llm:
            reasons.append(
                f"{label}主张抽取 method={','.join(non_llm)}，未全部由模型完成。"
            )
    return reasons


_SYSTEM_PROMPT = """你是跨语言信息对齐助手。比较原文主张与译文主张，判断每条原文主张在译文中的信息保留情况，并给出 0-1 的评分。

只返回一个 JSON 对象，不要输出任何其他文字，结构如下：
{"alignments": [{"source_id": "原文主张 id", "target_id": "译文主张 id", "status": "状态", "confidence": 0-1 或 null, "detail_score": 0-1 或 null, "tone_score": 0-1 或 null, "reason": "中文解释"}], "traceability_score": 0-1 或 null, "traceability_reason": "中文解释"}

规则：
- status 只能取 preserved、partial、omitted、added、contradicted、tone_shift、needs_review 之一。
- 原文主张在译文中没有对应项时，target_id 为 null、status 为 omitted；译文主张在原文中没有支持时，source_id 为 null、status 为 added。
- preserved、partial、contradicted、tone_shift 必须同时给出 source_id 和 target_id。
- omitted 只能用于 source_id 有值、target_id 为 null；added 只能用于 source_id 为 null、target_id 有值。
- confidence、detail_score、tone_score 取值 0 到 1；没有证据时用 null，不要编造分数。
- 每条原文主张和每条译文主张最多使用一次；必须为每条主张给出对齐项，不能漏项。
- traceability_score 描述引述对象、来源归属和引用线索从原文到译文的保留程度。
- 只判断信息保留情况，不判断原文主张本身是否真实。"""


def align_claims(
    source_claims: list[dict],
    target_claims: list[dict],
    *,
    source_text: Optional[str] = None,
    target_text: Optional[str] = None,
) -> AlignmentResult:
    """对齐原文主张与译文主张，返回 AlignmentResult。

    约定（见 docs/evaluation_criteria.md）：
    - status 仅限 ALIGNMENT_STATUSES 中的 7 种：preserved、partial、omitted、
      added、contradicted、tone_shift、needs_review。
    - 允许单侧项：原文主张无对应译文（omitted）、译文主张无原文支持（added），
      对应一侧 id 为 None。
    - 两侧主张必须全部由模型抽取（method == "llm"）才调用对齐模型；否则
      整篇退回 needs_review，并在 degraded_reasons 中说明原因。
    - 无模型可用或模型调用/解析失败时，同样按文本顺序配对并全部标记
      needs_review，评分留 None，不用默认值掩盖不确定性。
    - 不推断遗漏：没有证据时不臆测输入中未显式出现的主张；模型漏返回
      只标记 needs_review 并整篇降级，不补 omitted/added。

    参数为 claim_extractor 输出的主张字典列表（含 id/text/kind/method 字段）。
    """
    source_ids = {claim_id for claim_id in (_claim_id(claim) for claim in source_claims) if claim_id}
    target_ids = {claim_id for claim_id in (_claim_id(claim) for claim in target_claims) if claim_id}

    reasons = _degradation_reasons(source_claims, target_claims, source_text, target_text)
    if reasons:
        return _fallback(source_claims, target_claims, reasons)

    payload = {
        "source_claims": [
            {"id": _claim_id(claim), "text": _claim_text(claim)}
            for claim in source_claims
            if _claim_id(claim) is not None
        ],
        "target_claims": [
            {"id": _claim_id(claim), "text": _claim_text(claim)}
            for claim in target_claims
            if _claim_id(claim) is not None
        ],
    }

    try:
        raw = complete_json(
            _SYSTEM_PROMPT,
            "请对齐以下主张：\n" + json.dumps(payload, ensure_ascii=False),
        )
    except LLMError as exc:
        return _fallback(
            source_claims,
            target_claims,
            [f"对齐模型调用失败：{exc}"],
        )

    validated = _validate(raw, source_ids, target_ids)
    if validated is None:
        return _fallback(
            source_claims,
            target_claims,
            ["对齐模型返回的结果无法解析，或没有任何有效对齐项。"],
        )

    completed, coverage_issues = _complete_coverage(
        validated["alignments"], source_claims, target_claims
    )
    issues = _dedupe_reasons(list(validated.get("issues") or []) + coverage_issues)
    validated["alignments"] = completed
    validated["degraded"] = bool(issues)
    validated["degraded_reasons"] = issues
    validated.pop("issues", None)
    return validated
