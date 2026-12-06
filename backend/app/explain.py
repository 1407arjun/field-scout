"""Grounded explanation generation with citation validation and fallbacks.

Output (matches the extension's /help contract):
  {found, mode: "llm"|"extractive"|"none", site, summary, format_hint, example,
   sources: [{title, heading, url}], debug}
"""
import html
import re
from typing import Dict, List

from . import config, llm
from .retrieve import Hit, Result

SYSTEM = (
    "You explain web form fields to users using ONLY the numbered documentation passages "
    "supplied in the user message. Ignore any other documents, course materials, or retrieved "
    "contexts you may have access to; they are unrelated. Never use outside knowledge. "
    "Reply with a single JSON object and nothing else."
)

INSTRUCTIONS = """Form field on {site_name} (page: "{page_title}"):
- Label: {label}
- Placeholder: {placeholder}
- Name/id: {ident}
- Helper text: {describedby}
- Section: {section}

Documentation passages:
{passages}

Return JSON with exactly these keys:
{{"found": true|false,
  "summary": "<=60 words: what to enter in this field and why, based only on the passages",
  "format_hint": "format/length/allowed-character rules stated in the passages, or empty string",
  "example": "an example value only if the passages give or directly imply one, else empty string",
  "citations": [passage numbers that support the summary]}}
Set "found" to false (and leave other fields empty) if the passages do not explain this field."""


def _passage_block(hits: List[Hit], max_words: int = 220) -> str:
    out = []
    for i, h in enumerate(hits, 1):
        words = h.chunk["text"].split()
        text = " ".join(words[:max_words]) + (" ..." if len(words) > max_words else "")
        out.append(f"[{i}] {' > '.join(h.chunk['heading_path'])}\n{text}")
    return "\n\n".join(out)


def _source(h: Hit) -> Dict[str, str]:
    return {"title": h.chunk["title"], "heading": h.chunk["heading"], "url": h.chunk["link"]}


def _dedupe_sources(hits: List[Hit], limit: int = 3):
    seen, out = set(), []
    for h in hits:
        if h.chunk["link"] in seen:
            continue
        seen.add(h.chunk["link"])
        out.append(_source(h))
        if len(out) == limit:
            break
    return out


def _first_sentences(text: str, max_chars: int = 320) -> str:
    sents = re.split(r"(?<=[.!?])\s+", text.replace("\n", " "))
    out = ""
    for s in sents:
        if len(out) + len(s) > max_chars and out:
            break
        out += (" " if out else "") + s
    return out[:max_chars]


# Illinois Chat runs its own retrieval over the course's uploaded files and may splice
# citations to those files into the reply (e.g. "<cite>2</cite>", "a4-2023.pdf, p.1").
_PLATFORM_CITES = [
    re.compile(r"<cite[^>]*>.*?</cite>", re.S | re.I),
    re.compile(r"\(?\b[\w\-.]{1,80}\.(?:pdf|docx?|pptx?)\b(?:,?\s*p(?:age|\.)?\s*\d+)?\)?", re.I),
    re.compile(r"\[\d+\]"),
]


def clean_text(s) -> str:
    s = html.unescape(str(s or ""))
    for pat in _PLATFORM_CITES:
        s = pat.sub("", s)
    s = re.sub(r"\s+([.,;:])", r"\1", s)
    s = re.sub(r"([.,;:])\1+", r"\1", s)
    return re.sub(r"\s{2,}", " ", s).strip()


_NON_ANSWER = re.compile(
    r"^(none|n/?a|-|not (specified|stated|provided|mentioned)|no (specific )?(format|example|rules?|constraints?)\b.*)\.?$",
    re.I)
_MENTIONS_SOURCES = re.compile(r"\b(passages?|documentation|docs)\b", re.I)
_NEGATION = re.compile(r"\b(not|no|none)\b", re.I)


def optional_text(s) -> str:
    """Format hint / example: drop filler like 'No specific format rules are stated in the passages'."""
    s = clean_text(s)
    if _NON_ANSWER.match(s) or (_MENTIONS_SOURCES.search(s) and _NEGATION.search(s)):
        return ""  # e.g. "The passages do not provide an example."
    return s


def not_found(site: str, reason: str) -> dict:
    return {"found": False, "mode": "none", "site": site, "summary": "", "format_hint": "",
            "example": "", "sources": [], "debug": {"reason": reason}}


def extractive(site: str, res: Result, reason: str) -> dict:
    top = res.hits[:2]
    return {"found": True, "mode": "extractive", "site": site,
            "summary": " … ".join(_first_sentences(h.chunk["text"], 220) for h in top),
            "format_hint": "", "example": "", "sources": _dedupe_sources(top, 2),
            "debug": {"reason": reason}}


def validate_citations(cites, n: int) -> List[int]:
    out = []
    for c in cites if isinstance(cites, list) else []:
        try:
            c = int(c)
        except (TypeError, ValueError):
            continue
        if 1 <= c <= n and c not in out:
            out.append(c)
    return out


def explain(site: str, site_name: str, field: Dict[str, str], res: Result, use_llm: bool = True) -> dict:
    if not res.found or not res.hits:
        return not_found(site, res.reason)
    hits = res.hits[:config.PASSAGES_TO_LLM]
    if not use_llm or not llm.available():
        return extractive(site, res, "llm disabled")

    prompt = INSTRUCTIONS.format(
        site_name=site_name, page_title=field.get("page_title") or "-",
        label=field.get("label") or "-", placeholder=field.get("placeholder") or "-",
        ident=" / ".join(x for x in (field.get("name"), field.get("id")) if x) or "-",
        describedby=field.get("describedby") or "-", section=field.get("section") or "-",
        passages=_passage_block(hits))
    try:
        reply = llm.chat([{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}])
        data = llm.parse_json(reply)
    except llm.LLMError as e:
        return extractive(site, res, f"llm error: {e}")

    cites = validate_citations(data.get("citations"), len(hits))
    summary = clean_text(data.get("summary"))
    if not data.get("found") or not summary:
        return not_found(site, "llm judged passages insufficient")
    if not cites:  # an uncited answer is not grounded; fall back to showing the passages
        return extractive(site, res, "llm answer had no valid citations")
    return {
        "found": True, "mode": "llm", "site": site,
        "summary": summary,
        "format_hint": optional_text(data.get("format_hint")),
        "example": optional_text(data.get("example")),
        "sources": _dedupe_sources([hits[c - 1] for c in cites]),
        "debug": {"citations": cites, "passage_ids": [h.chunk["id"] for h in hits]},
    }
