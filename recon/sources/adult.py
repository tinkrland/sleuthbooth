"""the handle edge on adult platforms: proof of registration, never proof of use.

a regular guy makes a standard viewer account to comment, tip or save favourites, and he is lazy
about the username, so the handle he uses on discord, steam or github is often the handle sitting on
a cam site or an adult tube. that is one edge and it is worth having, because it needs no bio, no
linktree and no text at all: the handle itself is the claim.

what these sites will not give is a clock. a profile here proves an account exists; it says nothing
about when he last opened it, what he paid, or whether he watched anything. several of them answer
an age gate or a login wall to anyone without a session, so "not found" from a datacenter ip is a
maybe, not a no, and this adapter reports unknown rather than inventing absence.
"""

from __future__ import annotations

import urllib.error
import urllib.request

from .. import net
from ..signals import CONFIRMED, PARTIAL, Docket, Signal

NAME = "adult"
METERED = False
CAPS = ("graph",)
WHY = ("registration only: these sites answer an age gate or a login wall, so a hit proves the "
       "handle is registered and never that he logged in, paid or watched; a miss is unverified")
SITES = {
    "chaturbate": "https://chaturbate.com/{handle}/",
    "xhamster": "https://xhamster.com/users/{handle}",
    "pornhub": "https://www.pornhub.com/model/{handle}",
    "cam4": "https://www.cam4.com/{handle}",
    "myfreecams": "https://profiles.myfreecams.com/{handle}",
}
NEGATIVE = ("not found", "does not exist", "no longer available", "page not found",
            "this user has been removed", "could not be found", "sorry, this page")
WALLED = ("age verification", "are you over 18", "sign in to continue", "log in to continue",
          "captcha", "enable javascript")


def status() -> tuple[str, str]:
    return "live", "keyless handle check on cam and tube sites; registration only, never a clock"


def _classify(handle: str, body: str, code: int) -> tuple[str, str]:
    low = body.lower()
    if code == 404:
        return "absent", "404"
    if any(marker in low for marker in NEGATIVE):
        return "absent", "the page says it does not exist"
    if any(marker in low for marker in WALLED):
        return "unknown", "the site answered an age gate or a login wall"
    if handle.lower() in low and len(low) > 500:
        return "found", "the page names the handle"
    return "unknown", f"inconclusive answer (http {code})"


def probe(handle: str, timeout: int = 20) -> dict:
    """one handle, every site, each answer kept as found, absent or unknown."""
    handle = handle.strip("@").lower()
    answers = []
    for site, template in SITES.items():
        url = template.format(handle=handle)
        try:
            req = urllib.request.Request(url, headers={"User-Agent": net.BROWSER_UA})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read(600_000).decode("utf-8", "replace")
                code = resp.status
        except urllib.error.HTTPError as exc:
            body, code = "", exc.code
        except Exception as exc:  # noqa: BLE001 - one walled site must not lose the others
            answers.append({"site": site, "url": url, "status": "unknown",
                            "why": f"unreachable: {type(exc).__name__}"})
            continue
        verdict, why = _classify(handle, body, code)
        answers.append({"site": site, "url": url, "status": verdict, "why": why})
    return {"handle": handle, "sites": answers,
            "found": [a["site"] for a in answers if a["status"] == "found"],
            "absent": [a["site"] for a in answers if a["status"] == "absent"],
            "unknown": [a["site"] for a in answers if a["status"] == "unknown"]}


def collect(docket: Docket, handle: str, quiet_since: str | None = None) -> None:
    handle = handle.strip("@").lower()
    try:
        result = probe(handle)
    except Exception as exc:  # noqa: BLE001
        docket.blocked(NAME, f"{exc}; {WHY}", None)
        return
    if result["found"]:
        docket.add(Signal(NAME, docket.subject, "graph", result,
                          SITES["chaturbate"].format(handle=handle), CONFIRMED,
                          "handle registered on an adult platform; usage, spend and last login are "
                          "not observable here"))
    elif result["absent"]:
        docket.add(Signal(NAME, docket.subject, "graph", result, None, PARTIAL,
                          f"no profile under this handle; {WHY}"))
    else:
        docket.blocked(NAME, WHY, None)
