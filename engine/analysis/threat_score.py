"""threat score. deterministic, auditable, and allowed to say "insufficient".

every point comes from an indicator with an id, a weight and evidence. an indicator
without evidence is not counted, and a case with no live source returns a null score
rather than a flattering zero. the number is a conversation opener, not a verdict.
"""

from __future__ import annotations

from .. import config, forensics
from ..schemas import Dossier, Indicator, Score

WEIGHTS = {
    "hidden_alt_account": 25,
    "stealth_dating_app_presence": 30,
    "deep_archive_dump_lurk": 22,
    "active_online_ignoring": 18,
    "email_linked_dating_app": 20,
    "co_watch_off_baseline": 18,
    "burner_new_follow": 15,
    "late_night_activity": 12,
    "unlisted_public_playlist": 14,
    "co_watch_in_window": 10,
    "playlist_collaborator": 8,
    "unfollow_burst": 8,
    "account_freshness": 8,
    "multi_platform_presence": 5,
    "synchronised_activity_window": 12,
    "saved_track_burst": 8,
    "manosphere_consumption": 14,
    "adult_handle_edge": 16,
    "phone_linked_dating_app": 20,
}

BANDS = ((0, 24, "clear"), (25, 54, "elevated"), (55, 100, "high"))

# one list, in config, so stage 1 (username claimed) and stage 2 (email registered) can
# corroborate each other instead of drifting apart.
DATING_HINTS = frozenset(config.SENSITIVE_SITES)


def _band(value: int) -> str:
    for low, high, name in BANDS:
        if low <= value <= high:
            return name
    return "high"


def _deep_archive(observed: dict) -> tuple[str, list[str]]:
    """the years-old carousel rule. caller-supplied, so it can never be confirmed by us.

    fires on a post at least a year old that was engaged with, and escalates when the
    media was a carousel or the interaction landed between midnight and 04:00.
    """
    label = "engagement with a post at least a year old"
    try:
        age_days = int(observed.get("post_age_days") or 0)
    except (TypeError, ValueError):
        age_days = 0
    if observed.get("author_is_caller"):
        return label, []
    if age_days < 365:
        return label, []
    try:
        hour = int(observed.get("interaction_hour"))
    except (TypeError, ValueError):
        hour = -1
    media = str(observed.get("media_type") or "").lower()
    evidence = [f"post {age_days} days old at engagement"]
    if media == "carousel":
        evidence.append("media was a multi-photo carousel")
    if 0 <= hour <= 4:
        evidence.append(f"interaction at {hour:02d}:00")
    if len(evidence) == 1:
        return label, []
    return label, evidence


def _asymmetry(observed: dict) -> tuple[str, list[str]]:
    """active but ignoring: public activity newer than the caller's last unread message.

    both timestamps are caller-supplied, and the gap has to be at least three hours, so
    a reply that arrived while they were typing does not become an indicator.
    """
    label = "public activity continued after the caller's message went unanswered"
    last_message = observed.get("caller_last_message_at")
    last_public = observed.get("max_public_activity_at")
    if not last_message or not last_public:
        return label, []
    import datetime as dt

    def parse(value):
        try:
            return dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None

    mine, theirs = parse(last_message), parse(last_public)
    if not mine or not theirs or theirs <= mine:
        return label, []
    gap_hours = (theirs - mine).total_seconds() / 3600
    if gap_hours < 3:
        return label, []
    return label, [f"unanswered since {mine.isoformat(timespec='minutes')}",
                   f"public activity at {theirs.isoformat(timespec='minutes')}",
                   f"gap {gap_hours:.1f}h"]


