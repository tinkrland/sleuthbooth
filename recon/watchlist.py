"""the manosphere watchlist: what makes "consuming this" a checkable claim rather than a vibe.

the alarm the desk can honestly raise is not "he was watching" (twitch and discord publish no viewer
or member activity at all) but "he is publicly attached to this world": a subreddit he posts in, an
account he follows, phrases he writes, the category and tags on his own channel.

the lists are deliberately narrow. jargon that only this corner uses, subs that exist for this
argument, and the creators who are named in their own right. a word like "chad" or "the wall" is
left out on purpose: too common, and a false alarm costs more than a missed one here.
"""

from __future__ import annotations

SUBREDDITS = frozenset({
    "theredpill", "redpill", "mgtow", "purplepilldebate", "allpilldebate", "looksmaxxing",
    "truerateme", "whereareallthegoodmen", "seduction", "rateme", "incels",
})

KEYWORDS = (
    "hypergamy", "red pill", "redpill", "black pill", "blackpill", "looksmaxxing", "looksmax",
    "smv", "sexual market value", "femoid", "betabux", "betabuxx", "cock carousel",
    "gynocentrism", "mgotw", "mgtow", "top g", "escaping the matrix", "monk mode",
    "post-wall", "post wall", "briffault", "sperm wars", "roastie", "chadlite",
)

# names, because a stream title or a discord activity says "Andrew Tate" far more often than it
# says "hypergamy". kept as phrases so "tate" alone cannot fire on a surname.
CREATOR_PHRASES = (
    "andrew tate", "tristan tate", "sneako", "fresh and fit", "freshandfit", "myron gaines",
    "pearl davis", "just pearly things", "pearly things", "rollo tomassi", "coach greg adams",
    "better bachelor", "rich cooper", "kevin samuels",
)

TWITCH_LOGINS = frozenset({
    "andrewtate", "tatespeech", "sneako", "freshandfit", "myrongaines", "pearlythings",
    "justpearlythings", "coachgregadams", "betterbachelor", "richcooper", "rollotomassi",
    "strongsuccessfulmale", "fitandfifty", "sandman",
})

BLUESKY_HANDLES = frozenset({
    "andrewtate.bsky.social", "sneako.bsky.social", "pearlythings.bsky.social",
})


def _norm(value) -> str:
    return str(value or "").strip().lower().lstrip("@#")


def reddit_hits(subreddits) -> list[str]:
    """subs he actually posts or comments in, as the api names them."""
    return sorted({_norm(s) for s in subreddits or [] if _norm(s) in SUBREDDITS})


_WATCHED_LOCALS = frozenset(name.split(".")[0] for name in BLUESKY_HANDLES)


def handle_hits(handles) -> list[str]:
    """a handle matches when the name matches, whether or not he is on the same instance."""
    out = set()
    for handle in handles or []:
        name = _norm(handle)
        if name in BLUESKY_HANDLES or name.split(".")[0] in _WATCHED_LOCALS:
            out.add(name)
    return sorted(out)


def twitch_hits(logins) -> list[str]:
    return sorted({_norm(x) for x in logins or [] if _norm(x) in TWITCH_LOGINS})


def text_hits(texts) -> list[str]:
    """phrases that only this corner of the internet uses. one hit is a hit; say which."""
    blob = " ".join(str(t or "").lower() for t in texts or [])
    return sorted({word for word in (*KEYWORDS, *CREATOR_PHRASES) if word in blob})


def scan(subreddits=None, handles=None, logins=None, texts=None) -> dict:
    hits = {
        "subreddits": reddit_hits(subreddits),
        "handles": handle_hits(handles),
        "twitch": twitch_hits(logins),
        "phrases": text_hits(texts),
    }
    return {key: value for key, value in hits.items() if value}
