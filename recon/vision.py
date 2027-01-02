"""one vision call, four routes, the free ones first.

the desk files screenshots and the engine tags avatars, and both want the same thing: turn an
image into text with a model that costs nothing until it matters. gemini's free tier does that,
so `GEMINI_API_KEY` is checked first and nebius stays as the fallback for a paid read.

no key means no read, and the caller is told which variable is missing rather than being handed a
guess. that is the same rule as the capability matrix: an unconfigured eye is reported, not faked.
"""

from __future__ import annotations

import base64
import contextlib
import json
import os
import pathlib
import urllib.error
import urllib.request

GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"
DEFAULT_NEBIUS_MODEL = "nvidia/Nemotron-3.5-Super-VL"
DEFAULT_NEBIUS_BASE = "https://api.tokenfactory.nebius.com/v1"
DEFAULT_OPENAI_MODEL = "meta-llama/llama-4-scout-17b-16e-instruct"
DEFAULT_MISTRAL_MODEL = "mistral-small-latest"
MISTRAL_BASE = "https://api.mistral.ai/v1"

_MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
         ".webp": "image/webp", ".gif": "image/gif", ".heic": "image/heic"}


def _key(*names: str) -> str:
    """a saved secret can land as NAME or NAME_2, so take the first one that has a value."""
    for name in names:
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return ""


BACKBOARD_BASE = "https://app.backboard.io/api"
DEFAULT_BACKBOARD_PROVIDER = "anthropic"
DEFAULT_BACKBOARD_MODEL = "claude-haiku-4-5-20251001"


def routes() -> list[dict]:
    """every provider the environment could reach, cheapest first.

    gemini's free tier, then mistral's, then any openai-compatible free provider the caller points
    at (groq, openrouter, cerebras), then nebius as the paid fallback. an entry is only present when
    its key is, so an empty list means nothing can read and the caller is told that.
    """
    found: list[dict] = []
    model = os.environ.get("SLEUTH_VISION_MODEL")
    if _key("GEMINI_API_KEY", "GEMINI_API_KEY_2"):
        found.append({"provider": "gemini", "model": model or DEFAULT_GEMINI_MODEL})
    if _key("MISTRAL_API_KEY", "MISTRAL_API_KEY_2"):
        found.append({"provider": "mistral", "base": MISTRAL_BASE, "model": model or DEFAULT_MISTRAL_MODEL})
    if _key("BACKBOARD_TOKEN"):
        found.append({"provider": "backboard", "base": BACKBOARD_BASE,
                      "llm": os.environ.get("SLEUTH_BACKBOARD_PROVIDER") or DEFAULT_BACKBOARD_PROVIDER,
                      "model": model or os.environ.get("SLEUTH_BACKBOARD_MODEL") or DEFAULT_BACKBOARD_MODEL})
    if _key("VISION_BASE_URL") and _key("VISION_API_KEY", "VISION_API_KEY_2"):
        found.append({"provider": "openai", "base": _key("VISION_BASE_URL").rstrip("/"),
                      "model": model or DEFAULT_OPENAI_MODEL})
    if _nebius_key():
        found.append({"provider": "nebius", "model": model or DEFAULT_NEBIUS_MODEL})
    return found


NO_KEY = {
    "provider": None,
    "model": None,
    "why": "no vision key: set GEMINI_API_KEY, MISTRAL_API_KEY, VISION_BASE_URL + VISION_API_KEY (any free "
           "openai-compatible provider), or NEBIUS_API_KEY. the file is filed, not read",
}


def configured() -> dict:
    """the first provider the environment could use, or the refusal."""
    found = routes()
    return found[0] if found else dict(NO_KEY)


def _refusal(provider: str, exc: Exception) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        detail = exc.read().decode("utf-8", "replace")[:200]
        return f"{provider} {exc.code}: {detail}{_hint(detail)}"
    return f"{provider} failed: {type(exc).__name__}"


# a key that answered 401/402/403 will answer the same way for every later image in the process, so
# one refusal is enough to stop paying for it on each of the six posts a scan reads. the refusal is
# still reported; it just is not repeated as a request.
_DEAD: dict[str, str] = {}
_CACHE = False


@contextlib.contextmanager
def session():
    """inside this, a dead key is remembered for the rest of the run. outside it, every call is
    independent, so nothing a caller does to one image changes what the next one tries."""
    global _CACHE
    was, _CACHE = _CACHE, True
    try:
        yield
    finally:
        _CACHE = was
        _DEAD.clear()


def _is_dead(state: dict) -> bool:
    return _CACHE and state["provider"] in _DEAD


def dead() -> dict[str, str]:
    return dict(_DEAD)


def complete(raw: bytes, mime: str, prompt: str, timeout: int = 60) -> dict:
    """send one image and one prompt, walking the providers until one can actually answer.

    a key that authenticates but has no credit is the failure mode this project keeps hitting, and
    a dead free tier should cost one wasted request, not the whole read. so a billing refusal falls
    through to the next provider and every refusal is reported when none of them answer.
    """
    found = routes()
    if not found:
        return {"read": False, **dict(NO_KEY)}
    encoded = base64.b64encode(raw).decode()
    refusals: list[str] = ([f"{name}: skipped, refused earlier ({why})" for name, why in _DEAD.items()]
                           if _CACHE else [])
    for state in found:
        if _is_dead(state):
            continue
        try:
            text = _dispatch(state, encoded, mime, prompt, timeout)
        except Exception as exc:  # noqa: BLE001 - any provider failure is a refusal, not a crash
            detail = _refusal(state["provider"], exc)
            refusals.append(detail)
            if _CACHE and isinstance(exc, urllib.error.HTTPError) and exc.code in (401, 402, 403):
                _DEAD[state["provider"]] = f"{exc.code}"
            continue
        if text.strip():
            return {"read": True, "provider": state["provider"], "model": state["model"],
                    "text": text.strip()[:4000], "skipped": refusals}
        refusals.append(f"{state['provider']}: empty answer")
    return {"read": False, "why": "no provider could read this image. " + " | ".join(refusals),
            "tried": [state["provider"] for state in found]}


