"""model access. nebius token factory, openai-compatible, liat's own credits.

ladder: glm-5.3-flash for the live call (fast, cheap, tool-calls cleanly),
glm-5.4 when a briefing needs a harder read. nothing here spends base44 credits.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

BASE = os.environ.get("SLEUTH_LLM_BASE", "https://api.tokenfactory.nebius.com/v1")
LIVE_MODEL = os.environ.get("SLEUTH_LIVE_MODEL", "zai-org/GLM-5.3-Flash")
DEEP_MODEL = os.environ.get("SLEUTH_DEEP_MODEL", "zai-org/GLM-5.4")


def _key() -> str:
    direct = os.environ.get("NEBIUS_API_KEY", "")
    if direct.startswith("v1."):
        return direct
    ident = os.environ.get("NEBIUS_STATIC_KEY_ID", "").strip()
    secret = os.environ.get("NEBIUS_STATIC_KEY_SECRET", "").strip()
    if ident and secret:
        return f"v1.{ident}.{secret}"
    return direct


def chat(messages: list[dict], tools: list[dict] | None = None, model: str | None = None,
         temperature: float = 0.4, max_tokens: int = 700) -> dict:
    """one completion. returns the assistant message dict (content + tool_calls)."""
    payload: dict = {
        "model": model or LIVE_MODEL,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"

    req = urllib.request.Request(
        f"{BASE}/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {_key()}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = json.load(resp)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:400]
        raise RuntimeError(f"llm {exc.code}: {detail}") from exc

    if "error" in data:
        raise RuntimeError(f"llm error: {data['error']}")
    return data["choices"][0]["message"]
