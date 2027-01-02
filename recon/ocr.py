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

import glob
import json
import mimetypes
import os
import re
import shutil
import subprocess
import tempfile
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
# a reel is a whole video for the sake of one caption, so the download is capped separately and the
# frames are sampled rather than read one by one
VIDEO_MAX_BYTES = 40 * 1024 * 1024
DEFAULT_FRAMES = 4
DEFAULT_VIDEO_SECONDS = 60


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


def _fetch(url: str, timeout: int = 25, limit: int = MAX_BYTES,
           kind: str = "image/") -> tuple[bytes, str] | None:
    if not url or not str(url).startswith("http"):
        return None
    try:
        req = urllib.request.Request(str(url), headers={"User-Agent": BROWSER_UA})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            mime = (resp.headers.get("Content-Type") or "").split(";")[0].strip()
            raw = resp.read(limit + 1)[:limit]
    except Exception:
        return None
    if not raw:
        return None
    if not mime or not mime.startswith(kind):
        guess = mimetypes.guess_type(str(url))[0]
        mime = guess if guess and guess.startswith(kind) else ("image/jpeg" if kind == "image/"
                                                              else "video/mp4")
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


def _env_int(name: str, default: int) -> int:
    try:
        return max(0, int(os.environ.get(name) or default))
    except (TypeError, ValueError):
        return default


def _duration(path: str) -> float:
    """how long the reel is, so the sampled frames are spread across the whole thing."""
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                              "-of", "json", path], capture_output=True, timeout=30, check=False)
        return float(json.loads(out.stdout.decode() or "{}").get("format", {}).get("duration") or 0)
    except Exception:  # noqa: BLE001 - an unknown length just means sample the default span
        return 0.0


def video_frames(raw: bytes, frames: int | None = None, max_seconds: int | None = None) -> dict:
    """sample a reel's frames and read the text off each one.

    a reel does not have "the" on-image text: it has a caption that changes, a stitched reply, a
    screenshot held up for two seconds. so frames are spread across the duration, read one by one,
    and consecutive repeats collapsed, because a line that stays on screen is one line of evidence
    and not four. this needs ffmpeg on the machine; without it the refusal says so rather than
    returning an empty read that looks like a silent video.
    """
    frames = DEFAULT_FRAMES if frames is None else frames
    max_seconds = DEFAULT_VIDEO_SECONDS if max_seconds is None else max_seconds
    if not frames:
        return {"frames": [], "refusal": "video reading is switched off"}
    binary = tesseract()
    if not binary:
        return {"frames": [], "refusal": "no tesseract binary for frames"}
    if not shutil.which("ffmpeg"):
        return {"frames": [], "refusal": "no ffmpeg binary to cut frames"}
    import pytesseract  # noqa: PLC0415 - optional, only present with the binary
    from PIL import Image

    pytesseract.pytesseract.tesseract_cmd = binary
    with tempfile.TemporaryDirectory() as tmp:
        src = os.path.join(tmp, "reel.bin")
        with open(src, "wb") as fh:
            fh.write(raw)
        span = min(_duration(src) or max_seconds, max_seconds)
        step = max(1.0, span / max(1, frames))
        pattern = os.path.join(tmp, "frame%03d.png")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", src, "-vf", f"fps=1/{step}",
                        "-frames:v", str(frames), pattern], capture_output=True, timeout=180,
                       check=False)
        read = []
        for index, path in enumerate(sorted(glob.glob(os.path.join(tmp, "frame*.png")))):
            try:
                text = _clean(pytesseract.image_to_string(_prepare(Image.open(path)),
                                                          config="--psm 6"))
            except Exception:  # noqa: BLE001 - one unreadable frame must not lose the rest
                continue
            if text:
                read.append({"at": round(index * step, 1), "text": text})
    merged: list[dict] = []
    for item in read:  # a caption held for three sampled frames is one line, not three
        if not merged or merged[-1]["text"] != item["text"]:
            merged.append(item)
    return {"frames": merged, "refusal": None}


def from_video_url(url: str, frames: int | None = None, timeout: int = 180) -> dict:
    """fetch the reel itself, because the thumbnail is the first frame and usually the least useful."""
    if not available().get("route"):
        return {"frames": [], "refusal": available()["why"]}
    fetched = _fetch(url, timeout=max(timeout, 60), limit=VIDEO_MAX_BYTES, kind="video/")
    if not fetched:
        return {"frames": [], "refusal": "video url was not fetchable"}
    return video_frames(fetched[0], frames=frames)


def scan(posts: list[dict], limit: int = 6, url_key: str = "media_url") -> dict:
    """read the first image of up to `limit` posts and report what each one actually said."""
    state = available()
    out = {"route": state.get("route"), "checked": 0, "found": 0, "texts": [], "refusals": []}
    if not state.get("route"):
        out["refusals"].append(state["why"])
        return out
    frames = _env_int("SLEUTH_OCR_VIDEO_FRAMES", DEFAULT_FRAMES)
    for post in posts:
        if out["checked"] >= limit:
            break
        # a reel is read frame by frame; only a still is read from its single image
        video = post.get("video_url")
        url = video or post.get(url_key) or post.get("displayUrl") or post.get("thumbnail")
        if not url:
            continue
        out["checked"] += 1
        with vision.session():  # one dead key must not cost a request per post
            read = from_video_url(url, frames=frames) if video else from_url(url)
        if video:
            text = " | ".join(item["text"] for item in read.get("frames") or [])
            if text:
                out["found"] += 1
                out["texts"].append({"at": post.get("at") or post.get("timestamp"), "url": url,
                                     "text": text, "kind": "video", "route": "tesseract",
                                     "frames": read["frames"]})
            elif read.get("refusal"):
                out["refusals"].append(str(read["refusal"])[:160])
            continue
        if read.get("text"):
            out["found"] += 1
            out["texts"].append({"at": post.get("at") or post.get("timestamp"), "url": url,
                                 "text": read["text"], "kind": "image", "route": read.get("route")})
        elif read.get("refusal"):
            out["refusals"].append(str(read["refusal"])[:160])
    return out