def _consumption(dossier: Dossier) -> tuple[str, list[str]]:
    """public attachment to the manosphere, which is the only version of this claim that is checkable.

    nobody's watch history is public: twitch publishes channels and never viewers, discord publishes
    nothing about a member, and spotify's friend feed answers the caller's own token. so this reads
    what he has said and joined in public, through the watchlist, and says which surface each hit
    came from. one hit is enough to say so; the indicator never guesses at intent.
    """
    from recon import watchlist

    subs: list[str] = []
    handles: list[str] = []
    logins: list[str] = []
    texts: list[str] = []
    for signal in dossier.signals:
        observed = signal.observed or {}
        for key in ("recent_comments", "recent_posts"):
            for item in observed.get(key) or []:
                if item.get("subreddit"):
                    subs.append(item["subreddit"])
                texts.append(item.get("text") or item.get("title") or item.get("body"))
                texts.append(item.get("media_text"))  # the words in the picture, not the account name
        for key in ("follows", "following", "followed", "new_follows", "removed"):
            for item in observed.get(key) or []:
                if isinstance(item, dict):
                    handles.append(item.get("handle") or item.get("did"))
                else:
                    handles.append(item)
        for item in observed.get("recent") or []:
            if isinstance(item, dict):
                texts.extend([item.get("text"), item.get("caption"), item.get("title"),
                              item.get("media_text")])
        texts.extend(observed.get("media_text") or [])
        texts.extend([observed.get("description"), observed.get("game"), observed.get("title"),
                      " ".join(t for t in (observed.get("tags") or []) if isinstance(t, str))])
        for key in ("login", "handle"):
            if observed.get(key):
                logins.append(observed[key])
        if observed.get("watchlist"):
            hits = observed["watchlist"]
            for surface, values in hits.items():
                if surface == "subreddits":
                    subs.extend(values)
                elif surface == "handles":
                    handles.extend(values)
                elif surface == "twitch":
                    logins.extend(values)

    hits = watchlist.scan(subreddits=subs, handles=handles, logins=logins, texts=texts)
    if not hits:
        return "public attachment to manosphere-adjacent spaces", []
    evidence: list[str] = []
    if hits.get("subreddits"):
        evidence.append("posts in " + ", ".join(f"r/{name}" for name in hits["subreddits"][:4]))
    if hits.get("handles"):
        evidence.append("follows " + ", ".join(f"@{name}" for name in hits["handles"][:4]))
    if hits.get("twitch"):
        evidence.append("channel is on the watchlist: " + ", ".join(hits["twitch"][:3]))
    if hits.get("phrases"):
        evidence.append("public text uses " + ", ".join(f"'{word}'" for word in hits["phrases"][:4]))
    return "public attachment to manosphere-adjacent spaces", evidence


