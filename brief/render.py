"""the briefing. a suspiciously professional-looking report assembled from
public evidence, with the uncertainty left in on purpose."""

from __future__ import annotations

import datetime as dt

from recon import identity as identity_layer
from recon.signals import BLOCKED, PARTIAL, UNAVAILABLE, Docket

CLASSIFICATION = "PUBLIC SOURCE ONLY // NO COVERT COLLECTION // NOT A VERDICT"

CONTAINMENT = [
    ("enforce a 4-hour delivery delay", "removes the reply-speed advantage from any conversation. cheapest available countermeasure."),
    ("deploy a low-effort haha payload", "acknowledges the message, commits to nothing, produces no new information about you."),
    ("hold the roster rotation", "do not add new subjects to the rotation until the current file is closed."),
    ("ask one direct question", "the highest-yield option and the one nobody wants. a direct question resolves in hours what osint resolves in weeks."),
    ("close the file", "if the file only ever contains speculation, the answer is already in that."),
]


def render(docket: Docket, findings: list[dict] | None = None, case_id: str | None = None) -> str:
    findings = findings or []
    case_id = case_id or _case_id(docket)
    lines: list[str] = []
    add = lines.append

    add(f"# situation report // {docket.subject}")
    add("")
    add(f"case {case_id}  ")
    add(f"opened {dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}  ")
    add(f"classification {CLASSIFICATION}")
    add("")

    confirmed = [s for s in docket.signals if s.confidence not in (BLOCKED, UNAVAILABLE)]
    add(f"{len(confirmed)} observations across {len({s.source for s in confirmed})} sources. "
        f"we do not predict your future. we investigate your present.")
    add("")

    add("## 1. footprint")
    add("")
    identity = [s for s in docket.of("identity") if s.confidence not in (BLOCKED, UNAVAILABLE)]
    if not identity:
        add("no identity resolved. the handles you gave do not map to a public account the desk can reach.")
    for sig in identity:
        obs = sig.observed
        bits = []
        for key, label in (
            ("handle", "handle"),
            ("vanity", "handle"),
            ("name", "name"),
            ("display_name", "display name"),
            ("steam_id", "steam id"),
            ("followers", "followers"),
            ("following", "following"),
            ("public_repos", "repos"),
            ("posts", "posts"),
            ("member_since", "member since"),
            ("created_at", "created"),
            ("location", "location"),
            ("privacy", "privacy"),
            ("bio", "bio"),
            ("description", "bio"),
        ):
            if obs.get(key) not in (None, "", []):
                bits.append(f"{label}: {obs[key]}")
        mark = " (partial)" if sig.confidence == PARTIAL else ""
        add(f"- **{sig.source}**{mark} — " + ", ".join(bits))
        if sig.url:
            add(f"  - {sig.url}")
    pin = identity_layer.pinned(docket)
    if pin:
        excluded = ", ".join(f"`{key}`" for key in pin["excluded"]) or "none"
        add("")
        add(f"**subject pinned** to `{pin['key']}` by {pin['pinned_by']}. "
            f"excluded identities: {excluded}. their behaviour is in the file and is not this person's.")
    add("")

    add("## 2. activity read")
    add("")
    activity = [s for s in docket.of("activity") if s.confidence not in (BLOCKED, UNAVAILABLE)]
    if not activity:
        add("no activity sampled.")
    for sig in activity:
        obs = sig.observed
        partial = " (partial)" if sig.confidence == PARTIAL else ""
        if obs.get("n"):
            hours = ", ".join(f"{h:02d}:00 x{c}" for h, c in obs.get("hours", {}).items())
            what = "likes" if obs.get("likes_sampled") else ("posts" if obs.get("posts_sampled") else "timestamps")
            add(f"- **{sig.source}**{partial} {obs['n']} {what}. late-night share {obs.get('late_night_share')}. {hours}")
        if obs.get("liked_authors"):
            names = ", ".join(f"{a['handle']} x{a['count']}" for a in obs["liked_authors"][:6])
            add(f"- **{sig.source}** most liked: {names}")
        if obs.get("replies_sampled") is not None:
            targets = ", ".join(f"{a['handle']} x{a['count']}" for a in (obs.get("reply_targets") or [])[:4])
            add(f"- **{sig.source}** replies: {obs['replies_sampled']} of {obs.get('posts_sampled')} sampled "
                f"(share {obs.get('reply_share')})" + (f", most to {targets}" if targets else ""))
        if obs.get("event_mix"):
            mix = ", ".join(f"{k} x{v}" for k, v in obs["event_mix"].items())
            add(f"- **{sig.source}**{partial} event mix: {mix}")
        if obs.get("top_repos"):
            repos = ", ".join(f"{r} x{c}" for r, c in obs["top_repos"])
            add(f"- **{sig.source}**{partial} most touched: {repos}")
        if obs.get("entries"):
            films = [e.get("title") for e in obs["entries"][:6] if e.get("title")]
            add(f"- **{sig.source}**{partial} recently logged: " + "; ".join(films))
        if obs.get("recent"):
            add(f"- **{sig.source}**{partial} sampled posts:")
            for post in obs["recent"][:6]:
                text = (post.get("text") or "").replace("\n", " ")[:140]
                add(f"  - {post.get('at')} · {text}")
    add("")

    deltas = [s for s in docket.of("counter_delta") if s.confidence not in (BLOCKED, UNAVAILABLE)]
    if deltas:
        add("**counters, compared to the previous reading:**")
        for sig in deltas:
            obs = sig.observed
            moved = ", ".join(f"{name} {obs['deltas'][name]:+g}" for name in obs.get("moved") or [])
            since = obs.get("previous_checked_at") or "no earlier reading"
            add(f"- **{sig.source}** {moved or 'nothing moved'} since {since} "
                f"(checked {obs.get('checked_at')})")
            if not obs.get("comparable"):
                add("  - first reading for this handle: a baseline, not a change")
            elif obs.get("quiet_since"):
                state = ("moved while the caller says he has not replied" if obs.get("moved_while_quiet")
                         else "did not move while the caller says he has not replied")
                add(f"  - caller's claim, no reply since {obs['quiet_since']}: {state}")
            add(f"  - {sig.note}")
        add("")

    manual = [s for s in docket.of("manual") if s.observed.get("pin_kind") != identity_layer.PIN_KIND]
    if manual:
        add("**caller-supplied, not verified by the desk:**")
        for sig in manual:
            obs = sig.observed
            bits = [obs.get("description") or obs.get("what") or "an observation"]
            if obs.get("handles"):
                bits.append("handles: " + ", ".join(obs["handles"]))
            if obs.get("urls"):
                bits.append("links: " + ", ".join(obs["urls"][:3]))
            if obs.get("dates"):
                bits.append("dates: " + ", ".join(obs["dates"][:4]))
            if obs.get("times"):
                bits.append("times: " + ", ".join(obs["times"][:4]))
            attachment = obs.get("attachment") or {}
            if attachment.get("exists"):
                bits.append(f"attachment {attachment.get('mime')} sha256:{attachment.get('sha256')}"
                            + ("" if (attachment.get("read") or {}).get("read") else ", not read"))
            add(f"- {sig.collected_at} · " + " · ".join(bits))
        add("")

    add("## 3. flagged signals")
    add("")
    if not findings:
        add("nothing crossed a threshold. that is a finding too.")
    for item in findings:
        add(f"- **[{item['severity']}]** {item['headline']}")
        add(f"  - {item['detail']}")
        if item.get("evidence"):
            add(f"  - evidence: {item['evidence']}")
        add(f"  - heuristic: {item['heuristic']}")
    add("")

    add("## 4. assessment")
    add("")
    add(_assessment(docket, findings))
    add("")

    add("## 5. containment options")
    add("")
    for option, why in CONTAINMENT:
        add(f"- **{option}** — {why}")
    add("")

    add("## 6. source audit")
    add("")
    add("what the desk could see, what refused, and what does not exist. this section is not optional.")
    add("")
    for sig in docket.signals:
        if sig.confidence in (BLOCKED, UNAVAILABLE):
            add(f"- **{sig.source}** {sig.confidence}: {sig.note}")
    from recon.sources import CAPABILITY

    for name, (status, gives, why) in sorted(CAPABILITY.items()):
        if status in ("unavailable", "blocked", "needs-key") and not any(
            s.source == name for s in docket.signals
        ):
            add(f"- **{name}** {status}: {why}")
    add("")
    add("---")
    add("")
    add("you bring the tea. we bring the due diligence.")
    return "\n".join(lines)


def _assessment(docket: Docket, findings: list[dict]) -> str:
    high = [f for f in findings if f["severity"] == "high"]
    sources = len({s.source for s in docket.signals if s.confidence not in (BLOCKED, UNAVAILABLE)})
    if sources == 0:
        return ("insufficient coverage. the desk resolved nothing it can cite, so any answer here would be "
                "manufactured. supply a handle that exists on a source the desk can reach.")
    if high:
        return (f"{len(high)} high-severity signal(s) across {sources} sources. the file supports asking one direct "
                "question. it does not support a conclusion, and the desk will not write one.")
    if findings:
        return (f"{len(findings)} low-to-medium signal(s) across {sources} sources. nothing here is anomalous on its "
                "own. pattern recognition on public data finds patterns in everything, including silence.")
    return (f"clean read across {sources} sources. no threshold crossed. if the instinct persists, the evidence is "
            "not public, and no amount of reconnaissance will substitute for asking.")


def _case_id(docket: Docket) -> str:
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d")
    slug = "".join(ch for ch in docket.subject.lower() if ch.isalnum())[:12] or "unknown"
    return f"SB-{stamp}-{slug}"
