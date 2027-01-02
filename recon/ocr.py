"""read the words in the picture, not the name on the account.

a meme carries its argument in the pixels: the caption above the frame, the sticker over the face,
the reply-bait line at the bottom. the account that posted it says very little, and on a repost it
says nothing at all. so the interesting text is on-image text, and the caption is a second, weaker
voice because the poster often wrote nothing and the meme said everything.

two routes, cheapest first: tesseract if the machine has the binary (free, offline, deterministic),
then the vision chain the repo already uses for screenshots (gemini free tier, mistral, any
openai-compatible free provider, nebius). the prompt asks for a verbatim transcription and nothing
else, because a description is not evidence and cannot be matched against a lexicon.
"""

from __future__ import annotations

import mimetypes
import re
import shutil
import urllib.request

from . import vision
from .net import BROWSER_UA

PROMPT = (
    "Transcribe every word visible in this image, verbatim, in reading order. Include meme text, "
    "stickers, overlaid captions, signs and watermarks. No description, no commentary, no "
    "translation, no punctuation you cannot see. Reply with the transcription alone: no preamble, "
    "no labels, no quotation marks. If the image contains no text at all, reply exactly: NO_TEXT"
)
_PREAMBLE = re.compile(
    r"^(?:based on (?:the )?image|here (?:is|are)|the (?:image|picture) (?:contains|says)|"
    r"transcription|text(?: in the image)?)\b[^:\n]{0,80}:\s*", re.I)
MAX_BYTES = 6 * 1024 * 1024
MAX_CHARS = 400


def tesseract() -> str | None:
    """the free route, when the binary is actually on the machine."""
    return shutil.which("tesseract")


def available() -> dict:
    if tesseract():
        return {"route": "tesseract", "why": "local binary, free and offline"}
    provider = vision.configured()
    if provider.get("provider"):
        return {"route": provider["provider"], "why": f"vision chain: {provider['provider']}"}
    return {"route": None, "why": vision.NO_KEY["why"]}


def _fetch(url: str, timeout: int = 25) -> tuple[bytes, str] | None:
    if not url or not str(url).startswith("http"):
        return None
    try:
        req = urllib.request.Request(str(url), headers={"User-Agent": BROWSER_UA})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            mime = (resp.headers.get("Content-Type") or "").split(";")[0].strip()
            raw = resp.read(MAX_BYTES + 1)[:MAX_BYTES]
    except Exception:
        return None
    if not raw:
        return None
    if not mime or not mime.startswith("image/"):
        guess = mimetypes.guess_type(str(url))[0]
        mime = guess if guess and guess.startswith("image/") else "image/jpeg"
    return raw, mime


def _prepare(image):
    """greyscale and enlarge before reading.

    a meme's text is usually set small and thin over a busy frame, and tesseract loses the word
    gaps first: "THE WALL IS REAL" comes back as "THEWALLIS REAL" at native size. doubling the
    pixels costs milliseconds and keeps the spaces, which is the difference between a phrase the
    watchlist can match and a word salad it cannot.
    """
    from PIL import Image

    image = image.convert("L")
    if image.width < 1200:
        image = image.resize((image.width * 3, image.height * 3), Image.LANCZOS)
    elif image.width > 2400:
        image = image.resize((image.width // 2, image.height // 2), Image.LANCZOS)
    return image


def _clean(text: str) -> str:
    text = _PREAMBLE.sub("", " ".join(str(text or "").split()))
    if not text or text.strip().upper().startswith("NO_TEXT"):
        return ""
    return text[:MAX_CHARS]


def transcribe(raw: bytes, mime: str = "image/jpeg", timeout: int = 60) -> dict:
    """one image, verbatim text, whichever route can answer. never invents text."""
    binary = tesseract()
    if binary:
        try:
            import io

            import pytesseract  # noqa: PLC0415 - optional, only present with the binary
            from PIL import Image

            pytesseract.pytesseract.tesseract_cmd = binary
            # psm 6 is "one block of text", which is what a meme is: the default page segmentation
            # treats the gaps between lines as columns and starts welding words together
            text = _clean(pytesseract.image_to_string(_prepare(Image.open(io.BytesIO(raw))),
                                                     config="--psm 6"))
            return {"text": text, "route": "tesseract", "refusal": None}
        except Exception as exc:
            local = f"tesseract failed: {type(exc).__name__}"
    else:
        local = None
    result = vision.complete(raw, mime, PROMPT, timeout=timeout)
    text = _clean(result.get("text") or "")
    if result.get("read"):
        return {"text": text, "route": result.get("provider"), "refusal": None}
    # vision.complete reports why every provider refused; that reason is the deliverable, because
    # "no text found" and "no key could read it" are different facts and must not look the same
    return {"text": "", "route": None, "refusal": result.get("why") or local or "no provider answered"}


def from_url(url: str, timeout: int = 60) -> dict:
    """the media url instagram hands back is a cdn link, so it is fetched and read directly."""
    if not available().get("route"):
        return {"text": "", "route": None, "refusal": available()["why"]}
    fetched = _fetch(url)
    if not fetched:
        return {"text": "", "route": None, "refusal": "media url was not fetchable"}
    raw, mime = fetched
    return transcribe(raw, mime, timeout=timeout)


def scan(posts: list[dict], limit: int = 6, url_key: str = "media_url") -> dict:
    """read the first image of up to `limit` posts and report what each one actually said."""
    state = available()
    out = {"route": state.get("route"), "checked": 0, "found": 0, "texts": [], "refusals": []}
    if not state.get("route"):
        out["refusals"].append(state["why"])
        return out
    for post in posts:
        if out["checked"] >= limit:
            break
        url = post.get(url_key) or post.get("displayUrl") or post.get("thumbnail")
        if not url:
            continue
        out["checked"] += 1
        with vision.session():  # one dead key must not cost a request per post
            read = from_url(url)
        if read.get("text"):
            out["found"] += 1
            out["texts"].append({"at": post.get("at") or post.get("timestamp"), "url": url,
                                 "text": read["text"], "route": read.get("route")})
        elif read.get("refusal"):
            out["refusals"].append(str(read["refusal"])[:160])
    return out
