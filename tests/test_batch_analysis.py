"""批处理流水线的降级门控和参数透传测试。"""

from __future__ import annotations

import pytest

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


def test_analyze_rows_isolates_failures_and_reports_progress(monkeypatch):
    def fake_analyze_pair(source_text, translated_text, **kwargs):
        if source_text == "会抛错":
            raise RuntimeError("模型服务不可用")
        return {"sample_id": "placeholder", "source": {"text": source_text}}

    monkeypatch.setattr(batch_analysis, "analyze_pair", fake_analyze_pair)
    updates: list[tuple[int, int, dict]] = []

    results = batch_analysis.analyze_rows(
        [
            {"sample_id": "ok-1", "source_text": "原文", "translated_text": "译文"},
            {"sample_id": "empty-1", "source_text": "  ", "translated_text": "译文"},
            {"id": "boom-1", "source_text": "会抛错", "translated_text": "译文"},
        ],
        use_llm=False,
        progress=lambda done, total, item: updates.append((done, total, item)),
    )

    assert [item["sample_id"] for item in results] == ["ok-1", "empty-1", "boom-1"]
    assert "error" not in results[0]
    assert results[1]["error"] == "该样本处理失败：缺少 source_text 或 translated_text"
    assert results[2]["error"] == "该样本处理失败：模型服务不可用"
    for failed in results[1:]:
        assert failed["degraded"] is True
        assert failed["degraded_reasons"] == [failed["error"]]
        assert failed["evaluation"]["overall_score"] is None
        assert failed["evaluation"]["evaluated_weight"] == 0.0
        assert failed["alignments"] == []
        assert failed["source_claims"] == []
    assert [done for done, _, _ in updates] == [1, 2, 3]
    assert all(total == 3 for _, total, _ in updates)
    assert updates[2][2]["sample_id"] == "boom-1"


def test_analyze_csv_rejects_missing_required_columns(tmp_path):
    csv_path = tmp_path / "missing_column.csv"
    csv_path.write_text("id,source_text\n1,只有原文\n", encoding="utf-8")

    with pytest.raises(ValueError, match="translated_text"):
        batch_analysis.analyze_csv(csv_path, use_llm=False)


def test_analyze_csv_keeps_failed_rows_and_continues(tmp_path):
    csv_path = tmp_path / "mixed.csv"
    csv_path.write_text(
        "sample_id,source_text,translated_text\n"
        "good,该研究于2024年发布。,The study was published in 2024.\n"
        "bad,,缺失译文\n",
        encoding="utf-8",
    )

    results = batch_analysis.analyze_csv(csv_path, use_llm=False)

    assert [item["sample_id"] for item in results] == ["good", "bad"]
    assert results[0]["degraded"] is True
    assert "error" not in results[0]
    assert results[1]["error"] == "该样本处理失败：缺少 source_text 或 translated_text"
