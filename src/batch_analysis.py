"""单篇与 CSV 批量分析流水线。

固定流程：主张抽取 → 对齐 → 四维评分 → Markdown 报告。
提取、对齐、评分都通过 llm_client 调用模型；没有密钥或调用失败时按各模块
既定策略降级，并把降级原因写进结果，不伪造自动评分。
"""

from __future__ import annotations

import csv
import logging
from pathlib import Path
from typing import Callable, Iterable, Optional

from .alignment import align_claims
from .claim_extractor import extract_pair
from .evaluator import evaluate, resolve_weights
from .llm_client import public_settings
from .report import generate_report

logger = logging.getLogger(__name__)

REQUIRED_COLUMNS = ("source_text", "translated_text")


def _unassessed(evaluation: dict, note: str) -> dict:
    """整篇降级时清空自动评分，只保留状态计数和证据明细。"""
    dimensions = evaluation.get("dimensions")
    if isinstance(dimensions, dict):
        for item in dimensions.values():
            if isinstance(item, dict):
                item["score"] = None
    evaluation["overall_score"] = None
    evaluation["evaluated_weight"] = 0.0
    evaluation["note"] = note
    return evaluation


def _failed_row_result(row: dict, sample_id: object, message: str) -> dict:
    """单行缺失文本或分析异常时的占位结果，保留样本信息并标明失败原因。"""
    source_text = str(row.get("source_text") or "").strip()
    translated_text = str(row.get("translated_text") or "").strip()
    reason = f"该样本处理失败：{message}"
    return {
        "sample_id": sample_id,
        "language_pair": {
            "source": row.get("source_language"),
            "target": row.get("target_language"),
        },
        "source": {
            "title": str(row.get("source_title") or "").strip() or None,
            "url": str(row.get("source_url") or "").strip() or None,
            "text": source_text,
        },
        "translation": {"text": translated_text},
        "source_claims": [],
        "target_claims": [],
        "alignments": [],
        "traceability_score": None,
        "traceability_reason": "",
        "evaluation": {
            "overall_score": None,
            "evaluated_weight": 0.0,
            "dimensions": {},
            "counts": {},
            "note": reason,
        },
        "alignment_method": None,
        "degraded": True,
        "degraded_reasons": [reason],
        "unstable": False,
        "stability": {},
        "run_config": {},
        "report_markdown": "",
        "error": reason,
    }


