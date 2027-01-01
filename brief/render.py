"""the briefing. a suspiciously professional-looking report assembled from
public evidence, with the uncertainty left in on purpose."""

from __future__ import annotations

import datetime as dt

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
            add(f"- **{sig.source}**{partial} {obs['n']} timestamps. late-night share {obs.get('late_night_share')}. {hours}")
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
