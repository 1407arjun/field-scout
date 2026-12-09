# Evaluation report

Labeled fields: **222**. Relevance labels are generated automatically by `gpt-oss:120b` (`eval/label_tool.py label`); no manual annotation is involved.

## Retrieval quality (fields with documentation)

| Method | P@1 | P@5 | R@3 | R@5 | MRR | n |
|---|---|---|---|---|---|---|
| bm25 | 0.500 | 0.300 | 0.511 | 0.628 | 0.615 | 196 |
| bm25+ctx | 0.628 | 0.352 | 0.619 | 0.754 | 0.754 | 196 |
| dense | 0.362 | 0.206 | 0.349 | 0.415 | 0.469 | 196 |
| dense+ctx | 0.347 | 0.214 | 0.352 | 0.454 | 0.488 | 196 |
| hybrid | 0.541 | 0.298 | 0.502 | 0.630 | 0.642 | 196 |
| hybrid+ctx | 0.617 | 0.347 | 0.628 | 0.744 | 0.754 | 196 |
| rrf | 0.500 | 0.277 | 0.482 | 0.582 | 0.613 | 196 |
| rrf+ctx | 0.541 | 0.316 | 0.522 | 0.669 | 0.675 | 196 |

`+ctx` = query includes section heading and page title; otherwise label/helper/identifier only.

### Per site (hybrid+ctx)

| Site | P@1 | R@3 | MRR | n |
|---|---|---|---|---|
| dockerhub | 0.857 | 0.731 | 0.889 | 21 |
| github | 0.688 | 0.659 | 0.789 | 32 |
| gitlab | 0.767 | 0.753 | 0.832 | 30 |
| huggingface | 0.462 | 0.600 | 0.659 | 26 |
| npm | 0.318 | 0.557 | 0.560 | 22 |
| pypi | 0.643 | 0.620 | 0.774 | 14 |
| readthedocs | 0.556 | 0.426 | 0.756 | 27 |
| zenodo | 0.625 | 0.667 | 0.755 | 24 |

## Coverage and the "no documentation" gate

- Fields with docs: 196, fields without: 26 (variant hybrid+ctx)
- **Coverage** (gate says found and a relevant passage is in the top 3): **85.2%**
- Found rate on fields with docs: 97.4%
- False-found rate on fields without docs: 80.8%
- Tuned gate thresholds: min_bm25=18, min_label_coverage=0.67, min_cosine=9.9 (TPR 90.8%, TNR 46.2%, balanced acc. 68.5%)

## Explanation accuracy (LLM-as-a-judge)

- Answers written by `qwen3:32b`, judged by `gpt-oss:120b` (independent model)
- Answers by mode: {'llm': 188, 'extractive': 6, 'none': 28}
- Judged LLM answers: 187 (judge errors: 1)
- Mean faithfulness score (1–5): **4.305**
- Fully supported by cited passages: **62.6%**
- Claim-level support rate: 87.2%
- Judged relevant to the field: 100.0%
- Second judge `llama4:16x17b` on the same 185 answers: fully supported 62.2%, mean score 3.573
- Judge agreement on "fully supported": **58.9%** (Cohen's kappa 0.122); scores within 1 point: 58.4%
- End-to-end: answer shown for 182/196 fields with docs (92.9%); "no documentation" shown for 14/26 fields without docs (53.8%).
