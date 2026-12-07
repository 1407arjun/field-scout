"""Combine eval outputs into eval/results/REPORT.md.

  python eval/report.py
"""
import json

from common import RESULTS, load_labels, read_jsonl


def main():
    ret = json.loads((RESULTS / "retrieval.json").read_text()) if (RESULTS / "retrieval.json").exists() else None
    jud = json.loads((RESULTS / "judge.json").read_text()) if (RESULTS / "judge.json").exists() else None
    L = ["# Evaluation report", ""]
    if ret:
        labelers = sorted({str(l.get("annotator")) for l in load_labels().values()})
        L += [f"Labeled fields: **{ret['n_fields']}**. Relevance labels are generated automatically by "
              f"{', '.join(f'`{m}`' for m in labelers)} (`eval/label_tool.py label`); no manual annotation is involved.", ""]
        L += ["## Retrieval quality (fields with documentation)", "",
              "| Method | P@1 | P@3 | P@5 | R@3 | R@5 | MRR | n |", "|---|---|---|---|---|---|---|---|"]
        for v in sorted(ret["retrieval"]):
            s = ret["retrieval"][v]
            L.append(f"| {v} | {s['P@1']:.3f} | {s['P@3']:.3f} | {s['P@5']:.3f} | {s['R@3']:.3f} | "
                     f"{s['R@5']:.3f} | {s['MRR']:.3f} | {s['n']} |")
        L += ["", "`+ctx` = query includes section heading and page title; otherwise label/helper/identifier only.", "",
              "### Per site (hybrid+ctx)", "", "| Site | P@1 | R@3 | MRR | n |", "|---|---|---|---|---|"]
        for site, s in ret["per_site"].items():
            if s:
                L.append(f"| {site} | {s['P@1']:.3f} | {s['R@3']:.3f} | {s['MRR']:.3f} | {s['n']} |")
        g = ret["gate"]
        L += ["", "## Coverage and the \"no documentation\" gate", "",
              f"- Fields with docs: {g['fields_with_docs']}, fields without: {g['fields_no_doc']} (variant {g['variant']})",
              f"- **Coverage** (gate says found and a relevant passage is in the top 3): **{g['coverage']:.1%}**",
              f"- Found rate on fields with docs: {g['found_rate_with_docs']:.1%}",
              f"- False-found rate on fields without docs: "
              + (f"{g['false_found_rate']:.1%}" if g["false_found_rate"] is not None else "n/a")]
        if "tuned_gate" in ret:
            t = ret["tuned_gate"]
            L += [f"- Tuned gate thresholds: min_bm25={t['min_bm25']}, min_label_coverage={t['min_label_coverage']}, "
                  f"min_cosine={t['min_cosine']} (TPR {t['tpr']:.1%}, TNR {t['tnr']:.1%}, balanced acc. {t['balanced_accuracy']:.1%})"]
    if jud:
        L += ["", "## Explanation accuracy (LLM-as-a-judge)", "",
              f"- Answers written by `{jud.get('answer_model', '?')}`, judged by `{jud.get('judge_model', '?')}`"
              + (" (same model: self-evaluation)" if jud.get("answer_model") == jud.get("judge_model") else " (independent model)"),
              f"- Answers by mode: {jud['modes']}",
              f"- Judged LLM answers: {jud['n_judged']} (judge errors: {jud['judge_errors']})",
              f"- Mean faithfulness score (1–5): **{jud['mean_score']}**",
              f"- Fully supported by cited passages: **{jud['fully_supported_rate']:.1%}**" if jud["fully_supported_rate"] is not None else "",
              f"- Claim-level support rate: {jud['claim_support_rate']:.1%}" if jud["claim_support_rate"] is not None else "",
              f"- Judged relevant to the field: {jud['relevant_rate']:.1%}" if jud["relevant_rate"] is not None else ""]
        s2 = jud.get("second_judge")
        if s2 and s2.get("n"):
            L += [f"- Second judge `{s2['model']}` on the same {s2['n']} answers: fully supported {s2['fully_supported_rate']:.1%}, "
                  f"mean score {s2['mean_score']}",
                  f"- Judge agreement on \"fully supported\": **{s2['agreement_fully_supported']:.1%}** "
                  f"(Cohen's kappa {s2['kappa_fully_supported']}); scores within 1 point: {s2['score_within_1']:.1%}"]
        # End-to-end "no documentation" behaviour: retrieval gate + the LLM's own found=false.
        labels = load_labels()
        jrows = [r for r in read_jsonl(RESULTS / "judge.jsonl") if r["field_id"] in labels]
        nd = [r for r in jrows if labels[r["field_id"]]["no_doc"]]
        wd = [r for r in jrows if not labels[r["field_id"]]["no_doc"]]
        if nd and wd:
            L += [f"- End-to-end: answer shown for {sum(r['found'] for r in wd)}/{len(wd)} fields with docs "
                  f"({sum(r['found'] for r in wd) / len(wd):.1%}); \"no documentation\" shown for "
                  f"{sum(not r['found'] for r in nd)}/{len(nd)} fields without docs "
                  f"({sum(not r['found'] for r in nd) / len(nd):.1%})."]
    (RESULTS / "REPORT.md").write_text("\n".join(x for x in L if x is not None) + "\n")
    print((RESULTS / "REPORT.md").read_text())


if __name__ == "__main__":
    main()
