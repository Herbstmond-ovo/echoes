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
OPENAI_TEMPERATURE 可选，默认 0，范围 0-2；端点拒绝时会自动降为 0 或去掉
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
import json
import logging
import os
from pathlib import Path
import time
from typing import Any, Iterator, Optional

DEFAULT_MODEL = "gpt-4o-mini"
DEFAULT_TIMEOUT = 60.0
DEFAULT_MAX_TOKENS = 4096
DEFAULT_TEMPERATURE = 0.0
MAX_TEMPERATURE = 2.0
DEFAULT_ALIGNMENT_RUNS = 2
MAX_ALIGNMENT_RUNS = 5

logger = logging.getLogger(__name__)

_PLACEHOLDER_KEYS = {"", "your_openai_api_key", "sk-xxx"}
_ENV_KEY_WHITELIST = (
    "OPENAI_API_KEY",
    "OPENAI_BASE_URL",
    "OPENAI_MODEL",
    "OPENAI_MAX_TOKENS",
    "OPENAI_TEMPERATURE",
    "ALIGNMENT_RUNS",
)
_RUNTIME_CONFIG: ContextVar[Optional[dict[str, Any]]] = ContextVar(
    "echoes_runtime_config", default=None
)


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


def _override() -> dict[str, Any]:
    return _RUNTIME_CONFIG.get() or {}


@contextmanager
def runtime_config(overrides: Optional[dict[str, Any]]) -> Iterator[None]:
    """在当前执行上下文中临时覆盖模型与对齐配置，不影响全局环境变量。"""
    if not overrides:
        yield
        return
    merged = dict(_override())
    for key, value in overrides.items():
        if value is not None:
            merged[key] = value
        elif key in merged:
            merged.pop(key)
    token = _RUNTIME_CONFIG.set(merged)
    try:
        yield
    finally:
        _RUNTIME_CONFIG.reset(token)


def _settings() -> tuple[str, str, Optional[str]]:
    _load_env()
    override = _override()
    if override.get("api_key") is not None:
        api_key = str(override["api_key"]).strip()
    else:
        api_key = (os.getenv("OPENAI_API_KEY") or "").strip()

    if override.get("model") is not None and str(override["model"]).strip():
        model = str(override["model"]).strip()
    else:
        model = (os.getenv("OPENAI_MODEL") or "").strip() or DEFAULT_MODEL

    if override.get("base_url") is not None:
        base_url = str(override["base_url"]).strip() or None
    else:
        base_url = (os.getenv("OPENAI_BASE_URL") or "").strip() or None
    return api_key, model, base_url


def _max_tokens() -> int:
    _load_env()
    override = _override()
    raw: Any = (
        override["max_tokens"]
        if override.get("max_tokens") is not None
        else (os.getenv("OPENAI_MAX_TOKENS") or "").strip()
    )
    try:
        value = int(raw) if raw not in (None, "") else DEFAULT_MAX_TOKENS
    except (TypeError, ValueError):
        return DEFAULT_MAX_TOKENS
    return value if value > 0 else DEFAULT_MAX_TOKENS


def configured_temperature() -> float:
    """读取并规范化模型 temperature；默认 0，允许配置到 2。"""
    _load_env()
    override = _override()
    raw: Any = (
        override["temperature"]
        if override.get("temperature") is not None
        else (os.getenv("OPENAI_TEMPERATURE") or "").strip()
    )
    if raw in (None, ""):
        return DEFAULT_TEMPERATURE
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return DEFAULT_TEMPERATURE
    if value != value:  # NaN
        return DEFAULT_TEMPERATURE
    return max(0.0, min(MAX_TEMPERATURE, value))


def configured_alignment_runs() -> int:
    """读取并规范化多轮对齐次数；默认 2，范围 1-5。"""
    _load_env()
    override = _override()
    raw: Any = (
        override["alignment_runs"]
        if override.get("alignment_runs") is not None
        else (os.getenv("ALIGNMENT_RUNS") or "").strip()
    )
    if raw in (None, ""):
        return DEFAULT_ALIGNMENT_RUNS
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_ALIGNMENT_RUNS
    return max(1, min(MAX_ALIGNMENT_RUNS, value))


def mask_api_key(api_key: str) -> str:
    """将密钥脱敏，仅用于界面展示配置状态，绝不回传完整密钥。"""
    key = (api_key or "").strip()
    if not key or key in _PLACEHOLDER_KEYS:
        return ""
    if len(key) >= 10:
        return f"{key[:4]}•••{key[-4:]}"
    return "已配置（" + "•" * min(len(key), 6) + "）"


