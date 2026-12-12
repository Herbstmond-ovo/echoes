"""llm_client 的离线测试：不联网。

只验证容错行为（JSON 解析失败重试、错误类型），不验证真实模型。
"""

from __future__ import annotations

import pytest

from src import llm_client


def test_complete_json_retries_once_on_bad_json(monkeypatch):
    calls = {"n": 0}

    def fake_chat(*args, **kwargs):
        calls["n"] += 1
        return "这不是 JSON" if calls["n"] == 1 else '{"ok": true}'

    monkeypatch.setattr(llm_client, "_chat", fake_chat)
    assert llm_client.complete_json("system", "user") == {"ok": True}
    assert calls["n"] == 2


def test_complete_json_gives_up_after_parse_retries(monkeypatch):
    monkeypatch.setattr(llm_client, "_chat", lambda *a, **k: "仍然不是 JSON")
    with pytest.raises(llm_client.LLMError):
        llm_client.complete_json("system", "user")


def test_complete_json_rejects_non_object_json(monkeypatch):
    monkeypatch.setattr(llm_client, "_chat", lambda *a, **k: "[1, 2, 3]")
    with pytest.raises(llm_client.LLMError):
        llm_client.complete_json("system", "user")


def test_strip_code_fence_handles_fenced_json():
    assert llm_client._strip_code_fence('```json\n{"a": 1}\n```') == '{"a": 1}'
