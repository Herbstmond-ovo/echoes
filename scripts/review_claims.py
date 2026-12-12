"""批量跑主张抽取，生成方便人工核对的对照表。

用途
----
`data/sample.csv` 只有一条样本，证明不了抽取质量。这个脚本吃一个带
`source_text` / `translated_text` 两列的 CSV（见 `data/validation_samples.csv`），
把每一对文本的主张抽取结果打印成 Markdown，供人工逐条判断：

- 该拆的有没有拆开（原子性）
- 有没有漏掉重要信息（召回）
- 有没有把同一条信息拆成两条（重复）
- kind 标得对不对

判断结果请写进 `docs/extraction_quality.md`，那是研究报告里
「信息抽取质量分析」一节的素材。

用法
----
    python scripts/review_claims.py data/validation_samples.csv
    python scripts/review_claims.py data/validation_samples.csv --out review.md
    python scripts/review_claims.py data/validation_samples.csv --limit 3 --no-llm

`--no-llm` 强制走启发式分句，用于离线对照，不消耗额度。
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

# 允许从仓库根目录直接运行：python scripts/review_claims.py ...
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.claim_extractor import extract_claims  # noqa: E402
from src.llm_client import is_available  # noqa: E402


def _format_claims(claims: list[dict]) -> list[str]:
    if not claims:
        return ["  - （空）"]
    lines = []
    for claim in claims:
        kind = claim.get("kind") or "—"
        line = f"  - `{claim['id']}` **[{kind}]** {claim['text']}"
        extras = []
        if claim.get("subject"):
            extras.append(f"主体={claim['subject']}")
        if claim.get("object"):
            extras.append(f"客体={claim['object']}")
        if claim.get("qualifiers"):
            extras.append("限定=" + " / ".join(claim["qualifiers"]))
        if extras:
            line += "（" + "，".join(extras) + "）"
        lines.append(line)
    return lines


def render(rows: list[dict], use_llm: bool) -> tuple[str, dict]:
    out = ["# 主张抽取人工核对表", ""]
    out.append(f"- 是否调用模型：{'是' if use_llm else '否（强制启发式）'}")
    out.append(f"- 样本数：{len(rows)}")
    out.append("")
    out.append("> 逐条判断：抽全了吗？切得太粗还是太细？有没有把同一条信息拆成两条？kind 对不对？")
    out.append("")

    stats = {"samples": len(rows), "source": 0, "target": 0, "heuristic": 0}

    for index, row in enumerate(rows, 1):
        source_text = (row.get("source_text") or "").strip()
        target_text = (row.get("translated_text") or "").strip()
        source_claims = extract_claims(source_text, prefix="S", use_llm=use_llm)
        target_claims = extract_claims(target_text, prefix="T", use_llm=use_llm)
        stats["source"] += len(source_claims)
        stats["target"] += len(target_claims)
        stats["heuristic"] += sum(1 for c in source_claims + target_claims if c.get("method") == "heuristic")

        label = row.get("bias_type") or row.get("id") or f"样本{index}"
        note = (row.get("note") or "").strip()

        out.append(f"## {index}. {label}" + (f"（{note}）" if note else ""))
        out.append("")
        out.append(f"**原文**：{source_text}")
        out.append("")
        out.extend(_format_claims(source_claims))
        out.append("")
        out.append(f"**译文**：{target_text}")
        out.append("")
        out.extend(_format_claims(target_claims))
        out.append("")
        out.append(f"主张数：原文 {len(source_claims)} / 译文 {len(target_claims)}")
        out.append("")

    return "\n".join(out), stats


def main() -> int:
    parser = argparse.ArgumentParser(description="批量跑主张抽取，生成人工核对表")
    parser.add_argument("csv_path", help="含 source_text / translated_text 列的 CSV")
    parser.add_argument("--limit", type=int, default=0, help="只处理前 N 条（0 表示全部）")
    parser.add_argument("--out", default="", help="输出 Markdown 路径；留空则打印到终端")
    parser.add_argument("--no-llm", action="store_true", help="强制走启发式，不调用模型")
    args = parser.parse_args()

    path = Path(args.csv_path)
    if not path.exists():
        print(f"找不到文件：{path}", file=sys.stderr)
        return 1

    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    if not rows:
        print("CSV 里没有数据行", file=sys.stderr)
        return 1
    if args.limit > 0:
        rows = rows[: args.limit]

    missing = [name for name in ("source_text", "translated_text") if name not in rows[0]]
    if missing:
        print(f"CSV 缺少必需列：{', '.join(missing)}", file=sys.stderr)
        return 1

    use_llm = not args.no_llm
    if use_llm and not is_available():
        print("提示：没有检测到 OPENAI_API_KEY，将自动降级为启发式分句", file=sys.stderr)

    markdown, stats = render(rows, use_llm)
    header = (
        f"共 {stats['samples']} 条样本，原文主张 {stats['source']} 条、译文主张 {stats['target']} 条；"
        f"其中启发式 {stats['heuristic']} 条"
    )

    if args.out:
        Path(args.out).write_text(markdown, encoding="utf-8")
        print(header)
        print(f"已写入：{args.out}")
    else:
        print(header)
        print()
        print(markdown)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
