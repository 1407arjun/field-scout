# Evaluation report

Labeled fields: **87**. Relevance labels are generated automatically by the LLM (`eval/label_tool.py label`); no manual annotation is involved.

## Retrieval quality (fields with documentation)

| Method | P@1 | P@3 | P@5 | R@3 | R@5 | MRR | n |
|---|---|---|---|---|---|---|---|
| bm25 | 0.575 | 0.374 | 0.290 | 0.536 | 0.644 | 0.674 | 73 |
| bm25+ctx | 0.671 | 0.379 | 0.307 | 0.530 | 0.685 | 0.765 | 73 |
| dense | 0.397 | 0.292 | 0.208 | 0.408 | 0.462 | 0.500 | 73 |
| dense+ctx | 0.397 | 0.260 | 0.222 | 0.380 | 0.491 | 0.535 | 73 |
| hybrid | 0.616 | 0.365 | 0.293 | 0.536 | 0.656 | 0.708 | 73 |
| hybrid+ctx | 0.699 | 0.402 | 0.315 | 0.584 | 0.688 | 0.783 | 73 |
| rrf | 0.521 | 0.352 | 0.252 | 0.505 | 0.568 | 0.634 | 73 |
| rrf+ctx | 0.534 | 0.356 | 0.293 | 0.491 | 0.629 | 0.665 | 73 |

`+ctx` = query includes section heading and page title; otherwise label/helper/identifier only.

### Per site (hybrid+ctx)

| Site | P@1 | R@3 | MRR | n |
|---|---|---|---|---|
| github | 0.696 | 0.549 | 0.785 | 23 |
| gitlab | 0.700 | 0.641 | 0.758 | 20 |
| pypi | 0.667 | 0.542 | 0.747 | 12 |
| zenodo | 0.722 | 0.593 | 0.833 | 18 |

## Coverage and the "no documentation" gate

- Fields with docs: 73, fields without: 14 (variant hybrid+ctx)
- **Coverage** (gate says found and a relevant passage is in the top 3): **83.6%**
- Found rate on fields with docs: 97.3%
- False-found rate on fields without docs: 71.4%
- Tuned gate thresholds: min_bm25=18, min_label_coverage=0.67, min_cosine=9.9 (TPR 87.7%, TNR 42.9%, balanced acc. 65.3%)

## Explanation accuracy (LLM-as-a-judge)

- Answers by mode: {'llm': 74, 'extractive': 1, 'none': 12}
- Judged LLM answers: 74 (judge errors: 0)
- Mean faithfulness score (1–5): **4.622**
- Fully supported by cited passages: **78.4%**
- Claim-level support rate: 91.7%
- Judged relevant to the field: 100.0%
- End-to-end: answer shown for 69/73 fields with docs (94.5%); "no documentation" shown for 8/14 fields without docs (57.1%).
