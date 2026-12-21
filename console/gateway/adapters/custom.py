"""Custom OpenAI-compatible adapter; preserves the existing wire contract."""
import re
from .common import post, reason_body as _common_body


def reason_body(settings, messages, *, temperature, max_tokens):
    body = _common_body(settings, messages, temperature=temperature, max_tokens=max_tokens)
    if re.match(r"(?:gpt-[5-9]|o\d)", settings["model"]):
        # These models refuse max_tokens and a custom temperature, also through relays.
        del body["temperature"]
        body["max_completion_tokens"] = body.pop("max_tokens")
    return body
