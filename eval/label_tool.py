"""Build relevance labels for eval/fields.jsonl -> eval/labels.jsonl, fully automatically.

    python eval/label_tool.py label [--site github] [--relabel]
  For each field, pools the top candidates of every retrieval method (bm25/dense/hybrid x with/without
  context) and asks the LLM which passages directly help fill the field. An empty list = "no documentation".
    python eval/label_tool.py stats
"""
import argparse
import json
import textwrap

from common import LABELS, index, load_fields, load_labels, pool_candidates, write_jsonl

from app import llm


PRELABEL_PROMPT = """You are building relevance judgments for an information-retrieval evaluation.
A user is filling in a web form field. Decide which documentation passages would directly help them
understand what to enter (meaning, format, constraints, or consequences of the choice). Tangential
mentions do not count. Ignore any other documents or contexts you may have access to.

Field on {site}: label="{label}", section="{section}", page="{page}", help="{help}", placeholder="{ph}"

Passages:
{passages}

Reply with JSON only: {{"relevant": [passage numbers], "reason": "<one sentence>"}}. Use [] if none help."""


def _label_one(r):
        f = r["field"]
        cands = pool_candidates(index.load(r["site"]), f)[:15]
        passages = "\n\n".join(f"[{i}] {' > '.join(c['heading_path'])}\n{textwrap.shorten(c['text'], 700)}"
                               for i, c in enumerate(cands, 1))
        prompt = PRELABEL_PROMPT.format(site=r["site"], label=f["label"], section=f["section"],
                                        page=f["page_title"], help=f["describedby"], ph=f["placeholder"],
                                        passages=passages)
        try:
            data = llm.parse_json(llm.chat([{"role": "user", "content": prompt}], temperature=0.0, timeout=180))
        except llm.LLMError as e:
            print(f"  ! {r['field_id']}: {e}", flush=True)
            return None
        nums = [int(x) for x in data.get("relevant", []) if str(x).isdigit() and 0 < int(x) <= len(cands)]
        rel = [cands[n - 1]["id"] for n in nums]
        return {"field_id": r["field_id"], "site": r["site"], "relevant": rel,
                "no_doc": not rel, "annotator": "llm", "reason": data.get("reason", "")}


def cmd_label(site, relabel=False, workers=4):
    from concurrent.futures import ThreadPoolExecutor, as_completed
    labels = load_labels()
    todo = [r for r in load_fields(site) if relabel or r["field_id"] not in labels]
    for r in todo:  # load indexes (and the encoder) before starting threads
        index.load(r["site"])
    if index.dense_available():
        index.embed_texts(["warm up"])
    with ThreadPoolExecutor(workers) as ex:
        futs = [ex.submit(_label_one, r) for r in todo]
        for i, fut in enumerate(as_completed(futs), 1):
            lab = fut.result()
            if lab:
                labels[lab["field_id"]] = lab
                _save(labels)
                print(f"[{i}/{len(todo)}] {lab['field_id']}: {len(lab['relevant'])} relevant", flush=True)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("cmd", choices=["label", "stats"])
    p.add_argument("--site")
    p.add_argument("--relabel", action="store_true", help="re-label fields that already have a label")
    a = p.parse_args()
    if a.cmd == "label":
        cmd_label(a.site, a.relabel)
    else:
        labs = list(load_labels().values())
        print(json.dumps({"total": len(labs), "no_doc": sum(l["no_doc"] for l in labs)}, indent=2))


if __name__ == "__main__":
    main()
