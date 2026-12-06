import json
import os
from functools import lru_cache

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()


@lru_cache(maxsize=1)
def _client():
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key or api_key == "your_openai_api_key":
        return None
    return OpenAI(api_key=api_key)


def is_configured():
    return _client() is not None


def request_json(system_prompt, user_prompt):
    """Return one JSON object from the configured chat model, or None without a key."""
    client = _client()
    if client is None:
        return None

    response = client.chat.completions.create(
        model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        response_format={"type": "json_object"},
        temperature=0,
        timeout=45,
    )
    content = response.choices[0].message.content
    if not content:
        raise ValueError("模型返回了空内容。")
    value = json.loads(content)
    if not isinstance(value, dict):
        raise ValueError("模型响应不是 JSON 对象。")
    return value
