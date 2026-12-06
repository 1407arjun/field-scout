"""Explanation accuracy via LLM-as-a-judge.

  python eval/run_judge_eval.py [--limit N] [--site S] [--workers 4]

For each field, runs the full pipeline (hybrid retrieval -> grounded explanation). When the
answer is LLM-written, a separate judge prompt checks every claim against the exact passages
(and the form's own helper text) that the explainer saw. Outputs:
  results/judge.jsonl           one row per field (explanation + verdict)
  results/judge.json            summary
"""
import argparse
import json
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from common import RESULTS, config, index, load_fields, retrieve, site_thresholds

from app import llm
from app.explain import _passage_block, explain

JUDGE = """You are grading whether a help message for a web form field is faithful to its sources.

Field: label="{label}", page="{page}"
Form's own helper text (also an allowed source): "{helper}"

Source passages:
{passages}

Help message shown to the user:
SUMMARY: {summary}
FORMAT: {fmt}
EXAMPLE: {example}

Check each factual claim in the help message against the sources above ONLY (ignore any other documents
you may have access to). Reply with JSON only:
{{"claims": [{{"claim": "...", "supported": true|false}}],
  "score": 1-5 (5 = every claim supported, 3 = mostly supported with minor unsupported detail, 1 = mostly unsupported or wrong),
  "fully_supported": true|false,
  "relevant": true|false (does the message actually explain this field?)}}"""


def run_one(r):
    sites = config.load_sites()
    f = r["field"]
    idx = index.load(r["site"])
    res = retrieve.search(idx, f, method="hybrid", thresholds=site_thresholds(r["site"]))
    out = explain(r["site"], sites[r["site"]]["name"], f, res)
    row = {"field_id": r["field_id"], "site": r["site"], "label": f["label"], "mode": out["mode"],
           "found": out["found"], "summary": out["summary"], "format_hint": out["format_hint"],
           "example": out["example"], "sources": out["sources"]}
    if out["mode"] != "llm":
        return row
    hits = res.hits[:config.PASSAGES_TO_LLM]
    prompt = JUDGE.format(label=f["label"], page=f["page_title"], helper=f["describedby"] or f["placeholder"] or "-",
                          passages=_passage_block(hits), summary=out["summary"],
                          fmt=out["format_hint"] or "-", example=out["example"] or "-")
    try:
        v = llm.parse_json(llm.chat([{"role": "user", "content": prompt}], temperature=0.0, timeout=180))
        row["judge"] = {"score": int(v.get("score", 0)), "fully_supported": bool(v.get("fully_supported")),
                        "relevant": bool(v.get("relevant")), "claims": v.get("claims", [])}
    except (llm.LLMError, ValueError, TypeError) as e:
        row["judge_error"] = str(e)
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int)
    ap.add_argument("--site")
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()
    fields = load_fields(a.site)[: a.limit] if a.limit else load_fields(a.site)
    for s in {r["site"] for r in fields}:
        index.load(s)
    if index.dense_available():
        index.embed_texts(["warm up"])  # load the encoder before worker threads start
    with ThreadPoolExecutor(a.workers) as ex:
        rows = list(ex.map(run_one, fields))
    with open(RESULTS / "judge.jsonl", "w") as fh:
        for r in rows:
            fh.write(json.dumps(r) + "\n")

    judged = [r for r in rows if "judge" in r]
    summary = {
        "n_fields": len(rows),
        "modes": {m: sum(r["mode"] == m for r in rows) for m in ("llm", "extractive", "none")},
        "n_judged": len(judged),
        "mean_score": round(float(np.mean([r["judge"]["score"] for r in judged])), 3) if judged else None,
        "fully_supported_rate": round(float(np.mean([r["judge"]["fully_supported"] for r in judged])), 3) if judged else None,
        "relevant_rate": round(float(np.mean([r["judge"]["relevant"] for r in judged])), 3) if judged else None,
        "claim_support_rate": round(float(np.mean([c.get("supported", False) for r in judged for c in r["judge"]["claims"]])), 3)
        if any(r["judge"]["claims"] for r in judged) else None,
        "judge_errors": sum("judge_error" in r for r in rows),
    }
    (RESULTS / "judge.json").write_text(json.dumps(summary, indent=2))

    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
