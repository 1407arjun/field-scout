from app import index, retrieve
from app.chunk import chunk_sections
from app.explain import explain, validate_citations
from app.extract import extract_sections
from app.llm import parse_json
from app.text import split_identifier, tokenize

DOC = """<html><head><title>Creating a new repository - Docs</title></head><body>
<nav><a href="/x">Nav junk</a></nav>
<main>
<h1>Creating a new repository</h1>
<p>You can create a new repository on your personal account or any organization.</p>
<h2 id="repository-name">Repository name</h2>
<p>Type a short, memorable name for your repository. Names may contain letters, digits, hyphens, underscores and periods.</p>
<ul><li>Example: hello-world</li></ul>
<h2 id="visibility">Choosing visibility</h2>
<p>Choose public or private visibility. Public repositories are visible to everyone on the internet.</p>
<h3>Internal repositories</h3>
<p>Internal repositories are visible to enterprise members only.</p>
</main><footer>Footer junk</footer></body></html>"""

OTHER = """<html><head><title>Managing SSH keys</title></head><body><main>
<h1>Managing SSH keys</h1><p>An SSH key lets you authenticate without a password. Generate an ed25519 key pair and add the public key.</p>
<h2 id="passphrase">Passphrase</h2><p>Protect your SSH key with a passphrase so a stolen key cannot be used.</p>
</main></body></html>"""


def _idx():
    chunks = []
    for url, html in [("https://docs.example.com/new-repo", DOC), ("https://docs.example.com/ssh", OTHER)]:
        _, secs = extract_sections(html, url)
        chunks += chunk_sections(secs)
    return index.from_chunks("test", chunks)


def test_extract_keeps_headings_and_anchors_and_drops_chrome():
    title, secs = extract_sections(DOC, "https://docs.example.com/new-repo")
    assert title == "Creating a new repository"
    anchors = [s["anchor"] for s in secs]
    assert "repository-name" in anchors and "visibility" in anchors
    internal = [s for s in secs if s["heading_path"][-1] == "Internal repositories"][0]
    assert internal["heading_path"] == ["Creating a new repository", "Choosing visibility", "Internal repositories"]
    text = " ".join(p for s in secs for p in s["paragraphs"])
    assert "Nav junk" not in text and "Footer junk" not in text
    assert internal["anchor"] == "internal-repositories"  # slug fallback


def test_chunks_respect_sections_and_size():
    secs = [{"title": "T", "url": "u", "anchor": "a", "heading_path": ["T"],
             "paragraphs": [("word " * 120).strip() for _ in range(5)]}]
    chunks = chunk_sections(secs, max_words=300)
    assert len(chunks) >= 2
    assert all(c["n_words"] <= 300 for c in chunks)
    assert chunks[0]["link"] == "u#a"
    assert len({c["id"] for c in chunks}) == len(chunks)


def test_tokenize_and_identifiers():
    assert split_identifier("repository_name") == "repository name"
    assert split_identifier("userEmailAddress") == "user Email Address"
    assert tokenize("Enter your Repositories", drop_generic=True) == ["repository"]


def test_build_query_weights_label_and_dedupes_identifier():
    q = retrieve.build_query({"label": "Repository name", "name": "repository[name]", "id": "repo-desc"})
    assert q.tokens.count("repository") == 2 and q.tokens.count("name") == 2
    assert "repo" in q.tokens and q.tokens.count("repository") == 2
    assert q.label_tokens == ["repository", "name"]


def test_unlabeled_field_uses_identifier():
    q = retrieve.build_query({"name": "ssh_passphrase"})
    assert q.label_tokens == ["ssh", "passphrase"]


def test_bm25_ranks_relevant_section_first():
    res = retrieve.search(_idx(), {"label": "Repository name"}, method="bm25",
                          thresholds={"min_bm25": 0.5})
    assert res.found
    assert res.hits[0].chunk["anchor"] == "repository-name"
    res = retrieve.search(_idx(), {"label": "Key passphrase"}, method="bm25", thresholds={"min_bm25": 0.5})
    assert res.hits[0].chunk["anchor"] == "passphrase"


