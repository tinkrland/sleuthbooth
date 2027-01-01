"""small http layer: one user agent, timeouts, on-disk cache, no dependencies."""

from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.error
import urllib.request

BROWSER_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
API_UA = "sleuthbooth/0.1 (personal threat intelligence desk)"
TIMEOUT = 15
CACHE_DIR = os.environ.get("SLEUTH_CACHE", os.path.join(os.path.dirname(__file__), "..", ".cache"))
CACHE_TTL = int(os.environ.get("SLEUTH_CACHE_TTL", "900"))


class FetchError(Exception):
    def __init__(self, url: str, status: int | None, detail: str = ""):
        self.url = url
        self.status = status
        self.detail = detail
        super().__init__(f"{status or 'ERR'} {url} {detail}".strip())


def _cache_path(url: str, ua: str) -> str:
    digest = hashlib.sha256(f"{url}|{ua}".encode()).hexdigest()[:24]
    return os.path.join(CACHE_DIR, digest + ".json")


def fetch(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    ua: str = API_UA,
    cache: bool = True,
    as_json: bool = False,
    timeout: int = TIMEOUT,
):
    """GET a url. returns str, or parsed json when as_json. raises FetchError."""
    key = _cache_path(url, ua)
    if cache and os.path.exists(key):
        try:
            blob = json.load(open(key))
            if time.time() - blob["t"] < CACHE_TTL:
                return blob["d"] if as_json else blob["raw"]
        except Exception:
            pass

    req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept": "*/*", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        raise FetchError(url, exc.code, exc.reason or "") from exc
    except urllib.error.URLError as exc:
        raise FetchError(url, None, str(exc.reason)) from exc
    except TimeoutError as exc:
        raise FetchError(url, None, "timeout") from exc

    data = None
    if as_json:
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise FetchError(url, 200, f"not json: {exc}") from exc

    if cache:
        os.makedirs(CACHE_DIR, exist_ok=True)
        try:
            with open(key, "w") as fh:
                json.dump({"t": time.time(), "raw": raw, "d": data}, fh)
        except OSError:
            pass

    return data if as_json else raw


def fetch_bytes(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    ua: str = API_UA,
    cache: bool = True,
    timeout: int = TIMEOUT,
) -> tuple[bytes, str]:
    """binary GET. returns (bytes, mime). fetch() decodes to text and destroys images,
    which is exactly how the vision worker got a 400 the first time."""
    import base64

    key = _cache_path("bytes:" + url, ua)
    if cache and os.path.exists(key):
        try:
            blob = json.load(open(key))
            if time.time() - blob["t"] < CACHE_TTL:
                return base64.b64decode(blob["b64"]), blob["mime"]
        except Exception:
            pass

    req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept": "image/*,*/*", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            mime = resp.headers.get_content_type() or "application/octet-stream"
    except urllib.error.HTTPError as exc:
        raise FetchError(url, exc.code, exc.reason or "") from exc
    except urllib.error.URLError as exc:
        raise FetchError(url, None, str(exc.reason)) from exc

    mime = _sniff_mime(raw, mime)
    if cache:
        os.makedirs(CACHE_DIR, exist_ok=True)
        try:
            with open(key, "w") as fh:
                json.dump({"t": time.time(), "mime": mime, "b64": base64.b64encode(raw).decode()}, fh)
        except OSError:
            pass
    return raw, mime


def _sniff_mime(raw: bytes, fallback: str) -> str:
    if raw[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if raw[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image/webp"
    return fallback if fallback.startswith("image/") else "image/jpeg"