def compute(dossier: Dossier) -> Score:
    indicators: list[Indicator] = []

    def add(ioc: str, label: str, evidence: list[str]) -> None:
        evidence = [e for e in evidence if e]
        if not evidence:
            return  # no evidence, no points. this is the rule that keeps the score honest
        indicators.append(Indicator(id=ioc, label=label, weight=WEIGHTS[ioc], evidence=evidence[:6]))

    live = [e for e in dossier.source_audit if e.status == "live"]
    resolved = bool(dossier.surface and dossier.surface.resolved)
    # a collector that ran and found nobody is not coverage. an identifier has to resolve
    # to something before a zero means anything at all.
    has_identity = resolved or any(e.confidence == "confirmed" for e in dossier.entities)
    if not live or not has_identity:
        return Score(
            value=None, band="insufficient", confidence="unavailable",
            rationale=(
                "collectors ran but no identifier resolved to a public profile, so there is nothing to score. "
                "a zero here would be a lie about a person the desk never found."
            ),
            indicators=[],
        )

    collaborators: list[str] = []
    dating_via_email: set[str] = set()
    dating_via_handle: set[str] = set()

    for signal in dossier.signals:
        observed = signal.observed

        if signal.kind == "email_registration":
            registered = [str(s).lower() for s in (observed.get("registered_on") or [])]
            sensitive = [s for s in registered if s in DATING_HINTS]
            dating_via_email.update(sensitive)
            if sensitive:
                add("email_linked_dating_app",
                    f"email registered on {len(sensitive)} dating-shaped platform(s)",
                    [f"{observed.get('email')} -> {', '.join(sensitive)}"])
            if observed.get("registered_count", 0) >= 25:
                add("hidden_alt_account",
                    f"{observed.get('registered_count')} platform registrations under one email",
                    [f"{observed.get('email')} -> {observed.get('registered_count')} sites"])

        if signal.kind == "username_presence":
            sites = [str(s).lower() for s in (observed.get("sites") or [])]
            sensitive = [s for s in sites if s in DATING_HINTS]
            dating_via_handle.update(sensitive)
            if sensitive:
                add("hidden_alt_account",
                    "username claimed on a dating-shaped platform",
                    [f"{observed.get('handle')} -> {', '.join(sensitive)}"])
            if observed.get("profiles_found", 0) >= 8:
                add("multi_platform_presence",
                    f"{observed['profiles_found']} public profiles under one handle",
                    [f"sites: {', '.join(sites[:8])}"])

        if signal.kind == "temporal_cooccurrence":
            pairs = observed.get("pairs") or []
            if pairs:
                add("co_watch_in_window",
                    f"{observed.get('pair_count')} co-watch(es) inside {observed.get('window_hours')}h with "
                    f"{observed.get('with')}",
                    [f"{p.get('film')} delta {p.get('delta_hours')}h" for p in pairs[:4]])

        if signal.kind == "cross_source_window":
            target_windows = int(observed.get("target_windows") or 0)
            if target_windows >= 2:
                sample = next((w for w in (observed.get("windows") or [])
                               if forensics.TARGET in (w.get("subjects") or [])), {})
                add("synchronised_activity_window",
                    f"{target_windows} window(s) where {len(observed.get('sources') or [])} independent sources "
                    f"were both active within {observed.get('window_hours')}h",
                    [f"sources: {', '.join(observed.get('sources') or [])}",
                     f"example {sample.get('start')} to {sample.get('end')}",
                     f"around {', '.join(sample.get('detail') or [])}"])

        if signal.kind == "saved_track_burst":
            bursts = observed.get("bursts") or []
            if bursts:
                biggest = max(bursts, key=lambda b: b.get("count") or 0)
                add("saved_track_burst",
                    f"{len(bursts)} burst(s) of saves, largest {biggest.get('count')} inside "
                    f"{biggest.get('window_minutes')} min",
                    [f"{biggest.get('start')} to {biggest.get('end')}"])

        if signal.kind == "off_baseline_co_watch":
            add("co_watch_off_baseline",
                "co-watched title sits outside the target's own logged taste",
                [f"{film}" for film in (observed.get("films") or [])])

        if signal.kind == "new_follows":
            burners = observed.get("burner_candidates") or []
            if burners:
                add("burner_new_follow",
                    f"{len(burners)} new follow(s) with burner shape",
                    [f"@{b.get('handle')} ({', '.join(b.get('reasons') or [])})" for b in burners[:4]])

        if signal.kind == "unlisted_public_playlist" and observed.get("playlists"):
            add("unlisted_public_playlist",
                f"{observed.get('count', len(observed['playlists']))} public playlist(s) kept off the profile",
                [f"{p.get('name') or p.get('id')} (found via {p.get('found_via')})"
                 for p in observed["playlists"][:4]])

        if signal.kind == "playlist_collaborator":
            collaborators.append(f"{observed.get('account')} on {observed.get('playlist')}")

        if signal.kind == "unfollows" and observed.get("count", 0) >= 3:
            add("unfollow_burst", f"{observed['count']} accounts dropped since last snapshot",
                [f"@{h}" for h in (observed.get("removed") or [])[:5]])

        if signal.kind == "deep_archive_engagement":
            add("deep_archive_dump_lurk", *_deep_archive(observed))

        if signal.kind == "activity_asymmetry":
            add("active_online_ignoring", *_asymmetry(observed))

        share = observed.get("late_night_share")
        if isinstance(share, (int, float)) and share >= 0.3 and signal.worker != "baseline":
            add("late_night_activity",
                f"{round(float(share) * 100)}% of sampled activity falls between 01:00 and 04:00",
                [signal.url or f"{signal.worker}:{signal.kind}"])

    # an adult profile is a handle edge, not a clock: it joins his gaming or github handle to a cam
    # or tube site and says nothing about use. a phone hit on a dating platform is the same kind of
    # claim, one step stronger, because the number had to be verified to register.
    for signal in dossier.signals:
        observed = getattr(signal, "observed", {}) or {}
        source = getattr(signal, "source", None) or getattr(signal, "worker", None)
        if source == "adult" and observed.get("found"):
            whys = {a.get("site"): a.get("why") for a in observed.get("sites") or []}
            add("adult_handle_edge",
                "the same handle is registered on " + ", ".join(observed["found"]),
                [f"{site}: {whys.get(site) or 'profile resolves'}" for site in observed["found"]])
        if source == "ignorant":
            # holehe and ignorant report platform names as the site spells them, the hint list is
            # lowercase, so the comparison has to normalise or a real hinge hit reads as nothing
            registered = {str(s).strip().lower() for s in observed.get("registered_on") or []}
            hits = sorted(registered & {h.lower() for h in DATING_HINTS})
            if hits:
                add("phone_linked_dating_app",
                    f"the number is registered on {', '.join(hits)}",
                    ["account existence only: last active is unobservable via public routes"])
    add("manosphere_consumption", *_consumption(dossier))

    if dating_via_email and dating_via_handle:
        add("stealth_dating_app_presence",
            "two independent identifiers converge on a dating-shaped platform",
            [f"email registration: {', '.join(sorted(dating_via_email)[:4])}",
             f"username claimed: {', '.join(sorted(dating_via_handle)[:4])}"])

    if collaborators:
        add("playlist_collaborator", f"{len(collaborators)} outside account(s) adding tracks to shared playlists",
            collaborators[:5])

    surface = dossier.surface
    if surface and surface.account_created:
        import datetime as dt

        try:
            age = (dt.datetime.now(dt.timezone.utc)
                   - dt.datetime.fromisoformat(surface.account_created.replace("Z", "+00:00"))).days
            if age <= 120:
                add("account_freshness", f"primary account is {age} days old", [surface.avatar_url or "tier-1 surface"])
        except ValueError:
            pass

    if not indicators:
        return Score(
            value=0, band="clear", confidence="confirmed",
            rationale="live sources returned data and nothing crossed a threshold. absence of signals is a finding, "
                      "not a promise.",
            indicators=[],
        )

    raw = sum(i.weight for i in indicators)
    value = min(100, raw)
    top = sorted(indicators, key=lambda i: -i.weight)[:3]
    rationale = (
        f"{len(indicators)} indicator(s) summing to {raw}, capped at {value}. "
        f"strongest: " + "; ".join(f"{i.label} (+{i.weight})" for i in top) + "."
    )
    return Score(value=value, band=_band(value), confidence="confirmed", rationale=rationale,
                 indicators=indicators)


VERDICTS = {
    "high": (
        "the file supports a hard conversation, not a conclusion. the pattern is consistent and it is "
        "documented. ask the direct question, in daylight, in writing, once."
    ),
    "elevated": (
        "there is a pattern and it is thin in places. one indicator is doing most of the work. "
        "the honest next step is one direct question, not another sweep."
    ),
    "clear": (
        "nothing crossed a threshold on public data. if the instinct persists, the evidence is not public, "
        "and no amount of reconnaissance will substitute for asking."
    ),
    "insufficient": (
        "the desk could not see enough to score this. any number here would be manufactured."
    ),
}


def verdict(score: Score) -> str:
    body = VERDICTS.get(score.band, VERDICTS["insufficient"])
    return (f"{body} score {score.value if score.value is not None else 'null'}/100 ({score.band}). "
            "we do not predict your future. we investigate your present.")
