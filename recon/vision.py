"""one vision call, two providers, the free one first.

the desk files screenshots and the engine tags avatars, and both want the same thing: turn an
image into text with a model that costs nothing until it matters. gemini's free tier does that,
so `GEMINI_API_KEY` is checked first and nebius stays as the fallback for a paid read.

no key means no read, and the caller is told which variable is missing rather than being handed a
guess. that is the same rule as the capability matrix: an unconfigured eye is reported, not faked.
"""

from __future__ import annotations

import base64
import json
import os
import pathlib
import urllib.error
import urllib.request

GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"
DEFAULT_NEBIUS_MODEL = "nvidia/Nemotron-3.5-Super-VL"
DEFAULT_NEBIUS_BASE = "https://api.tokenfactory.nebius.com/v1"

_MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
         ".webp": "image/webp", ".gif": "image/gif", ".heic": "image/heic"}


def configured() -> dict:
    """which provider would answer right now, and with what model."""
    gemini = os.environ.get("GEMINI_API_KEY", "").strip()
    if gemini:
        return {"provider": "gemini", "model": os.environ.get("SLEUTH_VISION_MODEL") or DEFAULT_GEMINI_MODEL}
    nebius = os.environ.get("NEBIUS_API_KEY", "").strip()
    if not nebius:
        ident = os.environ.get("NEBIUS_STATIC_KEY_ID", "").strip()
        secret = os.environ.get("NEBIUS_STATIC_KEY_SECRET", "").strip()
        nebius = f"v1.{ident}.{secret}" if ident and secret else ""
    if nebius:
        return {"provider": "nebius", "model": os.environ.get("SLEUTH_VISION_MODEL") or DEFAULT_NEBIUS_MODEL}
    return {
        "provider": None,
        "model": None,
        "why": "no vision key: set GEMINI_API_KEY (free tier) or NEBIUS_API_KEY. the file is filed, not read",
    }


def complete(raw: bytes, mime: str, prompt: str, timeout: int = 60) -> dict:
    """send one image and one prompt to whichever provider is configured."""
    state = configured()
    provider = state["provider"]
    if provider is None:
        return {"read": False, "why": state["why"]}
    encoded = base64.b64encode(raw).decode()
    try:
        if provider == "gemini":
            text = _gemini(state["model"], encoded, mime, prompt, timeout)
        else:
            text = _nebius(state["model"], encoded, mime, prompt, timeout)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:200]
        return {"read": False, "provider": provider, "why": f"{provider} {exc.code}: {detail}"}
    except Exception as exc:
        return {"read": False, "provider": provider, "why": f"{provider} failed: {type(exc).__name__}"}
    return {"read": True, "provider": provider, "model": state["model"], "text": (text or "").strip()[:4000]}


def read_image(path: str, prompt: str | None = None, timeout: int = 60) -> dict:
    """read an image file from disk, or say plainly why it was not read."""
    file = pathlib.Path(path)
    if not file.exists():
        return {"read": False, "why": "attachment path does not exist"}
    return complete(file.read_bytes(), _MIME.get(file.suffix.lower(), "image/png"),
                    prompt or DEFAULT_PROMPT, timeout=timeout)


DEFAULT_PROMPT = (
    "transcribe every piece of text, timestamp, handle, name and date visible in this screenshot. "
    "no commentary, no guessing: if something is cut off or unreadable, write [unreadable]."
)


def _gemini(model: str, encoded: str, mime: str, prompt: str, timeout: int) -> str:
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    body = json.dumps({
        "contents": [{
            "parts": [
                {"text": prompt},
                {"inline_data": {"mime_type": mime, "data": encoded}},
            ]
        }]
    }).encode()
    req = urllib.request.Request(
        f"{GEMINI_BASE}/models/{model}:generateContent",
        data=body,
        headers={"Content-Type": "application/json", "x-goog-api-key": key},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        payload = json.load(resp)
    parts = (((payload.get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
    return "".join(part.get("text", "") for part in parts)


def _nebius(model: str, encoded: str, mime: str, prompt: str, timeout: int) -> str:
    key = os.environ.get("NEBIUS_API_KEY", "").strip()
    if not key:
        ident = os.environ.get("NEBIUS_STATIC_KEY_ID", "").strip()
        secret = os.environ.get("NEBIUS_STATIC_KEY_SECRET", "").strip()
        key = f"v1.{ident}.{secret}" if ident and secret else ""
    base = os.environ.get("SLEUTH_LLM_BASE", DEFAULT_NEBIUS_BASE)
    body = json.dumps({
        "model": model,
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{encoded}"}},
            ],
        }],
        "temperature": 0.2,
    }).encode()
    req = urllib.request.Request(f"{base}/chat/completions", data=body,
                                 headers={"Content-Type": "application/json",
                                          "Authorization": f"Bearer {key}"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        payload = json.load(resp)
    return ((payload.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