def _dispatch(state: dict, encoded: str, mime: str, prompt: str, timeout: int) -> str:
    """route one already-encoded image to one provider. raises on refusal."""
    provider = state["provider"]
    if provider == "gemini":
        return _gemini(state["model"], encoded, mime, prompt, timeout)
    if provider == "backboard":
        return _backboard(state, encoded, mime, prompt, timeout)
    if provider == "mistral":
        return _chat(MISTRAL_BASE, _key("MISTRAL_API_KEY", "MISTRAL_API_KEY_2"), state["model"],
                     encoded, mime, prompt, timeout)
    if provider == "openai":
        return _chat(state["base"], _generic_key(), state["model"], encoded, mime, prompt, timeout)
    return _chat(os.environ.get("SLEUTH_LLM_BASE", DEFAULT_NEBIUS_BASE), _nebius_key(),
                 state["model"], encoded, mime, prompt, timeout)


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


GATED = ("free tier", "billing", "subscription", "budget", "payment", "quota")


def _backboard(state: dict, encoded: str, mime: str, prompt: str, timeout: int) -> str:
    """one gateway over many providers, so the model is a parameter rather than another key.

    the image is sent as a real file part because that is what the endpoint reads; it also creates
    a thread per call, which is isolation rather than clutter: an ocr of one subject never shares
    memory with another.
    """
    boundary = "----sleuth" + base64.b16encode(os.urandom(8)).decode()
    raw = base64.b64decode(encoded)
    fields = {"content": prompt, "llm_provider": state["llm"], "model_name": state["model"]}
    body = b""
    for name, value in fields.items():
        body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n"
                 f"{value}\r\n").encode()
    ext = (mime.split("/")[-1] or "png").replace("jpeg", "jpg")
    body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"files\"; "
             f"filename=\"image.{ext}\"\r\nContent-Type: {mime}\r\n\r\n").encode()
    body += raw + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(
        f"{state['base']}/threads/messages", data=body,
        headers={"X-API-Key": _key("BACKBOARD_TOKEN"),
                 "Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        payload = json.loads(resp.read().decode("utf-8", "replace"))
    return str(payload.get("content") or "")


def _hint(detail: str) -> str:
    """a 402/403 about money is a fact about the caller's account, so say what to do instead.

    gemini says "the free tier is not available for this project"; mistral says "you need a
    subscription to access this api". both mean the same thing: this key cannot read anything yet.
    """
    lowered = detail.lower()
    if any(word in lowered for word in GATED):
        return ("  -> this key authenticates but has no credit: enable billing on it, or point "
                "VISION_BASE_URL + VISION_API_KEY at a provider that needs no card (groq free tier, "
                "openrouter :free models, cerebras)")
    return ""


# a 1x1 transparent png: enough to prove a key can read an image without spending anything real
PROBE_PNG = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFAAH/q842iQAAAABJRU5ErkJggg=="
)


def probe(timeout: int = 30) -> dict:
    """is the configured key actually able to read? one tiny image, one word expected.

    `configured()` can only say a key exists. this says whether the provider will answer, which is
    the difference between 'filed' and 'read' and the thing that keeps getting assumed.
    """
    result = complete(base64.b64decode(PROBE_PNG), "image/png", "reply with the single word: ok", timeout)
    if result.get("read"):
        return {"ok": True, "provider": result["provider"], "model": result["model"],
                "skipped": result.get("skipped") or []}
    return {"ok": False, "provider": None, "why": result.get("why") or "unknown refusal",
            "tried": result.get("tried") or []}


def main() -> int:
    """python -m recon.vision -> what is configured, and whether it can actually read."""
    found = routes()
    print("routes:", ", ".join(f"{state['provider']}({state['model']})" for state in found) or "none")
    result = probe()
    for skipped in result.get("skipped") or []:
        print(f"  skipped {skipped[:160]}")
    if result["ok"]:
        print(f"read: ok via {result['provider']}")
        return 0
    print(f"read: refused ({result['why'][:400]})")
    return 1



def _generic_key() -> str:
    return _key("VISION_API_KEY", "VISION_API_KEY_2")


def _nebius_key() -> str:
    key = os.environ.get("NEBIUS_API_KEY", "").strip()
    if key:
        return key
    ident = os.environ.get("NEBIUS_STATIC_KEY_ID", "").strip()
    secret = os.environ.get("NEBIUS_STATIC_KEY_SECRET", "").strip()
    return f"v1.{ident}.{secret}" if ident and secret else ""


def _chat(base: str, key: str, model: str, encoded: str, mime: str, prompt: str, timeout: int) -> str:
    """the openai chat-completions shape, which groq, openrouter, nebius and friends all speak."""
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
if __name__ == "__main__":
    raise SystemExit(main())
