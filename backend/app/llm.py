"""Illinois Chat (chat.illinois.edu) client.

Response shape (verified with a live call): {"message": str, "contexts": [...]}
`contexts` are documents uploaded to the course and are ignored here; the
prompt also tells the model to ignore them.
"""
import json
import re
import threading
import time
from typing import List, Optional

import httpx

from . import config


class LLMError(RuntimeError):
    pass


_THINK = re.compile(r"<think>.*?</think>", re.S | re.I)
# Caps simultaneous calls on the shared API key; extra requests wait, then fall back to extractive answers.
_SLOTS = threading.BoundedSemaphore(config.MAX_CONCURRENT_LLM)


def available() -> bool:
    return bool(config.ILLINOIS_CHAT_API_KEY and config.ILLINOIS_CHAT_COURSE)


def chat(messages: List[dict], temperature: float = 0.1, retries: int = 1,
         timeout: Optional[float] = None, model: Optional[str] = None) -> str:
    if not available():
        raise LLMError("ILLINOIS_CHAT_API_KEY / ILLINOIS_CHAT_COURSE not set")
    payload = {
        "model": model or config.ILLINOIS_CHAT_MODEL,
        "messages": messages,
        "api_key": config.ILLINOIS_CHAT_API_KEY,
        "course_name": config.ILLINOIS_CHAT_COURSE,
        "stream": False,
        "temperature": temperature,
        "retrieval_only": False,
    }
    if not _SLOTS.acquire(timeout=(timeout or config.LLM_TIMEOUT_S)):
        raise LLMError("too many concurrent LLM requests")
    try:
        return _chat_with_retries(payload, retries, timeout)
    finally:
        _SLOTS.release()


def _chat_with_retries(payload: dict, retries: int, timeout: Optional[float]) -> str:
    last = None
    for attempt in range(retries + 1):
        try:
            r = httpx.post(config.ILLINOIS_CHAT_URL, json=payload, timeout=timeout or config.LLM_TIMEOUT_S)
            r.raise_for_status()
            data = r.json()
            msg = data.get("message") if isinstance(data, dict) else None
            if not isinstance(msg, str):
                raise LLMError(f"unexpected response shape: {str(data)[:200]}")
            return _THINK.sub("", msg).strip()
        except (httpx.HTTPError, ValueError, LLMError) as e:
            last = e
            if attempt < retries:
                time.sleep(1.5)
    raise LLMError(f"Illinois Chat request failed: {last}")


# Citations the Illinois Chat platform splices into replies (from the course's own uploaded files), e.g.
# `true <cite>2, 3</cite>` or `true a4-2023.pdf, p.1`. They can land inside JSON and break it.
_INJECTED = [re.compile(r"<cite[^>]*>.*?</cite>", re.S | re.I),
             re.compile(r"\(?\b[\w\-.]{1,80}\.(?:pdf|docx?|pptx?)\b(?:,?\s*p(?:age|\.)?\s*\d+)?\)?", re.I)]


def _strip_injected(text: str) -> str:
    import html
    text = html.unescape(text)
    for pat in _INJECTED:
        text = pat.sub("", text)
    return text


def _first_object(text: str) -> Optional[dict]:
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    if m:
        try:
            return json.loads(m.group(1))
        except json.JSONDecodeError:
            pass
    dec = json.JSONDecoder()
    start = text.find("{")
    while start != -1:  # raw_decode copes with braces inside strings
        try:
            obj, _ = dec.raw_decode(text, start)
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            pass
        start = text.find("{", start + 1)
    return None


def parse_json(text: str) -> dict:
    """Extract the first JSON object from a model reply (handles ```json fences, chatter, and
    platform-injected citations)."""
    obj = _first_object(text)
    if obj is None:
        obj = _first_object(_strip_injected(text))
    if obj is None:
        raise LLMError(f"no JSON object in reply: {text[:200]}")
    return obj
