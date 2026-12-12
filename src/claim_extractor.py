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
import sys
from typing import Any, Optional

from .llm_client import LLMError, complete_json, is_available

CLAIM_KINDS = ("fact", "numeric", "causal", "stance", "attribution")
MAX_CLAIMS = 30
CHUNK_CHARS = 2000

_SYSTEM_PROMPT = """你是跨语言信息分析系统的信息抽取模块。把用户给出的文本拆成若干条"原子主张"。

拆分标准：一条主张 = 一个谓词框架 + 它的论元。
判断要不要拆，只看有没有「不同的谓词」，不看句子里有几个数字：
- 有几个可以各自独立判真假的谓词，就拆成几条。
- 数量、时间、地点、条件、程度都是某个谓词的论元或限定，跟着谓词走，不要单独拆出来。

正例（该拆）：
  "该研究于2024年发布，纳入120名参与者，随访时间为18个月。"
  → 3 条：于2024年发布 / 纳入120名参与者 / 随访18个月（三个谓词）

正例（该拆，英文）：
  "The team published a paper in Nature reporting a new catalytic method that can lower the reaction temperature by about 50 degrees Celsius."
  → 3 条：published a paper / reports a new method / the method can lower the temperature by 50°C（三个谓词）

反例（不要拆）：
  "公司宣布裁员300人，占员工总数的8%。"
  → 2 条：「公司宣布裁员300人」+「裁员占员工总数的8%」
  不要拆成「公司宣布裁员」「裁员300人」「占8%」：前两条属于同一个谓词框架，
  拆开会产生包含关系，下游会把同一条信息重复计分。

来源与元信息：
- 引述链的每一层来源单独成条。例：「据《科学》杂志报道，某实验室主任表示，该材料在低温下仍保持导电性。」
  → 2 条：「据《科学》杂志报道」+「某实验室主任表示，该材料在低温下仍保持导电性」。
  被引述的内容并入离它最近的那层来源，不要再单列。
- 引述链分层只适用于「具名来源 + 报道/表示/称」这类结构。「数据显示」「研究表明」这类
  证据性引导要和它引导的结论合成一条，不单独成条。
- 清单的引导句（如「新规包括三项内容」）不单独成条，只保留后面的具体条目。
- 作者单位、发表载体、资助来源是彼此独立的陈述，不要并进主句。例：
  "The paper was published in Nature by authors from Tsinghua University, with funding from NSFC."
  → 3 条：published in Nature / authors from Tsinghua University / funding from NSFC

其他规则：
1. 保留原文的限定条件（时间、范围、否定、条件、程度），不要改写、不要补充、不要推论。
2. 不要跨句合并信息；不要把事实和评价塞进同一条。
3. text 必须能在原文中找到依据，尽量沿用原文措辞。
4. 同一条信息只能出现在一条主张里：如果某条主张只是另一条主张的组成部分（例如引述句里被引述的那句话），只保留信息更完整的那条，不要重复列出。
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

_SENTENCE_PATTERN = re.compile(
    r"[^。！？!?；;\n]+?(?:[。！？!?；;]+|\.(?!\d)(?=\s|$)|$)"
)
_ABBREVIATIONS = {
    "mr",
    "mrs",
    "ms",
    "dr",
    "prof",
    "sr",
    "jr",
    "st",
    "vs",
    "etc",
    "e.g",
    "i.e",
    "no",
    "fig",
    "al",
    "u.s",
    "u.k",
}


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


_PUNCT_RE = re.compile(r"[\s，。！？、；：“”‘’（）()\[\]【】,.!?;:'\"]+")


def _canonical(text: str) -> str:
    """归一化后用于判断两条主张是否互相包含（去空白、标点，转小写）。"""
    return _PUNCT_RE.sub("", str(text or "")).lower()


def drop_contained(claims: list[dict], prefix: str) -> list[dict]:
    """去掉被更长主张完整包含的重复主张，并重新编号。

    典型场景：模型把「研究团队表示，结果仍需验证」和「结果仍需验证」当成两条。
    下游会把它们分别对齐，同一条信息被重复计分，甚至把其中一条误判成"遗漏"。
    """
    if len(claims) < 2:
        for index, claim in enumerate(claims, 1):
            claim["id"] = f"{prefix}{index}"
        return claims

    canon = [_canonical(claim.get("text", "")) for claim in claims]
    kept: list[dict] = []
    for index, claim in enumerate(claims):
        current = canon[index]
        nested = any(
            other != index and current and current != canon[other] and current in canon[other]
            for other in range(len(claims))
        )
        if not nested:
            kept.append(claim)

    for index, claim in enumerate(kept, 1):
        claim["id"] = f"{prefix}{index}"
    return kept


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


def _is_abbreviation(sentence: str) -> bool:
    """判断句尾的点是否属于 Dr./e.g./U.S. 这类缩写。"""
    stripped = sentence.rstrip()
    if not stripped.endswith("."):
        return False
    match = re.search(r"([A-Za-z.]+)\.$", stripped)
    return bool(match and match.group(1).lower() in _ABBREVIATIONS)


def split_sentences(text: str) -> list[str]:
    """按中英文标点和换行切句，仅用于兜底，不构成跨语言对齐。"""
    sentences: list[str] = []
    for match in _SENTENCE_PATTERN.findall(text or ""):
        sentence = match.strip()
        if not sentence:
            continue
        if sentences and _is_abbreviation(sentences[-1]):
            sentences[-1] = f"{sentences[-1]} {sentence}"
        else:
            sentences.append(sentence)
    return [sentence for sentence in sentences if len(sentence) >= 3]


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


def _hard_split(text: str, size: int) -> list[str]:
    return [text[index : index + size] for index in range(0, len(text), size)]


def _chunks(text: str, size: int = CHUNK_CHARS) -> list[str]:
    """超长文本按段落切块；单段仍超长时按字符硬切，避免整段发送。"""
    if len(text) <= size:
        return [text]

    chunks: list[str] = []
    current = ""
    for paragraph in re.split(r"\n\s*\n", text):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        if len(paragraph) > size:
            if current:
                chunks.append(current)
                current = ""
            chunks.extend(_hard_split(paragraph, size))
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
    并向 stderr 打印一行警告——调用方可以用 method 字段区分"模型判断"和"规则切分"，
    也可以用警告判断这一步是否悄悄降级过。
    """
    stripped = (text or "").strip()
    if not stripped:
        return []

    claims: list[dict] = []
    degraded_reason = ""

    if use_llm:
        if not is_available():
            degraded_reason = "未配置 OPENAI_API_KEY，无法调用抽取模型"
        else:
            try:
                claims = _extract_with_llm(stripped, prefix, language or "未指定", max_claims)
            except LLMError as exc:
                # 失败即降级，但不能把降级结果伪装成模型结论，也不能悄无声息。
                degraded_reason = str(exc) or exc.__class__.__name__
            else:
                if not claims:
                    degraded_reason = "模型返回了 0 条主张"

    if not claims:
        if degraded_reason:
            print(
                "[warn] 模型抽取未生效，已降级为分句（method=heuristic）：" + degraded_reason,
                file=sys.stderr,
            )
        claims = heuristic_claims(stripped, prefix, max_claims)

    # 模型可能把同一条信息拆成"引述句 + 被引述内容"两条，这里去掉被包含的那条
    return drop_contained(claims, prefix)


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
