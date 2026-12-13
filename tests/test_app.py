"""Streamlit 界面的最小渲染测试：不触发模型调用。"""

from __future__ import annotations

from pathlib import Path

from streamlit.testing.v1 import AppTest


def test_app_renders_shared_llm_toggle():
    app_path = Path(__file__).resolve().parents[1] / "app.py"
    at = AppTest.from_file(str(app_path)).run(timeout=30)

    assert not at.exception
    assert at.button[0].label == "进入翻译评估 →"
    at.button[0].click().run(timeout=30)

    assert not at.exception
    assert any("把一段原文和译文放进来。" in item.value for item in at.markdown)
    assert [tab.label for tab in at.tabs] == ["单篇分析", "CSV 批量"]
    assert len(at.checkbox) == 1
    assert at.checkbox[0].label == "使用模型分析"
