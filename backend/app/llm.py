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
         timeout: Optional[float] = None) -> str:
    if not available():
        raise LLMError("ILLINOIS_CHAT_API_KEY / ILLINOIS_CHAT_COURSE not set")
    payload = {
        "model": config.ILLINOIS_CHAT_MODEL,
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


def parse_json(text: str) -> dict:
    """Extract the first JSON object from a model reply (handles ```json fences and chatter)."""
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    candidates = [m.group(1)] if m else []
    start = text.find("{")
    while start != -1:
        depth = 0
        for i in range(start, len(text)):
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
                if depth == 0:
                    candidates.append(text[start:i + 1])
                    break
        start = text.find("{", start + 1) if not candidates else -1
    for c in candidates:
        try:
            return json.loads(c)
        except json.JSONDecodeError:
            continue
    raise LLMError(f"no JSON object in reply: {text[:200]}")
