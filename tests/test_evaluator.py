from src.evaluator import evaluate


def test_evaluate_calculates_weighted_score_from_available_dimensions():
    source_claims = [{"id": "S1"}, {"id": "S2"}]
    target_claims = [{"id": "T1"}, {"id": "T2"}]
    alignments = [
        {
            "source_id": "S1",
            "target_id": "T1",
            "status": "preserved",
            "detail_score": 0.9,
            "tone_score": 0.9,
        },
        {
            "source_id": "S2",
            "target_id": "T2",
            "status": "partial",
            "detail_score": 0.7,
            "tone_score": 0.4,
        },
    ]

    result = evaluate(
        source_claims,
        target_claims,
        alignments,
        traceability_score=0.8,
        traceability_reason="来源归属和引用线索均保留。",
    )

    assert result["dimensions"]["claim_preservation"]["score"] == 75.0
    assert result["dimensions"]["detail_consistency"]["score"] == 80.0
    assert result["dimensions"]["stance_tone"]["score"] == 65.0
    assert result["dimensions"]["traceability"]["score"] == 80.0
    assert result["overall_score"] == 75.25
    assert result["evaluated_weight"] == 1.0


def test_unreviewed_evidence_does_not_create_a_score():
    result = evaluate(
        [{"id": "S1"}],
        [{"id": "T1"}],
        [
            {
                "source_id": "S1",
                "target_id": "T1",
                "status": "needs_review",
                "detail_score": None,
                "tone_score": None,
            }
        ],
    )

    assert result["overall_score"] is None
    assert result["dimensions"]["claim_preservation"]["score"] is None
    assert result["dimensions"]["detail_consistency"]["score"] is None