def test_not_found_gate_for_unrelated_field():
    res = retrieve.search(_idx(), {"label": "Favorite pizza topping"}, method="bm25",
                          thresholds={"min_bm25": 0.5})
    assert not res.found
    out = explain("test", "Test", {"label": "Favorite pizza topping"}, res, use_llm=False)
    assert out["found"] is False and out["mode"] == "none" and out["sources"] == []


def test_extractive_fallback_has_sources():
    res = retrieve.search(_idx(), {"label": "Repository name"}, method="bm25", thresholds={"min_bm25": 0.5})
    out = explain("test", "Test", {"label": "Repository name"}, res, use_llm=False)
    assert out["mode"] == "extractive" and out["sources"][0]["url"].endswith("#repository-name")


def test_dense_request_degrades_to_bm25_without_embeddings():
    res = retrieve.search(_idx(), {"label": "Repository name"}, method="hybrid", thresholds={"min_bm25": 0.5})
    assert res.method == "bm25"


def test_citation_validation():
    assert validate_citations([1, "2", 2, 9, "x", 0], 4) == [1, 2]
    assert validate_citations("1", 4) == []


def test_parse_json_variants():
    assert parse_json('```json\n{"found": true}\n```') == {"found": True}
    assert parse_json('Sure! {"found": false, "citations": [1]} hope that helps') == {"found": False, "citations": [1]}


def test_h1_links_to_page_top_and_toc_is_skipped():
    html = """<html><head><title>Long title - Site</title></head><body><main>
    <div id="wrapper"><h1 id="title-h1">Page ¶</h1></div><p>Intro paragraph text here.</p>
    <h2 id="in-this-article">In this article</h2><ul><li>Link one</li><li>Link two</li></ul>
    <h2 id="real">Real section ¶</h2><p>Real content that is long enough to matter.</p></main></body></html>"""
    title, secs = extract_sections(html, "https://x/y")
    assert secs[0]["anchor"] == "" and secs[0]["heading_path"] == ["Page"]
    assert [s["heading_path"] for s in secs] == [["Page"], ["Page", "Real section"]]
    assert all("Link one" not in p for s in secs for p in s["paragraphs"])


def test_clean_text_strips_platform_citations():
    from app.explain import clean_text
    assert clean_text("Use a short name &lt;cite&gt;2&lt;/cite&gt;.") == "Use a short name."
    assert clean_text("Format YYYY-MM-DD a4-2023.pdf, p.1") == "Format YYYY-MM-DD"
    assert clean_text("Required [3].") == "Required."
    assert clean_text("Add a README.md file to describe the project.") == "Add a README.md file to describe the project."


def test_optional_text_drops_filler():
    from app.explain import optional_text
    for filler in ["No specific format rules are stated in the passages", "None", "N/A", "Not specified.",
                   "The passages do not provide an example."]:
        assert optional_text(filler) == "", filler
    assert optional_text("YYYY-MM-DD") == "YYYY-MM-DD"
    assert optional_text("Lowercase letters, digits, hyphens; no spaces") == "Lowercase letters, digits, hyphens; no spaces"


def test_chunk_ids_unique_when_sections_share_an_anchor():
    from app.chunk import _cid, chunk_sections
    words = " ".join(["word"] * 30)
    secs = [{"url": "https://d.example/p", "anchor": a, "title": "P", "heading_path": [h], "paragraphs": [words]}
            for a, h in (("", "Header"), ("", "Intro"), ("setup", "Setup"))]
    ids = [c["id"] for c in chunk_sections(secs)]
    assert len(ids) == len(set(ids)) == 3
    # The first section with a given anchor keeps the original id, so existing labels stay valid.
    assert ids[0] == _cid("https://d.example/p", "", 0) and ids[2] == _cid("https://d.example/p", "setup", 0)
