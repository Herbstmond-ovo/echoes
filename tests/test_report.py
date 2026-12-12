"""报告渲染的边界测试：单侧标签、转义和稳定性提示。"""

from __future__ import annotations

from src.report import generate_report


def _evaluation() -> dict:
    return {
        "overall_score": 100.0,
        "evaluated_weight": 1.0,
        "dimensions": {
            "claim_preservation": {
                "label": "核心主张保留度",
                "weight": 0.35,
                "score": 100.0,
            }
        },
        "counts": {"preserved": 1, "added": 1, "omitted": 1},
        "note": "",
    }


def test_report_labels_single_sided_items_and_escapes_text():
    report = generate_report(
        _evaluation(),
        [
            {
                "source_id": "S1",
                "target_id": "T1",
                "status": "preserved",
                "confidence": 1.0,
                "detail_score": 1.0,
                "tone_score": 1.0,
                "reason": "一致",
                "method": "llm",
            },
            {
                "source_id": None,
                "target_id": "T2",
                "status": "added",
                "confidence": 0.8,
                "reason": "新增",
                "method": "llm",
            },
            {
                "source_id": "S2",
                "target_id": None,
                "status": "omitted",
                "confidence": 0.8,
                "reason": "遗漏",
                "method": "llm",
            },
        ],
        [
            {"id": "S1", "text": "<b>原文</b> | 第一行\n第二行"},
            {"id": "S2", "text": "另一条原文"},
        ],
        [{"id": "T1", "text": "译文"}, {"id": "T2", "text": "新增译文"}],
    )

    assert "仅译文" in report
    assert "仅原文" in report
    assert "&lt;b&gt;原文&lt;/b&gt; \\| 第一行 第二行" in report
    assert "<b>原文</b>" not in report


def test_report_shows_unstable_warning():
    report = generate_report(
        _evaluation(),
        [],
        [],
        [],
        unstable=True,
        stability={"attempted": 2, "status_changes": 1, "score_changes": 2},
    )

    assert "多轮对齐结果不一致" in report
    assert "运行 2 轮" in report
    assert "状态变化 1 处" in report
    assert "分数变化 2 处" in report
