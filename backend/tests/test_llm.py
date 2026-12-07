import pytest

from app.llm import LLMError, parse_json


def test_parse_json_strips_platform_citations_inside_json():
    raw = ('```json\n{"claims": [{"claim": "a", "supported": true &lt;cite&gt;2, 3&lt;/cite&gt;},\n'
           '{"claim": "b {x}", "supported": true a4-2023.pdf, p.1}], "score": 5, "citations": [1, 2]}\n```')
    assert parse_json(raw) == {"claims": [{"claim": "a", "supported": True}, {"claim": "b {x}", "supported": True}],
                               "score": 5, "citations": [1, 2]}


def test_parse_json_with_chatter_and_braces_in_strings():
    assert parse_json('Sure: {"summary": "use {name}", "citations": [1]} hope that helps') == \
        {"summary": "use {name}", "citations": [1]}


def test_parse_json_rejects_non_json():
    with pytest.raises(LLMError):
        parse_json("no json here")
