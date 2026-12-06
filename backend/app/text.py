"""Tokenization shared by indexing and querying."""
import re

STOPWORDS = set("""
a an and are as at be by can do does for from has have how i if in into is it its may me more must my no not
of on or our out should so such than that the their them then there these they this to too up us use used using
was we were what when where which who will with you your yours
""".split())

# Words common in form UI that carry little meaning for retrieval.
GENERIC = set("""
enter please field input value optional required select choose type text form click here e g eg etc
""".split())

_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_TOKEN = re.compile(r"[a-z0-9]+")


def split_identifier(s: str) -> str:
    """'user_emailAddress[0]' -> 'user email Address 0'."""
    s = _CAMEL.sub(" ", s or "")
    return re.sub(r"[_\-\[\].:]+", " ", s)


def stem(t: str) -> str:
    """Very light suffix stripping (plurals only) to keep matching predictable."""
    if len(t) > 4 and t.endswith("ies"):
        return t[:-3] + "y"
    if len(t) > 4 and t.endswith("sses"):
        return t[:-2]
    if len(t) > 3 and t.endswith("s") and not t.endswith(("ss", "us", "is")):
        return t[:-1]
    return t


def tokenize(text: str, drop_generic: bool = False):
    toks = [stem(t) for t in _TOKEN.findall((text or "").lower()) if t not in STOPWORDS]
    if drop_generic:
        toks = [t for t in toks if t not in GENERIC]
    return [t for t in toks if len(t) > 1 or t.isdigit()]
