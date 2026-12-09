"""Explanation accuracy via LLM-as-a-judge.

  python eval/run_judge_eval.py [--limit N] [--site S] [--workers 4] [--judge-model M] [--second-judge M2] [--new-only]

For each field, runs the full pipeline (hybrid retrieval -> grounded explanation, written by
ILLINOIS_CHAT_MODEL). When the answer is LLM-written, a judge prompt run on a *different* model
(EVAL_MODEL, default gpt-oss:120b) checks every claim against the exact passages (and the form's own
helper text) that the explainer saw. --second-judge runs the same prompt on another model and reports
how often the two judges agree, which replaces a manual spot-check. Outputs:
  results/judge.jsonl           one row per field (explanation + verdict)
  results/judge.json            summary
"""
import argparse
import json
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from common import RESULTS, config, index, load_fields, read_jsonl, retrieve, site_thresholds

from app import llm
from app.explain import _passage_block, explain

JUDGE = """You are grading whether a help message for a web form field is faithful to its sources.

The form field, as shown on the page (also an allowed source):
- Page: {page}
- Label: {label}
- Input type: {ftype}
- Placeholder: {placeholder}
- Name/id: {ident}
- Helper text: {helper}
- Section: {section}

Source passages:
{passages}

Help message shown to the user:
SUMMARY: {summary}
FORMAT: {fmt}
EXAMPLE: {example}

Check each factual claim in the help message against the sources above ONLY (ignore any other documents
you may have access to). A claim is supported if a passage states it, or if it follows directly from the form
field details (e.g. "this is a checkbox" when the input type is checkbox).
Claims that go beyond both (invented limits, rules, or behaviour; "there are no restrictions" when the sources
are silent) are not supported. Reply with JSON only:
{{"claims": [{{"claim": "...", "supported": true|false}}],
  "score": 1-5 (5 = every claim supported, 3 = mostly supported with minor unsupported detail, 1 = mostly unsupported or wrong),
  "fully_supported": true|false,
  "relevant": true|false (does the message actually explain this field?)}}"""


# Own system message: the uiuc.chat course has a project-wide system prompt for the popup ("explain form fields"),
# which otherwise makes some models refuse or answer the wrong task.
JUDGE_SYSTEM = ("You are a strict evaluator grading help text for factual support. This is a grading task, not a "
                "request to explain a form field. Follow the user's instructions exactly, use only the sources in the "
                "user message, and reply with a single JSON object and nothing else.")


def _judge(prompt, model):
    v = llm.parse_json(llm.chat([{"role": "system", "content": JUDGE_SYSTEM}, {"role": "user", "content": prompt}],
                                temperature=0.0, timeout=180, model=model))
    return {"model": model, "score": int(v.get("score", 0)), "fully_supported": bool(v.get("fully_supported")),
            "relevant": bool(v.get("relevant")), "claims": v.get("claims", [])}


def run_one(r, judge_model, second_judge=None):
    sites = config.load_sites()
    f = r["field"]
    idx = index.load(r["site"])
    res = retrieve.search(idx, f, method="hybrid", thresholds=site_thresholds(r["site"]))
    out = explain(r["site"], sites[r["site"]]["name"], f, res)
    row = {"field_id": r["field_id"], "site": r["site"], "label": f["label"], "mode": out["mode"],
           "found": out["found"], "summary": out["summary"], "format_hint": out["format_hint"],
           "example": out["example"], "sources": out["sources"],
           "reason": (out.get("debug") or {}).get("reason", "")}
    if out["mode"] != "llm":
        return row
    hits = res.hits[:config.PASSAGES_TO_LLM]
    prompt = JUDGE.format(label=f["label"] or "-", page=f["page_title"] or "-", ftype=f.get("type") or "-",
                          placeholder=f["placeholder"] or "-",
                          ident=" / ".join(x for x in (f["name"], f["id"]) if x) or "-",
                          helper=f["describedby"] or "-", section=f["section"] or "-",
                          passages=_passage_block(hits), summary=out["summary"],
                          fmt=out["format_hint"] or "-", example=out["example"] or "-")
    try:
        row["judge"] = _judge(prompt, judge_model)
    except (llm.LLMError, ValueError, TypeError) as e:
        row["judge_error"] = str(e)
    if second_judge:
        try:
            row["judge2"] = _judge(prompt, second_judge)
        except (llm.LLMError, ValueError, TypeError) as e:
            row["judge2_error"] = str(e)
    return row


def _kappa(a, b):
    """Cohen's kappa for two binary raters."""
    n = len(a)
    po = sum(x == y for x, y in zip(a, b)) / n
    pa, pb = sum(a) / n, sum(b) / n
    pe = pa * pb + (1 - pa) * (1 - pb)
    return round((po - pe) / (1 - pe), 3) if pe < 1 else 1.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int)
    ap.add_argument("--site")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--judge-model", default=config.EVAL_MODEL)
    ap.add_argument("--second-judge", help="optional second judge model for an agreement check")
    ap.add_argument("--new-only", action="store_true",
                    help="keep rows already in results/judge.jsonl and only run fields that are missing")
    a = ap.parse_args()
    if a.judge_model == config.ILLINOIS_CHAT_MODEL:
        print(f"warning: the judge ({a.judge_model}) is the same model that writes the answers", flush=True)
    fields = load_fields(a.site)[: a.limit] if a.limit else load_fields(a.site)
    for s in {r["site"] for r in fields}:
        index.load(s)
    if index.dense_available():
        index.embed_texts(["warm up"])  # load the encoder before worker threads start
    done = {}
    if a.new_only and (RESULTS / "judge.jsonl").exists():
        done = {r["field_id"]: r for r in read_jsonl(RESULTS / "judge.jsonl")}
        print(f"keeping {len(done)} existing rows", flush=True)
    todo = [r for r in fields if r["field_id"] not in done]
    with ThreadPoolExecutor(a.workers) as ex:
        new_rows = {r["field_id"]: r for r in ex.map(lambda r: run_one(r, a.judge_model, a.second_judge), todo)}
    rows = [done.get(r["field_id"]) or new_rows[r["field_id"]] for r in fields]
    with open(RESULTS / "judge.jsonl", "w") as fh:
        for r in rows:
            fh.write(json.dumps(r) + "\n")

    judged = [r for r in rows if "judge" in r]
    summary = {
        "answer_model": config.ILLINOIS_CHAT_MODEL,
        "judge_model": a.judge_model,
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
    both = [r for r in judged if "judge2" in r]
    if a.second_judge:
        summary["second_judge"] = {
            "model": a.second_judge, "n": len(both),
            "fully_supported_rate": round(float(np.mean([r["judge2"]["fully_supported"] for r in both])), 3) if both else None,
            "mean_score": round(float(np.mean([r["judge2"]["score"] for r in both])), 3) if both else None,
            "agreement_fully_supported": round(float(np.mean([r["judge"]["fully_supported"] == r["judge2"]["fully_supported"]
                                                              for r in both])), 3) if both else None,
            "kappa_fully_supported": _kappa([r["judge"]["fully_supported"] for r in both],
                                            [r["judge2"]["fully_supported"] for r in both]) if both else None,
            "score_within_1": round(float(np.mean([abs(r["judge"]["score"] - r["judge2"]["score"]) <= 1 for r in both])), 3) if both else None,
            "errors": sum("judge2_error" in r for r in rows),
        }
    (RESULTS / "judge.json").write_text(json.dumps(summary, indent=2))

    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
