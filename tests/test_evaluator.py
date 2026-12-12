"""evaluator 的核心规则测试：不联网，不依赖标注文件。"""

from __future__ import annotations

import pytest

from src.evaluator import WEIGHTS, evaluate


def _item(
    status: str,
    *,
    source_id="S1",
    target_id="T1",
    confidence=0.9,
    detail=None,
    tone=None,
):
    return {
        "source_id": source_id,
        "target_id": target_id,
        "status": status,
        "confidence": confidence,
        "detail_score": detail,
        "tone_score": tone,
        "reason": "测试",
        "method": "llm",
    }


def test_all_dimensions_present():
    result = evaluate(
        [{"id": "S1", "text": "原文"}],
        [{"id": "T1", "text": "译文"}],
        [_item("preserved", detail=1.0, tone=1.0)],
        traceability_score=1.0,
    )

    assert result["overall_score"] == 100.0
    assert result["evaluated_weight"] == 1.0
    assert {key: value["score"] for key, value in result["dimensions"].items()} == {
        "claim_preservation": 100.0,
        "detail_consistency": 100.0,
        "stance_tone": 100.0,
        "traceability": 100.0,
    }


def test_missing_traceability_renormalizes_weights():
    result = evaluate(
        [{"id": "S1", "text": "原文"}],
        [{"id": "T1", "text": "译文"}],
        [_item("preserved", detail=1.0, tone=1.0)],
        traceability_score=None,
    )

    assert result["overall_score"] == 100.0
    assert result["evaluated_weight"] == pytest.approx(0.85)
    assert result["dimensions"]["traceability"]["score"] is None


def test_all_none_stays_unassessed():
    result = evaluate(
        [{"id": "S1", "text": "原文"}],
        [{"id": "T1", "text": "译文"}],
        [_item("needs_review", confidence=0.0)],
        traceability_score=None,
    )

    assert result["overall_score"] is None
    assert result["evaluated_weight"] == 0.0
    assert all(item["score"] is None for item in result["dimensions"].values())


def test_needs_review_is_not_averaged():
    result = evaluate(
        [{"id": "S1", "text": "原文1"}, {"id": "S2", "text": "原文2"}],
        [{"id": "T1", "text": "译文1"}, {"id": "T2", "text": "译文2"}],
        [
            _item("preserved", source_id="S1", target_id="T1", detail=1.0, tone=1.0),
            _item("needs_review", source_id="S2", target_id="T2", confidence=0.0),
        ],
        traceability_score=1.0,
    )

    assert result["dimensions"]["claim_preservation"]["score"] == 100.0
    assert result["dimensions"]["detail_consistency"]["score"] == 100.0
    assert result["dimensions"]["stance_tone"]["score"] == 100.0
    assert result["counts"] == {"preserved": 1, "needs_review": 1}


def test_contradicted_and_omitted_score_zero():
    result = evaluate(
        [{"id": "S1", "text": "原文1"}, {"id": "S2", "text": "原文2"}],
        [{"id": "T1", "text": "译文1"}],
        [
            _item("contradicted", source_id="S1", target_id="T1"),
            _item("omitted", source_id="S2", target_id=None),
        ],
        traceability_score=None,
    )

    assert result["dimensions"]["claim_preservation"]["score"] == 0.0
    assert result["dimensions"]["detail_consistency"]["score"] == 0.0
    assert result["overall_score"] == 0.0
    assert result["evaluated_weight"] == pytest.approx(0.65)


def test_added_claim_does_not_change_preservation():
    result = evaluate(
        [{"id": "S1", "text": "原文"}],
        [{"id": "T1", "text": "译文"}, {"id": "T2", "text": "译文新增"}],
        [
            _item("preserved", source_id="S1", target_id="T1", detail=1.0, tone=1.0),
            _item("added", source_id=None, target_id="T2", confidence=0.8),
        ],
        traceability_score=1.0,
    )

    assert result["dimensions"]["claim_preservation"]["score"] == 100.0
    assert result["overall_score"] == 100.0
    assert result["counts"] == {"preserved": 1, "added": 1}


def test_tone_shift_without_score_counts_zero_for_tone():
    result = evaluate(
        [{"id": "S1", "text": "原文"}],
        [{"id": "T1", "text": "译文"}],
        [_item("tone_shift")],
        traceability_score=None,
    )

    assert result["dimensions"]["claim_preservation"]["score"] == 75.0
    assert result["dimensions"]["detail_consistency"]["score"] == 100.0
    assert result["dimensions"]["stance_tone"]["score"] == 0.0
    assert result["overall_score"] == pytest.approx(
        round((75 * WEIGHTS["claim_preservation"] + 100 * WEIGHTS["detail_consistency"]) / 0.85, 2)
    )
