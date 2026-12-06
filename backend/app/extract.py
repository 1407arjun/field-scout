"""HTML -> list of sections with heading hierarchy and anchors.

Each section: {"title", "url", "anchor", "heading_path": [h1, h2, ...], "paragraphs": [str]}
Uses BeautifulSoup to keep heading anchors (needed for deep links); falls back
to trafilatura's plain text when the DOM walk yields almost nothing.
"""
import hashlib
import re

from bs4 import BeautifulSoup, NavigableString, Tag

HEADINGS = {"h1": 1, "h2": 2, "h3": 3, "h4": 4}
BLOCKS = {"p", "li", "pre", "td", "th", "dt", "dd", "blockquote", "figcaption", "summary"}
DROP = ["script", "style", "noscript", "nav", "header", "footer", "aside", "form", "svg",
        "button", "iframe", "template"]
DROP_SELECTORS = ['[role="navigation"]', '[role="banner"]', '[role="contentinfo"]', '[aria-hidden="true"]',
                  ".sidebar", ".toc", "#toc", ".breadcrumb", ".breadcrumbs", ".feedback"]


# Headings whose content is navigation/boilerplate rather than documentation.
SKIP_HEADINGS = {"in this article", "on this page", "table of contents", "contents", "further reading",
                 "help and support", "was this page helpful?", "related topics", "related articles",
                 "feedback", "help us improve this page"}


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _heading_text(h: Tag) -> str:
    return _clean(re.sub(r"[¶#🔗]", " ", h.get_text(" ")))


def slugify(text: str) -> str:
    s = re.sub(r"[^\w\s-]", "", text.lower()).strip()
    return re.sub(r"[\s_]+", "-", s)


def _anchor_for(h: Tag) -> str:
    if h.get("id"):
        return h["id"]
    for a in h.find_all(["a", "span"], id=True):
        return a["id"]
    a = h.find("a", href=re.compile(r"^#"))
    if a:
        return a["href"][1:]
    parent = h.parent
    if parent is not None and parent.name in ("section", "div") and parent.get("id"):
        return parent["id"]
    return slugify(h.get_text(" "))


def _main(soup: BeautifulSoup) -> Tag:
    for sel in ["main", "article", '[role="main"]', "#main-content", ".markdown-body", ".content", "body"]:
        el = soup.select_one(sel)
        if el and len(el.get_text(" ", strip=True)) > 200:
            return el
    return soup.body or soup


def _has_block_child(el: Tag) -> bool:
    return any(isinstance(c, Tag) and (c.name in BLOCKS or c.name in HEADINGS) for c in el.descendants)


def extract_sections(html: str, url: str):
    soup = BeautifulSoup(html, "lxml")
    title = _clean(soup.title.get_text()) if soup.title else url
    title = re.split(r"\s+[-|–]\s+", title)[0] or title
    main = _main(soup)
    for t in main.find_all(DROP):
        t.decompose()
    for sel in DROP_SELECTORS:
        for t in main.select(sel):
            t.decompose()

    sections, stack, skip_level = [], [], None
    current = {"title": title, "url": url, "anchor": "", "heading_path": [title], "paragraphs": []}

    for el in main.descendants:
        if not isinstance(el, Tag):
            continue
        if el.name in HEADINGS:
            text = _heading_text(el)
            if not text:
                continue
            level = HEADINGS[el.name]
            if current["paragraphs"]:
                sections.append(current)
            if level == 1:
                title = text  # the page's own h1 is the most precise title
                stack = []
            if skip_level is not None and level <= skip_level:
                skip_level = None
            if text.lower() in SKIP_HEADINGS:
                skip_level = level
            stack = [s for s in stack if s[0] < level] + [(level, text)]
            path = [title] + [h for lvl, h in stack if lvl > 1]
            path = [h for i, h in enumerate(path) if i == 0 or h.lower() != path[i - 1].lower()]
            current = {"title": title, "url": url, "anchor": "" if level == 1 else _anchor_for(el),
                       "heading_path": path, "paragraphs": []}
        elif skip_level is not None:
            continue
        elif el.name in BLOCKS:
            if _has_block_child(el):
                text = _own_inline_text(el)  # e.g. "<li>Intro text<ul>...</ul></li>"
            else:
                text = _clean(el.get_text(" "))
            if len(text) >= 3:
                current["paragraphs"].append(text)
    if current["paragraphs"]:
        sections.append(current)

    if sum(len(" ".join(s["paragraphs"])) for s in sections) < 40:
        try:
            import trafilatura
            text = trafilatura.extract(html) or ""
        except Exception:
            text = ""
        paras = [_clean(p) for p in text.split("\n") if _clean(p)]
        if paras:
            sections = [{"title": title, "url": url, "anchor": "", "heading_path": [title], "paragraphs": paras}]
    return title, sections


def _own_inline_text(el: Tag) -> str:
    """Text of `el` excluding nested block/heading elements."""
    parts = []
    for c in el.children:
        if isinstance(c, NavigableString):
            parts.append(str(c))
        elif isinstance(c, Tag) and c.name not in BLOCKS and c.name not in HEADINGS \
                and c.name not in ("ul", "ol", "table", "dl", "div", "section"):
            parts.append(c.get_text(" "))
    return _clean(" ".join(parts))


def content_hash(html: str, url: str) -> str:
    """Fingerprint of a page's extracted documentation text (ignores markup, nav and scripts),
    so cosmetic changes like new asset hashes or tracking IDs don't count as doc changes."""
    _, sections = extract_sections(html, url)
    text = "\n".join(" > ".join(s["heading_path"]) + "\n" + "\n".join(s["paragraphs"]) for s in sections)
    return hashlib.sha1(text.encode("utf-8")).hexdigest()
