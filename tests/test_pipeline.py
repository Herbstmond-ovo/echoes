"""对齐门控与端到端流程测试：全部离线，不调用真实模型。"""

from __future__ import annotations

from src import alignment, batch_analysis, claim_extractor


def _claim(claim_id: str, text: str, method: str = "llm") -> dict:
    return {
        "id": claim_id,
        "text": text,
        "kind": "fact",
        "subject": None,
        "predicate": None,
        "object": None,
        "qualifiers": [],
        "method": method,
    }


def test_heuristic_extraction_blocks_alignment_model(monkeypatch):
    calls = {"count": 0}

    def should_not_call(*args, **kwargs):
        calls["count"] += 1
        raise AssertionError("启发式抽取时不应调用对齐模型")

    monkeypatch.setattr(alignment, "complete_json", should_not_call)
    result = alignment.align_claims(
        [_claim("S1", "原文主张", method="heuristic")],
        [_claim("T1", "译文主张", method="heuristic")],
        source_text="原文主张",
        target_text="译文主张",
    )

    assert calls["count"] == 0
    assert result["degraded"] is True
    assert result["method"] == "heuristic"
    assert result["degraded_reasons"]
    assert all(item["status"] == "needs_review" for item in result["alignments"])
    assert result["traceability_score"] is None


def test_llm_claims_use_complete_json(monkeypatch):
    def fake_complete_json(system, user):
        assert "对齐" in system
        return {
            "alignments": [
                {
                    "source_id": "S1",
                    "target_id": "T1",
                    "status": "preserved",
                    "confidence": 0.99,
                    "detail_score": 1.0,
                    "tone_score": 1.0,
                    "reason": "信息一致",
                }
            ],
            "traceability_score": 1.0,
            "traceability_reason": "来源保留",
        }

    monkeypatch.setattr(alignment, "complete_json", fake_complete_json)
    result = alignment.align_claims(
        [_claim("S1", "原文主张")],
        [_claim("T1", "译文主张")],
        source_text="原文主张",
        target_text="译文主张",
    )

    assert result["degraded"] is False
    assert result["degraded_reasons"] == []
    assert result["method"] == "llm"
    assert result["alignments"][0]["status"] == "preserved"
    assert result["alignments"][0]["method"] == "llm"


def test_offline_pipeline_returns_unassessed_report():
    result = batch_analysis.analyze_pair(
        "该研究于2024年发布。",
        "The study was published in 2024.",
        use_llm=False,
    )

    assert result["degraded"] is True
    assert result["evaluation"]["overall_score"] is None
    assert result["evaluation"]["evaluated_weight"] == 0.0
    assert all(item["status"] == "needs_review" for item in result["alignments"])
    assert "降级提示" in result["report_markdown"]
    assert "未评估" in result["report_markdown"]


def test_mocked_llm_pipeline_scores_end_to_end(monkeypatch):
    def fake_complete_json(system, user):
        if "原子主张" in system:
            text = "该研究于2024年发布。" if "研究" in user else "The study was published in 2024."
            return {"claims": [{"text": text, "kind": "fact"}]}
        if "对齐" in system:
            return {
                "alignments": [
                    {
                        "source_id": "S1",
                        "target_id": "T1",
                        "status": "preserved",
                        "confidence": 0.99,
                        "detail_score": 1.0,
                        "tone_score": 1.0,
                        "reason": "年份与研究发布信息一致",
                    }
                ],
                "traceability_score": 1.0,
                "traceability_reason": "来源无变化",
            }
        raise AssertionError("未预期的 prompt")

    monkeypatch.setattr(claim_extractor, "is_available", lambda: True)
    monkeypatch.setattr(claim_extractor, "complete_json", fake_complete_json)
    monkeypatch.setattr(alignment, "complete_json", fake_complete_json)

    result = batch_analysis.analyze_pair(
        "该研究于2024年发布。",
        "The study was published in 2024.",
    )

    assert result["degraded"] is False
    assert result["alignment_method"] == "llm"
    assert result["evaluation"]["overall_score"] == 100.0
    assert result["evaluation"]["evaluated_weight"] == 1.0
    assert result["alignments"][0]["status"] == "preserved"
    assert "综合分：100.00" in result["report_markdown"]
