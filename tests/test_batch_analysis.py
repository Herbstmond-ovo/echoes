"""批处理流水线的降级门控和参数透传测试。"""

from __future__ import annotations

from src import batch_analysis


def _claim(claim_id: str, text: str) -> dict:
    return {
        "id": claim_id,
        "text": text,
        "kind": "fact",
        "subject": None,
        "predicate": None,
        "object": None,
        "qualifiers": [],
        "method": "llm",
    }


def test_analyze_rows_passes_use_llm(monkeypatch):
    seen: list[dict] = []

    def fake_analyze_pair(source_text, translated_text, **kwargs):
        seen.append(kwargs)
        return {"sample_id": "placeholder"}

    monkeypatch.setattr(batch_analysis, "analyze_pair", fake_analyze_pair)
    results = batch_analysis.analyze_rows(
        [{"source_text": "原文", "translated_text": "译文"}],
        use_llm=False,
    )

    assert seen[0]["use_llm"] is False
    assert results[0]["sample_id"] == "row1"


def test_degraded_alignment_clears_auto_scores(monkeypatch):
    monkeypatch.setattr(
        batch_analysis,
        "extract_pair",
        lambda *args, **kwargs: ([_claim("S1", "原文")], [_claim("T1", "译文")]),
    )
    monkeypatch.setattr(
        batch_analysis,
        "align_claims",
        lambda *args, **kwargs: {
            "alignments": [
                {
                    "source_id": "S1",
                    "target_id": "T1",
                    "status": "preserved",
                    "confidence": 1.0,
                    "detail_score": 1.0,
                    "tone_score": 1.0,
                    "reason": "一致",
                    "method": "llm",
                }
            ],
            "traceability_score": 1.0,
            "traceability_reason": "一致",
            "method": "llm",
            "degraded": True,
            "degraded_reasons": ["覆盖率不完整"],
            "unstable": False,
            "stability": {"runs": 1, "attempted": 2, "unstable": False},
        },
    )

    result = batch_analysis.analyze_pair("原文", "译文")
    evaluation = result["evaluation"]

    assert evaluation["overall_score"] is None
    assert evaluation["evaluated_weight"] == 0.0
    assert all(item["score"] is None for item in evaluation["dimensions"].values())
    assert "降级提示" in result["report_markdown"]


def test_analyze_rows_logs_skipped_non_dict_row(caplog):
    with caplog.at_level("WARNING", logger=batch_analysis.__name__):
        results = batch_analysis.analyze_rows([None], use_llm=False)

    assert results == []
    assert "跳过第 1 行" in caplog.text
