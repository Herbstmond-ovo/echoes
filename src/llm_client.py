"""模型客户端：把「向模型要一段结构化 JSON」收敛成一个薄接口。

设计边界
--------
- 只负责传输与容错，不包含任何业务提示词。主张抽取、对齐各自维护自己的 prompt，
  但都通过这里访问模型，避免团队里出现两套各写各的客户端。
- 缺少密钥或调用失败时抛异常，由上层决定是否降级；绝不返回空结果冒充"模型判断"。
- 模块导入时不读取 .env、不建立连接，便于在离线环境下跑测试。

环境变量
--------
OPENAI_API_KEY   必填，密钥
OPENAI_MODEL     可选，默认 gpt-4o-mini
OPENAI_BASE_URL  可选，兼容 OpenAI 协议的服务地址（国内中转、DeepSeek 等）
"""

from __future__ import annotations

import json
import logging
import os
import time
from typing import Any, Optional

DEFAULT_MODEL = "gpt-4o-mini"
DEFAULT_TIMEOUT = 60.0
DEFAULT_MAX_TOKENS = 4096

logger = logging.getLogger(__name__)

_PLACEHOLDER_KEYS = {"", "your_openai_api_key", "sk-xxx"}


class LLMError(RuntimeError):
    """模型调用失败：网络异常、响应不是合法 JSON、服务端报错。"""


class LLMNotConfigured(LLMError):
    """没有可用的密钥。调用方应改用启发式路径，而不是当成"模型说没有"。"""


def _load_env() -> None:
    """只在真正要调用模型时加载 .env，避免导入模块就产生副作用。"""
    try:
        from dotenv import load_dotenv
    except ImportError:  # 没装 python-dotenv 时退化为只读进程环境变量
        return
    load_dotenv(override=False)


def _settings() -> tuple[str, str, Optional[str]]:
    _load_env()
    api_key = (os.getenv("OPENAI_API_KEY") or "").strip()
    model = (os.getenv("OPENAI_MODEL") or "").strip() or DEFAULT_MODEL
    base_url = (os.getenv("OPENAI_BASE_URL") or "").strip() or None
    return api_key, model, base_url


def _max_tokens() -> int:
    raw = (os.getenv("OPENAI_MAX_TOKENS") or "").strip()
    try:
        value = int(raw) if raw else DEFAULT_MAX_TOKENS
    except ValueError:
        return DEFAULT_MAX_TOKENS
    return value if value > 0 else DEFAULT_MAX_TOKENS


def is_available() -> bool:
    """是否配置了可用密钥。上层据此决定走模型还是走启发式。"""
    api_key, _, _ = _settings()
    return api_key not in _PLACEHOLDER_KEYS


def _build_client(api_key: str, base_url: Optional[str], timeout: float) -> Any:
    try:
        from openai import OpenAI
    except ImportError as exc:  # pragma: no cover - 环境缺依赖时才会走到
        raise LLMError("未安装 openai 包，请执行 pip install -r requirements.txt") from exc

    kwargs: dict[str, Any] = {"api_key": api_key, "timeout": timeout, "max_retries": 0}
    if base_url:
        kwargs["base_url"] = base_url
    return OpenAI(**kwargs)


def _strip_code_fence(text: str) -> str:
    """模型偶尔会把 JSON 包在 ``` 里，这里兜一下。"""
    stripped = text.strip()
    if not stripped.startswith("```"):
        return stripped
    lines = stripped.splitlines()[1:]
    if lines and lines[-1].strip().startswith("```"):
        lines = lines[:-1]
    return "\n".join(lines).strip()


def _parse_json_object(content: str) -> dict:
    text = _strip_code_fence(content)
    if not text:
        raise LLMError("模型返回了空响应")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        logger.debug("模型返回的 JSON 解析失败（长度 %d）：%s", len(text), text[:500])
        raise LLMError(f"模型返回的不是合法 JSON（长度 {len(text)}）") from exc
    if not isinstance(data, dict):
        raise LLMError(f"模型返回的 JSON 顶层不是对象，而是 {type(data).__name__}")
    return data


