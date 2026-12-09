"""Retrieval + coverage evaluation against eval/labels.jsonl.

  python eval/run_retrieval_eval.py [--tune]

Metrics (over fields that have >=1 relevant chunk):
  P@1, P@5, R@3, R@5, and MRR@10 — per method (bm25/dense/hybrid) x query variant (label-only / label+context)
Not-found gate (over all labeled fields, hybrid + context):
  coverage      = fields with docs where gate says found AND a relevant chunk is in the top 3
  false-found   = fields labeled "no doc" where the gate still says found
--tune grid-searches the BM25 / cosine gate thresholds and prints the best setting by balanced accuracy.
"""
import argparse
import itertools
import json
from collections import defaultdict

import numpy as np

from common import METHODS, RESULTS, index, load_fields, load_labels, retrieve, site_thresholds

METRICS = (("P", 1), ("P", 5), ("R", 3), ("R", 5))


def prf(ranked, relevant):
    rel = set(relevant)
    out = {}
    for kind, k in METRICS:
        hits = sum(1 for c in ranked[:k] if c in rel)
        out[f"{kind}@{k}"] = hits / k if kind == "P" else hits / len(rel)
    rr = 0.0
    for i, c in enumerate(ranked[:10], 1):
        if c in rel:
            rr = 1.0 / i
            break
    out["MRR"] = rr
    return out


def evaluate(fields, labels):
    rows, table = [], defaultdict(list)
    for r in fields:
        lab = labels[r["field_id"]]
        idx = index.load(r["site"])
        for use_ctx, m in itertools.product((False, True), METHODS):
            res = retrieve.search(idx, r["field"], method=m, k=10, use_context=use_ctx,
                                  thresholds=site_thresholds(r["site"]))
            if res.method != m:
                continue
            ranked = [h.chunk["id"] for h in res.hits]
            variant = f"{m}{'+ctx' if use_ctx else ''}"
            row = {"field_id": r["field_id"], "site": r["site"], "variant": variant, "found": res.found,
                   "no_doc": lab["no_doc"], "ranked": ranked, **res.debug}
            if not lab["no_doc"]:
                row.update(prf(ranked, lab["relevant"]))
                table[variant].append(row)
            rows.append(row)
    return rows, table


def summarize(table):
    out = {}
    for variant, rows in table.items():
        keys = [k for k in rows[0] if k.startswith(("P@", "R@", "MRR"))]
        out[variant] = {k: round(float(np.mean([r[k] for r in rows])), 3) for k in keys}
        out[variant]["n"] = len(rows)
    return out


def gate_metrics(rows, variant="hybrid+ctx"):
    rs = [r for r in rows if r["variant"] == variant]
    if not rs:
        rs = [r for r in rows if r["variant"] == "bm25+ctx"]
    with_doc = [r for r in rs if not r["no_doc"]]
    no_doc = [r for r in rs if r["no_doc"]]
    covered = [r for r in with_doc if r["found"] and r.get("R@3", 0) > 0]
    return {
        "variant": rs[0]["variant"] if rs else variant,
        "fields_with_docs": len(with_doc), "fields_no_doc": len(no_doc),
        "coverage": round(len(covered) / max(len(with_doc), 1), 3),
        "found_rate_with_docs": round(sum(r["found"] for r in with_doc) / max(len(with_doc), 1), 3),
        "false_found_rate": round(sum(r["found"] for r in no_doc) / max(len(no_doc), 1), 3) if no_doc else None,
    }


def tune(rows, variant="hybrid+ctx"):
    rs = [r for r in rows if r["variant"] == variant] or [r for r in rows if r["variant"] == "bm25+ctx"]
    best = None
    for b, cov, cos in itertools.product([0, 4, 6, 8, 10, 12, 15, 18], [0.0, 0.5, 0.67, 1.0],
                                         [0.35, 0.4, 0.45, 0.5, 0.55, 0.6, 0.65, 9.9]):
        def found(r):
            lex = r["top_bm25"] >= b and r["best_label_coverage"] >= cov
            sem = r.get("top_cosine") is not None and r["top_cosine"] >= cos
            return lex or sem
        pos = [found(r) for r in rs if not r["no_doc"]]
        neg = [not found(r) for r in rs if r["no_doc"]]
        if not pos or not neg:
            continue
        bal = (np.mean(pos) + np.mean(neg)) / 2
        if best is None or bal > best[0]:
            best = (bal, {"min_bm25": b, "min_label_coverage": cov, "min_cosine": cos,
                          "tpr": round(float(np.mean(pos)), 3), "tnr": round(float(np.mean(neg)), 3)})
    return best


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tune", action="store_true")
    a = ap.parse_args()
    labels = load_labels()
    fields = [r for r in load_fields() if r["field_id"] in labels]
    if not fields:
        raise SystemExit("No labeled fields. Run eval/label_tool.py first.")
    rows, table = evaluate(fields, labels)
    summary = {
        "n_fields": len(fields),
        "retrieval": summarize(table),
        "gate": gate_metrics(rows),
        "per_site": {s: summarize({v: [r for r in rs if r["site"] == s] for v, rs in table.items()
                                   if any(r["site"] == s for r in rs)}).get("hybrid+ctx")
                     for s in sorted({r["site"] for r in fields})},
    }
    if a.tune:
        bal, th = tune(rows)
        summary["tuned_gate"] = {"balanced_accuracy": round(float(bal), 3), **th}
    (RESULTS / "retrieval.json").write_text(json.dumps(summary, indent=2))
    with open(RESULTS / "retrieval_rows.jsonl", "w") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")

    print(f"Fields: {summary['n_fields']}")
    cols = ["P@1", "P@5", "R@3", "R@5", "MRR"]
    print(f"{'variant':12s} " + " ".join(f"{c:>6s}" for c in cols) + "      n")
    for v in sorted(summary["retrieval"]):
        s = summary["retrieval"][v]
        print(f"{v:12s} " + " ".join(f"{s[c]:6.3f}" for c in cols) + f" {s['n']:6d}")
    print("gate:", summary["gate"])
    if a.tune:
        print("tuned gate:", summary["tuned_gate"])


if __name__ == "__main__":
    main()