def analyze_pair(
    source_text: str,
    translated_text: str,
    *,
    source_title: Optional[str] = None,
    source_url: Optional[str] = None,
    source_language: Optional[str] = None,
    target_language: Optional[str] = None,
    use_llm: bool = True,
    weights: Optional[dict[str, float]] = None,
) -> dict:
    """分析一对原文/译文，返回可直接序列化为 JSON 的结果。

    `use_llm=False` 只用于离线测试和演示：抽取会强制走启发式，对齐随之
    整篇退回 needs_review，评分保持未评估。
    """
    source_text = (source_text or "").strip()
    translated_text = (translated_text or "").strip()
    if not source_text or not translated_text:
        raise ValueError("原文和译文都不能为空")

    source_claims, target_claims = extract_pair(
        source_text,
        translated_text,
        source_language=source_language,
        target_language=target_language,
        use_llm=use_llm,
    )
    alignment = align_claims(
        source_claims,
        target_claims,
        source_text=source_text,
        target_text=translated_text,
    )

    metadata = {
        "title": (source_title or "").strip() or None,
        "url": (source_url or "").strip() or None,
    }
    resolved_weights = resolve_weights(weights)
    traceability_score = alignment.get("traceability_score")
    traceability_reason = alignment.get("traceability_reason", "")
    evaluation = evaluate(
        source_claims,
        target_claims,
        alignment["alignments"],
        traceability_score=traceability_score,
        traceability_reason=traceability_reason,
        source_metadata=metadata,
        weights=resolved_weights,
    )
    degraded_reasons = alignment.get("degraded_reasons") or []
    unstable = bool(alignment.get("unstable"))
    stability = alignment.get("stability") or {}
    if alignment.get("degraded"):
        evaluation = _unassessed(
            evaluation,
            "对齐结果不完整或存在非法项，已整篇退回人工复核，不输出自动评分。",
        )
    report = generate_report(
        evaluation,
        alignment["alignments"],
        source_claims,
        target_claims,
        source_metadata=metadata,
        degraded_reasons=degraded_reasons,
        alignment_method=alignment.get("method"),
        unstable=unstable,
        stability=stability,
        traceability_reason=traceability_reason,
    )
    snapshot = public_settings()
    run_config = {
        "use_llm": bool(use_llm),
        "model": snapshot.get("model") if use_llm else None,
        "base_url": (snapshot.get("base_url") or "默认 OpenAI 接口") if use_llm else None,
        "temperature": snapshot.get("temperature") if use_llm else None,
        "max_tokens": snapshot.get("max_tokens") if use_llm else None,
        "alignment_runs": snapshot.get("alignment_runs") if use_llm else None,
        "weights": resolved_weights,
    }

    return {
        "language_pair": {
            "source": source_language,
            "target": target_language,
        },
        "source": {"title": metadata["title"], "url": metadata["url"], "text": source_text},
        "translation": {"text": translated_text},
        "source_claims": source_claims,
        "target_claims": target_claims,
        "alignments": alignment["alignments"],
        "traceability_score": traceability_score,
        "traceability_reason": traceability_reason,
        "evaluation": evaluation,
        "alignment_method": alignment.get("method"),
        "degraded": bool(alignment.get("degraded")),
        "degraded_reasons": degraded_reasons,
        "unstable": unstable,
        "stability": stability,
        "run_config": run_config,
        "report_markdown": report,
    }


def analyze_rows(
    rows: Iterable[dict],
    *,
    use_llm: bool = True,
    weights: Optional[dict[str, float]] = None,
    progress: Optional[Callable[[int, int, dict], None]] = None,
) -> list[dict]:
    """分析 CSV 行；必需列为 source_text 和 translated_text。

    单行缺少文本或分析抛错时，该行记录为带 `error` 字段的失败结果，其余行继续；
    传入 progress 时，每处理完一行回调 progress(已完成数, 总行数, 该行结果)。
    """
    row_list = list(rows)
    total = len(row_list)
    results: list[dict] = []
    for index, row in enumerate(row_list, 1):
        if not isinstance(row, dict):
            logger.warning("跳过第 %d 行：不是字典", index)
            continue
        sample_id = row.get("sample_id") or row.get("id") or f"row{index}"
        source_text = str(row.get("source_text") or "").strip()
        translated_text = str(row.get("translated_text") or "").strip()
        result: dict
        try:
            if not source_text or not translated_text:
                raise ValueError("缺少 source_text 或 translated_text")
            result = analyze_pair(
                source_text,
                translated_text,
                source_title=row.get("source_title"),
                source_url=row.get("source_url"),
                source_language=row.get("source_language"),
                target_language=row.get("target_language"),
                use_llm=use_llm,
                weights=weights,
            )
            result["sample_id"] = sample_id
        except Exception as exc:  # 单行失败不应拖垮整批
            logger.warning("第 %d 行（%s）分析失败：%s", index, sample_id, exc)
            result = _failed_row_result(row, sample_id, str(exc) or exc.__class__.__name__)
        results.append(result)
        if progress is not None:
            progress(index, total, result)
    return results


def analyze_csv(path: str | Path, *, use_llm: bool = True) -> list[dict]:
    """读取 UTF-8/带 BOM 的 CSV 并逐行分析。"""
    csv_path = Path(path)
    if not csv_path.exists():
        raise FileNotFoundError(f"找不到 CSV：{csv_path}")

    with csv_path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        fieldnames = reader.fieldnames or []
        missing = [name for name in REQUIRED_COLUMNS if name not in fieldnames]
        if missing:
            raise ValueError(f"CSV 缺少必需列：{', '.join(missing)}")
        return analyze_rows(reader, use_llm=use_llm)
