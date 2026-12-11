"""claim_extractor 的离线测试：不联网，不花钱。

覆盖的是"代码契约"——编号规则、字段形状、非法输入的丢弃、以及无模型时的兜底行为。
prompt 的质量无法在这里验证，那需要人工抽检真实样本。
"""

from __future__ import annotations

from src.claim_extractor import (
    CLAIM_KINDS,
    extract_claims,
    extract_pair,
    heuristic_claims,
    normalize_claims,
    split_sentences,
)

SAMPLE_ZH = "该研究于2024年发布，纳入120名参与者。研究团队表示，结果仍需在更大样本中验证。"


def test_empty_text_returns_empty_list():
    assert extract_claims("") == []
    assert extract_claims("   ") == []


def test_split_sentences_keeps_chinese_punctuation():
    sentences = split_sentences(SAMPLE_ZH)
    assert len(sentences) == 2
    assert sentences[0].endswith("。")
    assert "120名参与者" in sentences[1] or "120名参与者" in sentences[0]


def test_heuristic_ids_and_method():
    claims = heuristic_claims(SAMPLE_ZH, prefix="S")
    assert [c["id"] for c in claims] == ["S1", "S2"]
    assert all(c["method"] == "heuristic" for c in claims)
    assert all(c["kind"] is None for c in claims)


def test_heuristic_uses_given_prefix():
    claims = heuristic_claims("The study was published in 2024. It included 120 participants.", prefix="T")
    assert claims[0]["id"].startswith("T")


def test_extract_claims_without_llm_never_calls_model():
    claims = extract_claims(SAMPLE_ZH, use_llm=False)
    assert claims
    assert all(c["method"] == "heuristic" for c in claims)


def test_max_claims_is_enforced():
    text = "。".join(f"第{i}条陈述" for i in range(1, 51)) + "。"
    claims = extract_claims(text, use_llm=False, max_claims=5)
    assert len(claims) == 5


def test_normalize_reassigns_ids_and_filters_bad_kind():
    raw = {
        "claims": [
            {"text": "该研究于2024年发布。", "kind": "fact"},
            {"text": "纳入120名参与者。", "kind": "Numeric"},
            {"text": "结果仍需验证。", "kind": "胡说八道"},
        ]
    }
    claims = normalize_claims(raw, prefix="S")
    assert [c["id"] for c in claims] == ["S1", "S2", "S3"]
    assert claims[1]["kind"] == "numeric"       # 大小写归一
    assert claims[2]["kind"] == "fact"          # 非法值降级，不抛错
    assert all(c["kind"] in CLAIM_KINDS for c in claims)


def test_normalize_drops_empty_and_duplicate_claims():
    raw = {
        "claims": [
            {"text": "该研究于2024年发布。", "kind": "fact"},
            {"text": "  ", "kind": "fact"},
            {"text": "该研究于2024年发布。", "kind": "fact"},
            "not-a-dict",
            {"text": "A", "kind": "fact"},
        ]
    }
    claims = normalize_claims(raw, prefix="S")
    assert len(claims) == 1
    assert claims[0]["id"] == "S1"


def test_normalize_tolerates_missing_optional_fields():
    claims = normalize_claims({"claims": [{"text": "结果仍需验证。"}]}, prefix="T")
    assert claims[0]["subject"] is None
    assert claims[0]["qualifiers"] == []
    assert claims[0]["method"] == "llm"


def test_normalize_rejects_non_list_payload():
    assert normalize_claims({}, "S") == []
    assert normalize_claims({"claims": "oops"}, "S") == []


def test_extract_pair_numbers_both_sides():
    source, target = extract_pair(
        "该研究于2024年发布。",
        "The study was published in 2024.",
        use_llm=False,
    )
    assert source[0]["id"] == "S1"
    assert target[0]["id"] == "T1"
