"""对齐稳定性与严格校验测试：全部离线，不调用真实模型。"""

from __future__ import annotations

from src import alignment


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


def _item(source_id: str | None, target_id: str | None, status: str, **scores) -> dict:
    return {
        "source_id": source_id,
        "target_id": target_id,
        "status": status,
        "confidence": scores.get("confidence", 0.9),
        "detail_score": scores.get("detail_score", 1.0),
        "tone_score": scores.get("tone_score", 1.0),
        "reason": scores.get("reason", "测试"),
    }


def test_missing_coverage_degrades_without_inferring_omission(monkeypatch):
    def fake_complete_json(system, user):
        return {
            "alignments": [_item("S1", "T1", "preserved")],
            "traceability_score": 1.0,
            "traceability_reason": "来源一致",
        }

    monkeypatch.setattr(alignment, "complete_json", fake_complete_json)
    result = alignment.align_claims(
        [_claim("S1", "原文1"), _claim("S2", "原文2")],
        [_claim("T1", "译文1")],
        source_text="原文1 原文2",
        target_text="译文1",
    )

    assert result["degraded"] is True
    assert not any(item["status"] == "omitted" for item in result["alignments"])
    missing = next(item for item in result["alignments"] if item["source_id"] == "S2")
    assert missing["status"] == "needs_review"
    assert missing["method"] == "coverage"


def test_invalid_id_marks_whole_item_needs_review(monkeypatch):
    def fake_complete_json(system, user):
        return {
            "alignments": [_item("S99", "T1", "preserved")],
            "traceability_score": 1.0,
        }

    monkeypatch.setattr(alignment, "complete_json", fake_complete_json)
    result = alignment.align_claims(
        [_claim("S1", "原文")],
        [_claim("T1", "译文")],
        source_text="原文",
        target_text="译文",
    )

    assert result["degraded"] is True
    assert all(item["status"] == "needs_review" for item in result["alignments"])
    assert not any(item["status"] == "preserved" for item in result["alignments"])
    assert not any("S99" in reason for reason in result["degraded_reasons"])


def test_single_side_status_must_match_pairing(monkeypatch):
    def fake_complete_json(system, user):
        return {
            "alignments": [_item("S1", None, "preserved")],
            "traceability_score": None,
        }

    monkeypatch.setattr(alignment, "complete_json", fake_complete_json)
    result = alignment.align_claims(
        [_claim("S1", "原文")],
        [_claim("T1", "译文")],
        source_text="原文",
        target_text="译文",
    )

    assert result["degraded"] is True
    assert all(item["status"] == "needs_review" for item in result["alignments"])