def public_settings() -> dict[str, Any]:
    """返回脱敏后的当前生效配置，供前端配置窗口与溯源元信息展示。"""
    api_key, model, base_url = _settings()
    override = _override()
    has_key = api_key not in _PLACEHOLDER_KEYS
    overridden = [k for k, v in override.items() if v is not None]
    return {
        "has_api_key": has_key,
        "api_key_masked": mask_api_key(api_key) if has_key else "",
        "model": model,
        "base_url": base_url or "",
        "max_tokens": _max_tokens(),
        "temperature": configured_temperature(),
        "alignment_runs": configured_alignment_runs(),
        "overridden_fields": overridden,
    }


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
    max_tokens: Optional[int] = None,
) -> str:
    api_key, default_model, base_url = _settings()
    if not api_key or api_key in _PLACEHOLDER_KEYS:
        raise LLMNotConfigured("未配置 OPENAI_API_KEY，无法调用模型")

    client = _build_client(api_key, base_url, timeout)
    effective_max_tokens = (
        max_tokens if isinstance(max_tokens, int) and max_tokens > 0 else _max_tokens()
    )
    request: dict[str, Any] = {
        "model": model or default_model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": temperature,
        # 兼容多种兼容端点：部分服务只认 max_tokens，不认 max_completion_tokens
        "max_tokens": effective_max_tokens,
    }
    if json_mode:
        request["response_format"] = {"type": "json_object"}

    last_error: Optional[Exception] = None
    json_fallback_used = False
    temperature_fallback_stage = 0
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

            # temperature 可能不被支持，或端点范围更窄（例如只接受 0-1）。
            # 先降到 0；若仍然 400，再完全去掉该参数，避免请求直接失败。
            if status == 400 and "temperature" in request and temperature_fallback_stage < 2:
                if request["temperature"] != 0.0:
                    request["temperature"] = 0.0
                    temperature_fallback_stage = 1
                    logger.warning("模型拒绝当前 temperature，已降为 0 重试一次。")
                else:
                    request.pop("temperature", None)
                    temperature_fallback_stage = 2
                    logger.warning("模型不支持 temperature 参数，已去掉该参数重试一次。")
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
    temperature: Optional[float] = None,
    timeout: float = DEFAULT_TIMEOUT,
    max_retries: int = 2,
    parse_retries: int = 2,
    model: Optional[str] = None,
) -> dict:
    """请求一段 JSON 并解析成 dict。

    失败时抛 LLMError / LLMNotConfigured，调用方必须显式处理，
    不能把"没拿到结果"当成"模型认为没有内容"。

    temperature 省略时读取 OPENAI_TEMPERATURE（默认 0）。parse_retries 只作用于
    "返回的不是合法 JSON"或空响应：模型偶尔会夹带解释文字或短暂返回空内容，
    再要一次通常就好了。网络层重试由 _chat 负责，这里不重复。
    """
    if temperature is None:
        temperature = configured_temperature()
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
    temperature: Optional[float] = None,
    timeout: float = DEFAULT_TIMEOUT,
    max_retries: int = 2,
    model: Optional[str] = None,
) -> str:
    """请求一段纯文本，用于报告生成这类不需要结构化输出的场景。"""
    if temperature is None:
        temperature = configured_temperature()
    return _chat(
        system,
        user,
        temperature=temperature,
        timeout=timeout,
        max_retries=max_retries,
        model=model,
        json_mode=False,
    )


def test_connection(
    overrides: Optional[dict[str, Any]] = None,
    *,
    timeout: float = 15.0,
) -> dict[str, Any]:
    """用当前或待保存配置做一次轻量连通性探测，返回脱敏后的结果。"""
    with runtime_config(overrides):
        api_key, model, base_url = _settings()
        target_desc = base_url or "默认 OpenAI 接口"
        if not api_key or api_key in _PLACEHOLDER_KEYS:
            return {
                "ok": False,
                "model": model,
                "base_url": target_desc,
                "error": "未配置可用的 API Key。",
            }
        started = time.perf_counter()
        try:
            reply = _chat(
                "Connectivity probe. Reply concisely with OK.",
                "ping",
                temperature=configured_temperature(),
                timeout=timeout,
                max_retries=0,
                model=None,
                json_mode=False,
                max_tokens=16,
            )
        except LLMError as exc:
            return {
                "ok": False,
                "model": model,
                "base_url": target_desc,
                "error": str(exc),
            }
        elapsed_ms = max(1, int((time.perf_counter() - started) * 1000))
        return {
            "ok": True,
            "model": model,
            "base_url": target_desc,
            "latency_ms": elapsed_ms,
            "reply_preview": (reply or "").strip()[:40] or "OK",
        }


def _format_env_value(value: str) -> str:
    cleaned = str(value).replace("\r", "").replace("\n", "").strip()
    if not cleaned:
        return ""
    if any(ch in cleaned for ch in (" ", "\t", "#", '"', "'")):
        escaped = cleaned.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    return cleaned


def save_env_settings(
    env_path: str | Path,
    updates: dict[str, Optional[str]],
) -> Path:
    """把白名单内的配置项安全写入 .env，保留原有注释和其他键。"""
    path = Path(env_path)
    filtered = {
        key: value
        for key, value in updates.items()
        if key in _ENV_KEY_WHITELIST and value is not None
    }
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    replaced: set[str] = set()
    new_lines: list[str] = []

    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in line:
            new_lines.append(line)
            continue
        key, _ = line.split("=", 1)
        key_name = key.strip()
        if key_name in filtered:
            new_lines.append(f"{key_name}={_format_env_value(filtered[key_name])}")
            replaced.add(key_name)
        else:
            new_lines.append(line)

    for key_name in _ENV_KEY_WHITELIST:
        if key_name in filtered and key_name not in replaced:
            new_lines.append(f"{key_name}={_format_env_value(filtered[key_name])}")

    content = "\n".join(new_lines) + ("\n" if new_lines else "")
    path.write_text(content, encoding="utf-8")

    # 同步当前进程环境变量，避免后续重置会话覆盖时读回旧的缓存值
    for key_name, val in filtered.items():
        cleaned = str(val).replace("\r", "").replace("\n", "").strip()
        os.environ[key_name] = cleaned

    return path
