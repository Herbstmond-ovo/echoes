import re

from .llm_client import request_json


SYSTEM_PROMPT = (
    "你是跨语言信息分析助手。把输入文本拆成尽可能原子化、可与另一文本比较的事实主张或观点。"
    "保留数字、日期、否定、因果、条件、来源归属和限定语。不要判断主张真假。"
    "仅返回 JSON 对象，格式为 {claims:[{text,kind,subject,predicate,object,qualifiers}]}。"
)


def _fallback_sentences(text):
    parts = re.split(r"(?<=[。！？!?；;])|(?<=\.)\s+|[\r\n]+", text.strip())
    sentences = []
    for part in parts:
        sentence = re.sub(r"^\s*(?:[-*•]\s+|>\s*)", "", part).strip()
        if sentence:
            sentences.append(sentence)
    return sentences


def extract_claims(text, prefix="S"):
    """Extract normalized claims; use sentence splitting if no model result is available."""
    text = (text or "").strip()
    if not text:
        return []

    result = None
    try:
        result = request_json(
            SYSTEM_PROMPT,
            "请分析以下文本并抽取主张。尽可能拆分为原子主张。\n\n文本：\n" + text,
        )
    except Exception:
        result = None

    if isinstance(result, dict) and isinstance(result.get("claims"), list):
        claims = []
        for item in result["claims"]:
            if isinstance(item, str):
                item = {"text": item}
            if not isinstance(item, dict):
                continue
            claim_text = str(item.get("text", item.get("claim", ""))).strip()
            if not claim_text:
                continue
            kind = str(item.get("kind", "unknown")).strip().lower()
            if kind not in {"fact", "opinion", "mixed", "unknown"}:
                kind = "unknown"
            claims.append(
                {
                    "id": f"{prefix}{len(claims) + 1}",
                    "text": claim_text,
                    "kind": kind,
                    "subject": str(item.get("subject", "")).strip(),
                    "predicate": str(item.get("predicate", "")).strip(),
                    "object": str(item.get("object", "")).strip(),
                    "qualifiers": item.get("qualifiers", []),
                    "method": "llm",
                }
            )
        if claims:
            return claims

    return [
        {
            "id": f"{prefix}{index}",
            "text": sentence,
            "kind": "unknown",
            "subject": "",
            "predicate": "",
            "object": "",
            "qualifiers": [],
            "method": "heuristic",
        }
        for index, sentence in enumerate(_fallback_sentences(text), start=1)
    ]
