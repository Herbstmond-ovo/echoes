"""把一段文本拆成可逐条核对的「原子主张」。

一条原子主张 = 一个可独立判真假的陈述。例如
    "该研究于2024年发布，纳入120名参与者。"
必须拆成两条，否则下游无法判断「哪一半被保留、哪一半被改动」。

编号契约
--------
id 由本模块按顺序分配（原文 S1、S2…；译文 T1、T2…），不采用模型的编号，
因为对齐结果以 id 作为稳定引用，多段合并时模型给的编号会重复。

方法与降级
----------
method 字段只有两个值：
    "llm"       由模型抽取
    "heuristic" 模型不可用或失败时，按标点分句的兜底结果
兜底结果不能当作跨语言对齐结论，这一点写进 docs/technical_design.md 的失败处理。
"""

from __future__ import annotations

import re
from typing import Any, Optional

from .llm_client import LLMError, complete_json, is_available

CLAIM_KINDS = ("fact", "numeric", "causal", "stance", "attribution")
MAX_CLAIMS = 30
CHUNK_CHARS = 2000

_SYSTEM_PROMPT = """你是跨语言信息分析系统的信息抽取模块。把用户给出的文本拆成若干条"原子主张"。

规则：
1. 一条主张只包含一个可独立判真假的陈述。一句话里有两个事实就拆成两条。
2. 保留原文的限定条件（时间、范围、否定、条件、程度），不要改写、不要补充、不要推论。
3. 不要跨句合并信息；不要把事实和评价塞进同一条。
4. text 必须能在原文中找到依据，尽量沿用原文措辞。
5. 只输出 JSON，不要任何解释性文字。

kind 取值（只能是以下五个之一）：
- fact：事实陈述（人物、机构、时间、地点、事件）
- numeric：数字、比例、日期、数量
- causal：因果或条件关系
- stance：立场、态度、确定性、情绪强度
- attribution：消息来源、引述、归属

输出格式：
{"claims": [{"text": "...", "kind": "fact", "subject": "...", "predicate": "...", "object": "...", "qualifiers": ["..."]}]}

subject / predicate / object 是概念角色，判断不出就填 null；qualifiers 填限定条件短语数组。"""

_USER_TEMPLATE = """语言：{language}
请抽取下面这段文本中的原子主张：

{text}"""

_SENTENCE_PATTERN = re.compile(r"[^。！？!?；;\n]+[。！？!?；;]?")


def _optional_text(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _optional_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def normalize_claims(raw: dict, prefix: str, max_claims: int = MAX_CLAIMS) -> list[dict]:
    """把模型输出规范成内部字段；编号在这里统一分配。

    非法条目直接丢弃，而不是猜测修补：宁可少一条，也不要让下游拿到脏数据。
    """
    items = raw.get("claims") if isinstance(raw, dict) else None
    if not isinstance(items, list):
        return []

    claims: list[dict] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or "").strip()
        if len(text) < 2:
            continue
        key = text.lower()
        if key in seen:
            continue
        seen.add(key)

        kind = str(item.get("kind") or "").strip().lower()
        if kind not in CLAIM_KINDS:
            kind = "fact"

        claims.append(
            {
                "id": f"{prefix}{len(claims) + 1}",
                "text": text,
                "kind": kind,
                "subject": _optional_text(item.get("subject")),
                "predicate": _optional_text(item.get("predicate")),
                "object": _optional_text(item.get("object")),
                "qualifiers": _optional_list(item.get("qualifiers")),
                "method": "llm",
            }
        )
        if len(claims) >= max_claims:
            break
    return claims


def split_sentences(text: str) -> list[str]:
    """按标点和换行切句，仅用于兜底，不构成跨语言对齐。"""
    sentences = []
    for match in _SENTENCE_PATTERN.findall(text or ""):
        sentence = match.strip()
        if len(sentence) >= 3:
            sentences.append(sentence)
    return sentences


def heuristic_claims(text: str, prefix: str, max_claims: int = MAX_CLAIMS) -> list[dict]:
    """无模型时的兜底：只做切句和编号，不猜测类型。"""
    claims = []
    for sentence in split_sentences(text):
        claims.append(
            {
                "id": f"{prefix}{len(claims) + 1}",
                "text": sentence,
                "kind": None,
                "subject": None,
                "predicate": None,
                "object": None,
                "qualifiers": [],
                "method": "heuristic",
            }
        )
        if len(claims) >= max_claims:
            break
    return claims


def _chunks(text: str, size: int = CHUNK_CHARS) -> list[str]:
    """超长文本按段落切块，避免一次请求塞爆上下文。"""
    if len(text) <= size:
        return [text]

    chunks: list[str] = []
    current = ""
    for paragraph in re.split(r"\n\s*\n", text):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        if current and len(current) + len(paragraph) + 2 > size:
            chunks.append(current)
            current = paragraph
        else:
            current = f"{current}\n\n{paragraph}" if current else paragraph
    if current:
        chunks.append(current)
    return chunks


def _extract_with_llm(text: str, prefix: str, language: str, max_claims: int) -> list[dict]:
    raw_claims: list[dict] = []
    for chunk in _chunks(text):
        data = complete_json(_SYSTEM_PROMPT, _USER_TEMPLATE.format(language=language, text=chunk))
        raw_claims.extend(normalize_claims(data, prefix="", max_claims=max_claims))
        if len(raw_claims) >= max_claims:
            break

    # 多块合并后重新编号，保证 id 连续且唯一
    merged: list[dict] = []
    seen: set[str] = set()
    for claim in raw_claims:
        if claim["text"].lower() in seen:
            continue
        seen.add(claim["text"].lower())
        claim["id"] = f"{prefix}{len(merged) + 1}"
        merged.append(claim)
        if len(merged) >= max_claims:
            break
    return merged


def extract_claims(
    text: str,
    *,
    prefix: str = "S",
    language: Optional[str] = None,
    max_claims: int = MAX_CLAIMS,
    use_llm: bool = True,
) -> list[dict]:
    """抽取原子主张。

    参数
    ----
    text       待分析文本
    prefix     编号前缀，原文用 "S"，译文用 "T"
    language   语言提示（"zh" / "en"），留空则由模型自行判断
    use_llm    False 时强制走启发式，供测试和离线演示使用

    返回 list[dict]，字段见模块说明。模型不可用时返回 method="heuristic" 的结果，
    调用方可以用它区分"模型判断"和"规则切分"。
    """
    stripped = (text or "").strip()
    if not stripped:
        return []

    if use_llm and is_available():
        try:
            claims = _extract_with_llm(stripped, prefix, language or "未指定", max_claims)
            if claims:
                return claims
        except LLMError:
            # 失败即降级，但不能把降级结果伪装成模型结论
            pass

    return heuristic_claims(stripped, prefix, max_claims)


def extract_pair(
    source_text: str,
    translated_text: str,
    *,
    source_language: Optional[str] = None,
    target_language: Optional[str] = None,
    max_claims: int = MAX_CLAIMS,
    use_llm: bool = True,
) -> tuple[list[dict], list[dict]]:
    """一次抽取原文与译文两侧，返回 (source_claims, target_claims)。"""
    source_claims = extract_claims(
        source_text,
        prefix="S",
        language=source_language,
        max_claims=max_claims,
        use_llm=use_llm,
    )
    target_claims = extract_claims(
        translated_text,
        prefix="T",
        language=target_language,
        max_claims=max_claims,
        use_llm=use_llm,
    )
    return source_claims, target_claims
