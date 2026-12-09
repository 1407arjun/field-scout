"""Extract field contexts from saved form fixtures -> eval/fields.jsonl.

  python eval/extract_fields.py
Each line: {"field_id", "site", "hostname", "page", "field": {...context...}}
Existing labels are keyed by field_id, so re-running is safe.
"""
import json
from pathlib import Path

from field_context import extract_fields

HERE = Path(__file__).parent
HOSTS = {"github": "github.com", "gitlab": "gitlab.com", "pypi": "pypi.org", "zenodo": "zenodo.org",
         "npm": "www.npmjs.com", "dockerhub": "hub.docker.com", "huggingface": "huggingface.co",
         "readthedocs": "app.readthedocs.org"}


def main():
    rows = []
    for site_dir in sorted((HERE / "fixtures").iterdir()):
        if not site_dir.is_dir():
            continue
        for page in sorted(site_dir.glob("*.html")):
            for f in extract_fields(page.read_text(encoding="utf-8")):
                key = f["name"] or f["id"] or f["label"]
                rows.append({"field_id": f"{site_dir.name}/{page.stem}#{key}", "site": site_dir.name,
                             "hostname": HOSTS.get(site_dir.name, site_dir.name), "page": page.stem, "field": f})
    seen, uniq = set(), []
    for r in rows:
        if r["field_id"] not in seen:
            seen.add(r["field_id"])
            uniq.append(r)
    with open(HERE / "fields.jsonl", "w") as fh:
        for r in uniq:
            fh.write(json.dumps(r) + "\n")
    print(f"{len(uniq)} fields written to {HERE / 'fields.jsonl'}")
    for site in HOSTS:
        print(f"  {site}: {sum(r['site'] == site for r in uniq)}")


if __name__ == "__main__":
    main()
