"""claim_extractor 的离线测试：不联网，不花钱。

覆盖的是"代码契约"——编号规则、字段形状、非法输入的丢弃、以及无模型时的兜底行为。
prompt 的质量无法在这里验证，那需要人工抽检真实样本。
"""

from __future__ import annotations

from src.llm_client import LLMError
from src.claim_extractor import (
    CLAIM_KINDS,
    drop_contained,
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
    assert len(claims) == 2


def test_split_sentences_handles_english_periods_and_decimals():
    sentences = split_sentences("The study was published in 2024. It included 120 participants.")
    assert len(sentences) == 2
    assert sentences[0].endswith(".")

    decimal = split_sentences("The rate was 3.14. It rose later.")
    assert len(decimal) == 2
    assert decimal[0] == "The rate was 3.14."


def test_split_sentences_keeps_common_abbreviations():
    sentences = split_sentences("Dr. Smith led the study. It was published.")
    assert len(sentences) == 2
    assert sentences[0] == "Dr. Smith led the study."


def test_chunks_hard_splits_oversized_paragraph():
    from src.claim_extractor import _chunks

    text = "x" * 2500
    chunks = _chunks(text, size=2000)
    assert len(chunks) == 2
    assert all(len(chunk) <= 2000 for chunk in chunks)
    assert "".join(chunks) == text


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


def test_drop_contained_removes_nested_claim():
    """引述句和被引述内容被拆成两条时，只保留更完整的那条。"""
    claims = [
        {"id": "S1", "text": "研究团队表示，结果仍需在更大样本中验证。", "kind": "attribution"},
        {"id": "S2", "text": "结果仍需在更大样本中验证。", "kind": "stance"},
        {"id": "S3", "text": "该研究于2024年发布。", "kind": "numeric"},
    ]
    kept = drop_contained(claims, prefix="S")
    assert [c["text"] for c in kept] == [
        "研究团队表示，结果仍需在更大样本中验证。",
        "该研究于2024年发布。",
    ]
    assert [c["id"] for c in kept] == ["S1", "S2"]


def test_drop_contained_keeps_independent_claims():
    assert drop_contained([], prefix="T") == []
    claims = [
        {"id": "T1", "text": "The study was published in 2024.", "kind": "numeric"},
        {"id": "T2", "text": "It included 120 participants.", "kind": "numeric"},
    ]
    assert len(drop_contained(claims, prefix="T")) == 2


def test_extract_claims_warns_when_model_fails(monkeypatch, capsys):
    """模型调用失败时必须留下痕迹，不能悄悄降级。"""
    from src import claim_extractor

    def boom(*args, **kwargs):
        raise LLMError("模拟的调用失败")

    monkeypatch.setattr(claim_extractor, "is_available", lambda: True)
    monkeypatch.setattr(claim_extractor, "complete_json", boom)

    claims = extract_claims(SAMPLE_ZH)
    assert all(c["method"] == "heuristic" for c in claims)
    err = capsys.readouterr().err
    assert "降级" in err
    assert "模拟的调用失败" in err


def test_extract_claims_stays_silent_when_llm_disabled(capsys):
    """显式关闭模型时不该报警——那不是失败，是选择。"""
    extract_claims(SAMPLE_ZH, use_llm=False)
    assert capsys.readouterr().err == ""


def test_extract_claims_warns_when_key_is_missing(monkeypatch, capsys):
    from src import claim_extractor

    monkeypatch.setattr(claim_extractor, "is_available", lambda: False)
    claims = extract_claims(SAMPLE_ZH)
    assert all(claim["method"] == "heuristic" for claim in claims)
    err = capsys.readouterr().err
    assert "未配置 OPENAI_API_KEY" in err

