# Evaluation report

Labeled fields: **87**. Relevance labels are generated automatically by `gpt-oss:120b` (`eval/label_tool.py label`); no manual annotation is involved.

## Retrieval quality (fields with documentation)

| Method | P@1 | P@3 | P@5 | R@3 | R@5 | MRR | n |
|---|---|---|---|---|---|---|---|
| bm25 | 0.589 | 0.402 | 0.290 | 0.617 | 0.712 | 0.675 | 73 |
| bm25+ctx | 0.671 | 0.416 | 0.315 | 0.632 | 0.756 | 0.763 | 73 |
| dense | 0.438 | 0.315 | 0.222 | 0.481 | 0.548 | 0.539 | 73 |
| dense+ctx | 0.384 | 0.260 | 0.216 | 0.394 | 0.506 | 0.519 | 73 |
| hybrid | 0.630 | 0.388 | 0.288 | 0.594 | 0.701 | 0.704 | 73 |
| hybrid+ctx | 0.685 | 0.429 | 0.315 | 0.663 | 0.756 | 0.780 | 73 |
| rrf | 0.575 | 0.365 | 0.258 | 0.568 | 0.638 | 0.657 | 73 |
| rrf+ctx | 0.534 | 0.361 | 0.282 | 0.543 | 0.683 | 0.660 | 73 |

`+ctx` = query includes section heading and page title; otherwise label/helper/identifier only.

### Per site (hybrid+ctx)

| Site | P@1 | R@3 | MRR | n |
|---|---|---|---|---|
| github | 0.667 | 0.635 | 0.761 | 24 |
| gitlab | 0.778 | 0.728 | 0.817 | 18 |
| pypi | 0.583 | 0.585 | 0.736 | 12 |
| zenodo | 0.684 | 0.685 | 0.795 | 19 |

## Coverage and the "no documentation" gate

- Fields with docs: 73, fields without: 14 (variant hybrid+ctx)
- **Coverage** (gate says found and a relevant passage is in the top 3): **82.2%**
- Found rate on fields with docs: 95.9%
- False-found rate on fields without docs: 78.6%
- Tuned gate thresholds: min_bm25=0, min_label_coverage=0.67, min_cosine=9.9 (TPR 98.6%, TNR 35.7%, balanced acc. 67.2%)

## Explanation accuracy (LLM-as-a-judge)

- Answers written by `qwen3:32b`, judged by `gpt-oss:120b` (independent model)
- Answers by mode: {'llm': 75, 'extractive': 0, 'none': 12}
- Judged LLM answers: 75 (judge errors: 0)
- Mean faithfulness score (1–5): **4.373**
- Fully supported by cited passages: **65.3%**
- Claim-level support rate: 88.7%
- Judged relevant to the field: 100.0%
- Second judge `llama4:16x17b` on the same 75 answers: fully supported 54.7%, mean score 3.307
- Judge agreement on "fully supported": **62.7%** (Cohen's kappa 0.231); scores within 1 point: 60.0%
- End-to-end: answer shown for 68/73 fields with docs (93.2%); "no documentation" shown for 7/14 fields without docs (50.0%).