def _is_fatal(exc: Exception) -> bool:
    """请求本身有问题、原样重试也不会变的错误，直接失败。

    401/402/403/404/422：认证、额度、权限、模型不存在、参数不合法；
    400：请求格式错误（例如服务端不支持 response_format），重试还是同一个错误；
    413：请求体过大（上下文超限），重试只会再失败一次。
    这些都必须立刻抛出，不能白白重试两次、多等几秒。
    """
    status = getattr(exc, "status_code", None)
    return status in (400, 401, 402, 403, 404, 413, 422)


def _error_label(exc: Exception) -> str:
    status = getattr(exc, "status_code", None)
    return f"HTTP {status}" if status is not None else type(exc).__name__


def _chat(
    system: str,
    user: str,
    *,
    temperature: float,
    timeout: float,
    max_retries: int,
    model: Optional[str],
    json_mode: bool,
) -> str:
    api_key, default_model, base_url = _settings()
    if not api_key or api_key in _PLACEHOLDER_KEYS:
        raise LLMNotConfigured("未配置 OPENAI_API_KEY，无法调用模型")

    client = _build_client(api_key, base_url, timeout)
    request: dict[str, Any] = {
        "model": model or default_model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": temperature,
        # 兼容多种兼容端点：部分服务只认 max_tokens，不认 max_completion_tokens
        "max_tokens": _max_tokens(),
    }
    if json_mode:
        request["response_format"] = {"type": "json_object"}

    last_error: Optional[Exception] = None
    json_fallback_used = False
    attempt = 0
    while attempt <= max_retries:
        try:
            response = client.chat.completions.create(**request)
            choices = getattr(response, "choices", None) or []
            if not choices:
                raise LLMError("模型响应中没有 choices")
            return choices[0].message.content or ""
        except Exception as exc:  # noqa: BLE001 - 需要统一转成 LLMError
            last_error = exc
            logger.debug("LLM 请求失败：%s", exc)
            status = getattr(exc, "status_code", None)

            # 某些兼容端点不支持 response_format；只在 400 时去掉它重试一次。
            if (
                status == 400
                and json_mode
                and not json_fallback_used
                and "response_format" in request
            ):
                request.pop("response_format", None)
                json_fallback_used = True
                logger.warning("模型不支持 response_format，已去掉该参数重试一次。")
                continue

            if _is_fatal(exc):
                raise LLMError(f"模型拒绝请求（{_error_label(exc)}）") from exc
            if attempt < max_retries:
                time.sleep(1.5 * (attempt + 1))
                attempt += 1
                continue
            break

    label = _error_label(last_error) if last_error is not None else "未知错误"
    raise LLMError(f"模型调用失败（已尝试 {attempt + 1} 次，{label}）") from last_error


def complete_json(
    system: str,
    user: str,
    *,
    temperature: float = 0.0,
    timeout: float = DEFAULT_TIMEOUT,
    max_retries: int = 2,
    parse_retries: int = 1,
    model: Optional[str] = None,
) -> dict:
    """请求一段 JSON 并解析成 dict。

    失败时抛 LLMError / LLMNotConfigured，调用方必须显式处理，
    不能把"没拿到结果"当成"模型认为没有内容"。

    parse_retries 只作用于"返回的不是合法 JSON"：模型偶尔会夹带解释文字，
    再要一次通常就好了。网络层重试由 _chat 负责，这里不重复。
    """
    last_error: Optional[LLMError] = None
    for attempt in range(parse_retries + 1):
        content = _chat(
            system,
            user,
            temperature=temperature,
            timeout=timeout,
            max_retries=max_retries,
            model=model,
            json_mode=True,
        )
        try:
            return _parse_json_object(content)
        except LLMError as exc:
            last_error = exc
            if attempt >= parse_retries:
                raise

    raise last_error  # pragma: no cover - 循环内必然 return 或 raise


def complete_text(
    system: str,
    user: str,
    *,
    temperature: float = 0.0,
    timeout: float = DEFAULT_TIMEOUT,
    max_retries: int = 2,
    model: Optional[str] = None,
) -> str:
    """请求一段纯文本，用于报告生成这类不需要结构化输出的场景。"""
    return _chat(
        system,
        user,
        temperature=temperature,
        timeout=timeout,
        max_retries=max_retries,
        model=model,
        json_mode=False,
    )
