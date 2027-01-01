"""caller evidence: the screenshot in the group chat, filed honestly.

the desk cannot read an inbox. the caller can. so when they describe what they saw, or hand over
the screenshot itself, this adapter turns it into a `manual` signal: dated, attributable to the
person who reported it, and never upgraded to verified. that is the whole contract. an
investigation that quietly promotes a caller's memory to evidence is worse than no investigation.

no OCR, no guesswork. what the text says is extracted deterministically; the image is
fingerprinted and, only if a vision key is configured, read. when it is not configured the
signal says the attachment was not read, because a file that was filed is not a file that was
understood.
"""

from __future__ import annotations

import base64
import hashlib
import os
import pathlib
import re

from ..signals import PARTIAL, Docket, Signal

NAME = "manual"
CAPS = ("manual",)
IMPLEMENTED = True

_HANDLE = re.compile(r"(?<![\w@])@([A-Za-z0-9._]{2,30})")
_URL = re.compile(r"https?://[^\s<>\"')]+")
_ISO = re.compile(r"\b(20\d{2})-(\d{2})-(\d{2})\b")
_DMY = re.compile(r"\b(\d{1,2})[/.](\d{1,2})[/.](20\d{2})\b")
_TIME = re.compile(r"\b(\d{1,2}):(\d{2})\s*(am|pm)?\b", re.I)
_MONTH = re.compile(
    r"\b(january|february|march|april|may|june|july|august|september|october|november|december"
    r"|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)\b\.?\s*(\d{1,2})?\b",
    re.I,
)

PLATFORMS = {
    "instagram": ("instagram", "insta", "ig ", "story", "reel", "close friends", "finsta"),
    "tiktok": ("tiktok", "tik tok"),
    "venmo": ("venmo",),
    "spotify": ("spotify", "playlist"),
    "letterboxd": ("letterboxd",),
    "hinge": ("hinge",),
    "bumble": ("bumble",),
    "tinder": ("tinder",),
    "snapchat": ("snapchat", "snap ", "snapchat"),
    "whatsapp": ("whatsapp",),
    "github": ("github",),
    "reddit": ("reddit",),
    "strava": ("strava",),
    "pinterest": ("pinterest",),
    "facebook": ("facebook", "fb "),
    "threads": ("threads",),
    "x": ("twitter", " x ", "tweet"),
    "linktree": ("linktr.ee", "linktree", "beacons", "carrd"),
}

_IMAGE_EXT = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
              ".webp": "image/webp", ".gif": "image/gif", ".heic": "image/heic"}


def extract(text: str) -> dict:
    """handles, urls, dates, times and platforms, pulled out of whatever the caller typed."""
    blob = text or ""
    handles = []
    for match in _HANDLE.finditer(blob):
        handle = match.group(1).rstrip(".").lower()
        if handle and handle not in handles:
            handles.append(handle)
    urls = []
    for match in _URL.finditer(blob):
        url = match.group(0).rstrip(".,)")
        if url not in urls:
            urls.append(url)
    dates = [m.group(0) for m in _ISO.finditer(blob)]
    dates += ["/".join(m.groups()) for m in _DMY.finditer(blob)]
    dates += [" ".join(part for part in m.groups() if part) for m in _MONTH.finditer(blob)]
    times = []
    for match in _TIME.finditer(blob):
        hour, minute, meridiem = match.groups()
        times.append(f"{hour}:{minute}{(meridiem or '').lower()}")
    lowered = f" {blob.lower()} "
    platforms = [name for name, needles in PLATFORMS.items() if any(n in lowered for n in needles)]
    return {
        "handles": handles,
        "urls": urls,
        "dates": _unique(dates),
        "times": _unique(times),
        "platforms": platforms,
    }


def fingerprint(path: str) -> dict:
    """what a filed attachment can honestly say about itself without being read."""
    file = pathlib.Path(path)
    if not file.exists():
        return {"path": str(path), "exists": False}
    blob = file.read_bytes()
    return {
        "path": str(file),
        "exists": True,
        "bytes": len(blob),
        "sha256": hashlib.sha256(blob).hexdigest()[:32],
        "mime": _IMAGE_EXT.get(file.suffix.lower(), "application/octet-stream"),
    }


def read_image(path: str) -> dict:
    """read an attachment with the configured vision model, or say plainly that we did not."""
    key = os.environ.get("NEBIUS_API_KEY") or ""
    model = os.environ.get("SLEUTH_VISION_MODEL", "")
    if not key or not model:
        return {"read": False, "why": "no vision model configured: the file is filed, not understood"}
    file = pathlib.Path(path)
    if not file.exists():
        return {"read": False, "why": "attachment path does not exist"}
    try:
        import json
        import urllib.request

        encoded = base64.b64encode(file.read_bytes()).decode()
        body = json.dumps({
            "model": model,
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "text", "text": "transcribe every piece of text, timestamp and handle visible. no commentary."},
                    {"type": "image_url", "image_url": {"url": f"data:{_IMAGE_EXT.get(file.suffix.lower(), 'image/png')};base64,{encoded}"}},
                ],
            }],
        }).encode()
        base = os.environ.get("SLEUTH_LLM_BASE", "https://api.tokenfactory.nebius.com/v1")
        req = urllib.request.Request(f"{base}/chat/completions", data=body,
                                     headers={"Content-Type": "application/json",
                                              "Authorization": f"Bearer {key}"})
        with urllib.request.urlopen(req, timeout=45) as resp:
            payload = json.load(resp)
        text = (payload.get("choices") or [{}])[0].get("message", {}).get("content", "")
        return {"read": True, "model": model, "text": (text or "").strip()[:2000]}
    except Exception as exc:  # a failed read is a finding, not a crash
        return {"read": False, "why": f"vision read failed: {type(exc).__name__}"}


def file_evidence(docket: Docket, description: str, path: str | None = None,
                  subject: str | None = None) -> Signal:
    """file one caller-supplied observation, with whatever the text and the attachment support."""
    parsed = extract(description)
    observed: dict = {"supplied_by": "caller", "description": (description or "").strip(), **parsed}
    if path:
        observed["attachment"] = fingerprint(path)
        observed["attachment"]["read"] = read_image(path) if observed["attachment"].get("exists") else {"read": False}
    note = "caller-supplied: the desk cannot see this, it only has the caller's account of it"
    if observed.get("attachment", {}).get("read", {}).get("read"):
        note += "; the attachment text was read by the vision model and is still the caller's file"
    return docket.add(Signal(NAME, subject or docket.subject, "manual", observed,
                             parsed["urls"][0] if parsed["urls"] else None, PARTIAL, note))


def _unique(values: list[str]) -> list[str]:
    seen: list[str] = []
    for value in values:
        if value and value not in seen:
            seen.append(value)
    return seen
