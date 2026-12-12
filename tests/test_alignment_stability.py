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
        runs=1,
    )

    assert result["degraded"] is True
    assert result["unstable"] is False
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
        runs=1,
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
        runs=1,
    )

    assert result["degraded"] is True
    assert all(item["status"] == "needs_review" for item in result["alignments"])


def test_multi_run_disagreement_is_marked_unstable(monkeypatch):
    calls = {"count": 0}

    def fake_complete_json(system, user):
        calls["count"] += 1
        status = "preserved" if calls["count"] == 1 else "partial"
        return {
            "alignments": [_item("S1", "T1", status)],
            "traceability_score": 1.0,
        }

    monkeypatch.setattr(alignment, "complete_json", fake_complete_json)
    result = alignment.align_claims(
        [_claim("S1", "原文")],
        [_claim("T1", "译文")],
        source_text="原文",
        target_text="译文",
        runs=2,
    )

    assert calls["count"] == 2
    assert result["unstable"] is True
    assert result["stability"]["status_changes"] == 1
    assert result["alignments"][0]["status"] == "needs_review"


def test_multi_run_uses_median_scores(monkeypatch):
    calls = {"count": 0}

    def fake_complete_json(system, user):
        calls["count"] += 1
        detail = 1.0 if calls["count"] == 1 else 0.6
        return {
            "alignments": [_item("S1", "T1", "preserved", detail_score=detail)],
            "traceability_score": 1.0,
        }

    monkeypatch.setattr(alignment, "complete_json", fake_complete_json)
    result = alignment.align_claims(
        [_claim("S1", "原文")],
        [_claim("T1", "译文")],
        source_text="原文",
        target_text="译文",
        runs=2,
    )

    assert result["unstable"] is True
    assert result["alignments"][0]["detail_score"] == 0.8


def test_multi_run_confidence_jitter_does_not_mark_unstable(monkeypatch):
    calls = {"count": 0}

    def fake_complete_json(system, user):
        calls["count"] += 1
        confidence = 1.0 if calls["count"] == 1 else 0.6
        return {
            "alignments": [_item("S1", "T1", "preserved", confidence=confidence)],
            "traceability_score": 1.0,
        }

    monkeypatch.setattr(alignment, "complete_json", fake_complete_json)
    result = alignment.align_claims(
        [_claim("S1", "原文")],
        [_claim("T1", "译文")],
        source_text="原文",
        target_text="译文",
        runs=2,
    )

    assert result["unstable"] is False
    assert result["stability"]["score_changes"] == 0
    assert result["alignments"][0]["confidence"] == 0.8


def test_multi_run_errors_are_reported_and_sanitized(monkeypatch):
    calls = {"count": 0}

    def fake_complete_json(system, user):
        calls["count"] += 1
        if calls["count"] == 1:
            raise alignment.LLMError("模型拒绝请求（HTTP 400）")
        return {
            "alignments": [_item("S1", "T1", "preserved")],
            "traceability_score": 1.0,
        }

    monkeypatch.setattr(alignment, "complete_json", fake_complete_json)
    result = alignment.align_claims(
        [_claim("S1", "原文")],
        [_claim("T1", "译文")],
        source_text="原文",
        target_text="译文",
        runs=2,
    )

    assert result["unstable"] is True
    assert result["degraded"] is True
    assert any("第 1 轮" in reason for reason in result["degraded_reasons"])


def test_results_are_sorted_and_prompt_order_is_fixed(monkeypatch):
    prompts: list[str] = []

    def fake_complete_json(system, user):
        prompts.append(user)
        return {
            "alignments": [
                _item("S2", "T2", "preserved"),
                _item("S1", "T1", "preserved"),
            ],
            "traceability_score": 1.0,
        }

    monkeypatch.setattr(alignment, "complete_json", fake_complete_json)
    result = alignment.align_claims(
        [_claim("S2", "原文2"), _claim("S1", "原文1")],
        [_claim("T2", "译文2"), _claim("T1", "译文1")],
        source_text="原文1 原文2",
        target_text="译文1 译文2",
        runs=1,
    )

    ids = [(item["source_id"], item["target_id"]) for item in result["alignments"]]
    assert ids == [("S1", "T1"), ("S2", "T2")]
    assert prompts[0].index('"S1"') < prompts[0].index('"S2"')
