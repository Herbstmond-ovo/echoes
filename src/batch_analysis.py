"""单篇与 CSV 批量分析流水线。

固定流程：主张抽取 → 对齐 → 四维评分 → Markdown 报告。
提取、对齐、评分都通过 llm_client 调用模型；没有密钥或调用失败时按各模块
既定策略降级，并把降级原因写进结果，不伪造自动评分。
"""

from __future__ import annotations

import csv
import logging
from pathlib import Path
from typing import Iterable, Optional

from .alignment import align_claims
from .claim_extractor import extract_pair
from .evaluator import evaluate, resolve_weights
from .llm_client import public_settings
from .report import generate_report

logger = logging.getLogger(__name__)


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
) -> list[dict]:
    """分析 CSV 行；必需列为 source_text 和 translated_text。"""
    results: list[dict] = []
    for index, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            logger.warning("跳过第 %d 行：不是字典", index)
            continue
        source_text = (row.get("source_text") or "").strip()
        translated_text = (row.get("translated_text") or "").strip()
        if not source_text or not translated_text:
            raise ValueError(f"第 {index} 行缺少 source_text 或 translated_text")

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
        result["sample_id"] = (row.get("sample_id") or row.get("id") or f"row{index}")
        results.append(result)
    return results


def analyze_csv(path: str | Path, *, use_llm: bool = True) -> list[dict]:
    """读取 UTF-8/带 BOM 的 CSV 并逐行分析。"""
    csv_path = Path(path)
    if not csv_path.exists():
        raise FileNotFoundError(f"找不到 CSV：{csv_path}")

    with csv_path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        fieldnames = reader.fieldnames or []
        missing = [name for name in ("source_text", "translated_text") if name not in fieldnames]
        if missing:
            raise ValueError(f"CSV 缺少必需列：{', '.join(missing)}")
        return analyze_rows(reader, use_llm=use_llm)
