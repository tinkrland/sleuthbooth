"""worker_vision: the profile photo cliche tagger.

tier 1 cannot afford a vision call, so it serves cached tags and this worker fills the
cache in the background. the tags are deliberately shallow: "gym mirror selfie",
"fishing boat", "group photo cropped to two people". the joke is that the cliche is
the finding, so the model is asked for cliches, not for a face description.
"""

from __future__ import annotations

import base64
import json
import urllib.error
import urllib.request

from .. import config
from ..persistence.graph import graph
from ..schemas import Signal, SourceAuditEntry

PROMPT = (
    "you are a deadpan photo analyst for a satirical intelligence desk. "
    "describe only the photographic cliche, never the person: do not name gender, age, ethnicity, "
    "attractiveness, or location. tag the setting and the pose instead. "
    "return strict json: {\"tags\": [3-5 lowercase labels of 2-5 words], \"cliche_score\": 0-100}. "
    "examples of good tags: 'gym mirror selfie', 'fishing boat trophy', 'group photo cropped', "
    "'sunglasses in car', 'airport departure board', 'wine glass foreground'."
)


def _key() -> str:
    import os

    direct = os.environ.get("NEBIUS_API_KEY", "")
    if direct.startswith("v1."):
        return direct
    ident = os.environ.get("NEBIUS_STATIC_KEY_ID", "").strip()
    secret = os.environ.get("NEBIUS_STATIC_KEY_SECRET", "").strip()
    return f"v1.{ident}.{secret}" if ident and secret else direct


def tag_avatar(avatar_url: str) -> dict:
    from recon.net import BROWSER_UA, fetch_bytes

    raw, mime = fetch_bytes(avatar_url, ua=BROWSER_UA, cache=True, timeout=20)

    # the shared helper owns provider choice, so a free gemini key is enough for this worker
    from recon import vision

    if vision.configured()["provider"]:
        result = vision.complete(raw, mime, PROMPT)
        if not result.get("read"):
            return {"error": str(result.get("why"))[:250]}
        content = result.get("text") or ""
        parsed = _json_of(content)
        if parsed is None:
            return {"error": "model returned no json", "raw": content[:200]}
        return {"tags": [str(t).lower()[:40] for t in (parsed.get("tags") or [])][:6],
                "cliche_score": parsed.get("cliche_score"), "provider": result.get("provider")}

    encoded = base64.b64encode(raw).decode()
    payload = {
        "model": config.VISION_MODEL,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": PROMPT},
                    {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{encoded}"}},
                ],
            }
        ],
        "temperature": 0.3,
        "max_tokens": 1200,
    }
    req = urllib.request.Request(
        f"{config.LLM_BASE}/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {_key()}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.load(resp)
    except urllib.error.HTTPError as exc:
        return {"error": f"vision {exc.code}: {exc.read().decode('utf-8', 'replace')[:200]}"}
    except Exception as exc:
        return {"error": f"vision failed: {exc}"}

    content = ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    start, end = content.find("{"), content.rfind("}")
    if start < 0 or end < 0:
        return {"error": "model returned no json", "raw": content[:200]}
    try:
        parsed = json.loads(content[start:end + 1])
    except json.JSONDecodeError:
        return {"error": "model json unparseable", "raw": content[:200]}
    tags = [str(t).lower()[:40] for t in (parsed.get("tags") or [])][:6]
    return {"tags": tags, "cliche_score": parsed.get("cliche_score")}


def _json_of(content: str) -> dict | None:
    start, end = content.find("{"), content.rfind("}")
    if start < 0 or end < 0:
        return None
    try:
        return json.loads(content[start:end + 1])
    except json.JSONDecodeError:
        return None


def collect(case_id: str, params: dict, dossier) -> dict:
    avatar = params.get("avatar_url")
    if not avatar:
        return {"signals": [], "audit": [SourceAuditEntry(source="vision", status="blocked",
                                                         detail="no avatar resolved in tier 1")]}
    cached = graph().get_avatar_tags(avatar)
    if cached:
        return {"signals": [Signal(worker="vision", kind="avatar_tags", observed={"tags": cached, "cached": True},
                                   url=avatar, confidence="confirmed")], "audit": []}

    result = tag_avatar(avatar)
    if result.get("error"):
        return {"signals": [], "audit": [SourceAuditEntry(source="vision", status="error",
                                                         detail=str(result["error"])[:250])]}

    graph().put_avatar_tags(avatar, result["tags"])
    return {
        "signals": [Signal(worker="vision", kind="avatar_tags",
                           observed={"tags": result["tags"], "cliche_score": result.get("cliche_score"),
                                     "cached": False},
                           url=avatar, confidence="partial",
                           note="vision tags are a vibe check on a photo, not a fact about a person")],
        "audit": [SourceAuditEntry(source="vision", status="live", detail=", ".join(result["tags"]))],
    }
