import csv
import io

from .alignment import align_claims
from .claim_extractor import extract_claims
from .evaluator import evaluate
from .report import generate_report


def analyze_document(source_text, translated_text, source_title="", source_url=""):
    source_claims = extract_claims(source_text, prefix="S")
    target_claims = extract_claims(translated_text, prefix="T")
    alignment = align_claims(source_claims, target_claims)
    metadata = {
        "source_title": (source_title or "").strip(),
        "source_url": (source_url or "").strip(),
    }
    evaluation = evaluate(
        source_claims=source_claims,
        target_claims=target_claims,
        alignments=alignment["alignments"],
        traceability_score=alignment.get("traceability_score"),
        traceability_reason=alignment.get("traceability_reason", ""),
        source_metadata=metadata,
    )
    report = generate_report(
        evaluation=evaluation,
        alignments=alignment["alignments"],
        source_claims=source_claims,
        target_claims=target_claims,
        source_metadata=metadata,
    )
    return {
        "source_claims": source_claims,
        "target_claims": target_claims,
        "alignment": alignment,
        "evaluation": evaluation,
        "report": report,
    }


def analyze_batch_csv(csv_content):
    """Analyze a CSV string with source_text and translated_text columns."""
    reader = csv.DictReader(io.StringIO(csv_content))
    required = {"source_text", "translated_text"}
    headers = set(reader.fieldnames or [])
    missing = sorted(required - headers)
    if missing:
        raise ValueError("CSV 缺少必需列：" + ", ".join(missing))

    results = []
    for row_number, row in enumerate(reader, start=1):
        result = analyze_document(
            source_text=row.get("source_text", ""),
            translated_text=row.get("translated_text", ""),
            source_title=row.get("source_title", ""),
            source_url=row.get("source_url", ""),
        )
        evaluation = result["evaluation"]
        dimensions = evaluation["dimensions"]
        results.append(
            {
                "row": row_number,
                "source_title": row.get("source_title", ""),
                "overall_score": evaluation["overall_score"],
                "claim_preservation": dimensions["claim_preservation"]["score"],
                "detail_consistency": dimensions["detail_consistency"]["score"],
                "stance_tone": dimensions["stance_tone"]["score"],
                "traceability": dimensions["traceability"]["score"],
                "alignment_method": result["alignment"]["method"],
                "alignment_count": len(result["alignment"]["alignments"]),
                "report_markdown": result["report"],
            }
        )
    return results
