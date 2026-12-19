"""evaluator 的核心规则测试：不联网，不依赖标注文件。"""

from __future__ import annotations

import pytest

from src.evaluator import WEIGHTS, build_score_trace, evaluate, locate_claim_span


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


def test_custom_weights_normalize_and_score():
    result = evaluate(
        [{"id": "S1", "text": "原文1"}, {"id": "S2", "text": "原文2"}],
        [{"id": "T1", "text": "译文1"}],
        [
            _item("preserved", source_id="S1", target_id="T1", detail=1.0, tone=1.0),
            _item("omitted", source_id="S2", target_id=None),
        ],
        traceability_score=1.0,
        weights={
            "claim_preservation": 50,
            "detail_consistency": 0,
            "stance_tone": 0,
            "traceability": 50,
        },
    )
    assert result["dimensions"]["claim_preservation"]["weight"] == pytest.approx(0.5)
    assert result["dimensions"]["traceability"]["weight"] == pytest.approx(0.5)
    # 主张保留=50，可追溯=100 -> 均分 75.0
    assert result["overall_score"] == pytest.approx(75.0)


def test_locate_claim_span_handles_exact_and_punct():
    passage = "It's not just you - recent research showed nature can regulate our sense of time."
    span = locate_claim_span(passage, "recent research showed nature can regulate our sense of time")
    assert span is not None
    assert passage[span[0] : span[1]] == "recent research showed nature can regulate our sense of time"

    cn_passage = "该研究于2024年发布，纳入120名参与者。"
    cn_span = locate_claim_span(cn_passage, "纳入120名参与者")
    assert cn_span is not None
    assert cn_passage[cn_span[0] : cn_span[1]] == "纳入120名参与者"

    assert locate_claim_span(passage, "completely paraphrased sentence not in source") is None


def test_build_score_trace_captures_formula_sources_and_multirun():
    source_claims = [
        {"id": "S1", "text": "据某机构报道，该项目启动。", "kind": "attribution", "method": "llm"},
        {"id": "S2", "text": "预算为500万元。", "kind": "numeric", "method": "llm"},
    ]
    target_claims = [
        {"id": "T1", "text": "According to an agency, the project started.", "kind": "attribution", "method": "llm"},
        {"id": "T2", "text": "Budget is 5 million.", "kind": "numeric", "method": "llm"},
        {"id": "T3", "text": "Extra note.", "kind": "fact", "method": "llm"},
    ]
    alignments = [
        {
            "source_id": "S1",
            "target_id": "T1",
            "status": "preserved",
            "confidence": 0.95,
            "detail_score": 1.0,
            "tone_score": None,
            "reason": "一致",
            "method": "llm",
        },
        {
            "source_id": "S2",
            "target_id": "T2",
            "status": "partial",
            "confidence": 0.85,
            "detail_score": None,
            "tone_score": None,
            "reason": "缺货币单位",
            "method": "llm",
        },
        {
            "source_id": None,
            "target_id": "T3",
            "status": "added",
            "confidence": 0.9,
            "detail_score": None,
            "tone_score": None,
            "reason": "新增",
            "method": "llm",
        },
    ]
    evaluation = evaluate(
        source_claims,
        target_claims,
        alignments,
        traceability_score=0.9,
        traceability_reason="引述机构保留",
    )
    result = {
        "source": {"title": "测试", "url": None, "text": "据某机构报道，该项目启动。预算为500万元。"},
        "translation": {"text": "According to an agency, the project started. Budget is 5 million. Extra note."},
        "source_claims": source_claims,
        "target_claims": target_claims,
        "alignments": alignments,
        "traceability_score": 0.9,
        "traceability_reason": "引述机构保留",
        "evaluation": evaluation,
        "degraded": False,
        "degraded_reasons": [],
        "stability": {
            "runs": 2,
            "attempted": 2,
            "unstable": False,
            "status_changes": 0,
            "score_changes": 0,
            "run_records": [
                {"run": 1, "ok": True, "degraded": False, "traceability_score": 0.9, "alignments": alignments},
                {"run": 2, "ok": True, "degraded": False, "traceability_score": 0.9, "alignments": alignments},
            ],
        },
    }

    trace = build_score_trace(result)
    assert trace["overall"]["renormalized"] is True  # stance_tone 为空，重归一化
    assert trace["overall"]["evaluated_weight"] == pytest.approx(0.8)
    assert "0.80" in trace["overall"]["formula_text"]

    detail_items = trace["dimensions"]["detail_consistency"]["items"]
    assert detail_items[0]["value_source"] == "model"
    assert detail_items[1]["value_source"] == "status_default"
    assert detail_items[1]["value"] == pytest.approx(0.5)
    assert detail_items[2]["value_source"] == "excluded"

    assert trace["dimensions"]["traceability"]["reason"] == "引述机构保留"
    assert len(trace["dimensions"]["traceability"]["source_attribution_claims"]) == 1
    assert trace["claims"]["source"][0]["span"] is not None
    assert trace["multi_run"]["has_runs"] is True
    assert len(trace["multi_run"]["rows"]) == 3
