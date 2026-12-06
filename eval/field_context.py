"""Form-field context extraction (Python port of the extension's content.js rules).

Rules (keep in sync with extension/content.js):
  * Fields: <input> (except hidden/submit/button/reset/image/file), <select>, <textarea>.
    Skipped: aria-hidden or tabindex=-1 text fields (honeypots), type=search, and anything inside
    header/nav/footer/[role=search] (site chrome).
    Radio buttons sharing a name are one field.
  * label: <label for=id> > wrapping <label> (minus control text) > aria-label > aria-labelledby >
           (radio groups) fieldset legend > nearest preceding text.
  * describedby: concatenated text of aria-describedby targets.
  * section: nearest enclosing fieldset legend (when not already the label), else nearest preceding h1-h4.
  * page_title: <title>.
"""
import re
from typing import Dict, List

from bs4 import BeautifulSoup, Tag

SKIP_TYPES = {"hidden", "submit", "button", "reset", "image", "file"}


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def _label_text(label: Tag) -> str:
    clone = BeautifulSoup(str(label), "lxml").find("label")
    for t in clone.find_all(["input", "select", "textarea", "option"]):
        t.decompose()
    return _clean(clone.get_text(" "))


def _preceding_text(el: Tag) -> str:
    for prev in el.find_all_previous(string=True, limit=8):
        t = _clean(prev)
        if t and prev.parent.name not in ("script", "style", "option", "title"):
            return t[:120]
    return ""


def _section(el: Tag, used_legend: str) -> str:
    fs = el.find_parent("fieldset")
    if fs and fs.find("legend"):
        legend = _clean(fs.find("legend").get_text(" "))
        if legend and legend != used_legend:
            return legend
    h = el.find_previous(["h1", "h2", "h3", "h4"])
    return _clean(h.get_text(" ")) if h else ""


def extract_fields(html: str) -> List[Dict[str, str]]:
    soup = BeautifulSoup(html, "lxml")
    page_title = _clean(soup.title.get_text()) if soup.title else ""
    by_id = {t["id"]: t for t in soup.find_all(id=True)}
    labels_for = {}
    for lab in soup.find_all("label", attrs={"for": True}):
        labels_for.setdefault(lab["for"], lab)

    out, seen_radio = [], set()
    for el in soup.find_all(["input", "select", "textarea"]):
        typ = (el.get("type") or ("select" if el.name == "select" else el.name if el.name == "textarea" else "text")).lower()
        if el.name == "input" and typ in SKIP_TYPES:
            continue
        if el.get("aria-hidden") == "true" or "display:none" in (el.get("style") or "").replace(" ", ""):
            continue
        if el.get("tabindex") == "-1" and typ not in ("radio", "checkbox"):
            continue  # honeypot / programmatic-only field
        if typ == "search" or el.find_parent(["header", "nav", "footer"]) or el.find_parent(attrs={"role": "search"}):
            continue  # site chrome (search boxes, language pickers), not the form being filled
        name, fid = el.get("name", ""), el.get("id", "")
        if typ == "radio":
            if name in seen_radio:
                continue
            seen_radio.add(name)

        label, legend_used = "", ""
        if typ == "radio":
            fs = el.find_parent("fieldset")
            if fs and fs.find("legend"):
                label = legend_used = _clean(fs.find("legend").get_text(" "))
        if not label and fid and fid in labels_for:
            label = _label_text(labels_for[fid])
        if not label and el.find_parent("label"):
            label = _label_text(el.find_parent("label"))
        if not label and el.get("aria-label"):
            label = _clean(el["aria-label"])
        if not label and el.get("aria-labelledby"):
            label = " ".join(_clean(by_id[i].get_text(" ")) for i in el["aria-labelledby"].split() if i in by_id)
        if not label:
            label = _preceding_text(el)

        described = " ".join(_clean(by_id[i].get_text(" ")) for i in (el.get("aria-describedby") or "").split()
                             if i in by_id)
        out.append({
            "label": label,
            "placeholder": _clean(el.get("placeholder", "")),
            "name": name, "id": fid, "type": typ,
            "describedby": described,
            "section": _section(el, legend_used),
            "page_title": page_title,
        })
    return out
