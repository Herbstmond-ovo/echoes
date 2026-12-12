"""llm_client 的离线测试：不联网。

只验证容错行为（JSON 解析失败重试、错误类型），不验证真实模型。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from src import llm_client


class _FakeStatusError(Exception):
    def __init__(self, status):
        super().__init__(f"status {status}")
        self.status_code = status


def _response(content: str = "ok"):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
    )


class _FakeCompletions:
    def __init__(self, calls, *, fail_on_json_mode=False):
        self.calls = calls
        self.fail_on_json_mode = fail_on_json_mode

    def create(self, **kwargs):
        self.calls.append(dict(kwargs))
        if self.fail_on_json_mode and "response_format" in kwargs:
            raise _FakeStatusError(400)
        return _response()


class _FailingCompletions:
    def __init__(self, calls):
        self.calls = calls

    def create(self, **kwargs):
        self.calls.append(dict(kwargs))
        raise RuntimeError("SENSITIVE raw error")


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


def test_is_fatal_covers_request_level_errors():
    """400/413 这类「请求本身有问题」的错误不该重试。"""
    for status in (400, 401, 402, 403, 404, 413, 422):
        assert llm_client._is_fatal(_FakeStatusError(status))


def test_is_fatal_leaves_retryable_errors_alone():
    """限流和 5xx 值得重试。"""
    for status in (429, 500, 502, 503, 504):
        assert not llm_client._is_fatal(_FakeStatusError(status))

    assert not llm_client._is_fatal(RuntimeError("没有 status_code"))


def test_chat_retries_without_response_format_on_400(monkeypatch):
    calls = []
    completions = _FakeCompletions(calls, fail_on_json_mode=True)
    client = SimpleNamespace(chat=SimpleNamespace(completions=completions))

    monkeypatch.setattr(llm_client, "_settings", lambda: ("test-key", "test-model", None))
    monkeypatch.setattr(llm_client, "_build_client", lambda *args, **kwargs: client)

    result = llm_client._chat(
        "system",
        "user",
        temperature=0.0,
        timeout=1.0,
        max_retries=0,
        model=None,
        json_mode=True,
    )

    assert result == "ok"
    assert len(calls) == 2
    assert "response_format" in calls[0]
    assert "response_format" not in calls[1]


def test_chat_error_does_not_expose_raw_exception(monkeypatch):
    calls = []
    completions = _FailingCompletions(calls)
    client = SimpleNamespace(chat=SimpleNamespace(completions=completions))

    monkeypatch.setattr(llm_client, "_settings", lambda: ("test-key", "test-model", None))
    monkeypatch.setattr(llm_client, "_build_client", lambda *args, **kwargs: client)

    with pytest.raises(llm_client.LLMError) as excinfo:
        llm_client._chat(
            "system",
            "user",
            temperature=0.0,
            timeout=1.0,
            max_retries=0,
            model=None,
            json_mode=False,
        )

    assert "SENSITIVE" not in str(excinfo.value)
    assert "RuntimeError" in str(excinfo.value)


def test_parse_error_does_not_expose_model_output():
    with pytest.raises(llm_client.LLMError) as excinfo:
        llm_client._parse_json_object("SENSITIVE raw model output")
    assert "SENSITIVE" not in str(excinfo.value)


def test_max_tokens_is_configurable(monkeypatch):
    calls = []
    completions = _FakeCompletions(calls)
    client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    monkeypatch.setenv("OPENAI_MAX_TOKENS", "123")
    monkeypatch.setattr(llm_client, "_settings", lambda: ("test-key", "test-model", None))
    monkeypatch.setattr(llm_client, "_build_client", lambda *args, **kwargs: client)

    llm_client._chat(
        "system",
        "user",
        temperature=0.0,
        timeout=1.0,
        max_retries=0,
        model=None,
        json_mode=False,
    )

    assert calls[0]["max_tokens"] == 123
