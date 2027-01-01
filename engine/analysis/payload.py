"""plain-text payload for any downstream client: a voice synthesizer, a dashboard
tooltip, a webhook body. no markdown, no json, no formatting the caller has to parse.

this is the join between the engine and the voice layer, and it is deliberately the only
join. everything upstream of it is structured data; everything downstream is words.
"""

from __future__ import annotations

from ..schemas import Dossier

OPENER = "thesleuthbooth. situation report on {seed}."


def plain_text(dossier: Dossier) -> str:
    lines: list[str] = [OPENER.format(seed=dossier.subject.get("seed", "the subject"))]

    surface = dossier.surface
    if surface and surface.resolved:
        bits = [f"handle {surface.handle}"]
        if surface.followers is not None:
            bits.append(f"{surface.followers} followers")
        if surface.avatar_tags:
            bits.append("photo reads as " + ", ".join(surface.avatar_tags[:3]))
        lines.append("resolved on " + ", ".join(surface.sources or []) + ": " + "; ".join(bits) + ".")
    else:
        lines.append("nothing resolved on the surface check, so everything below is thin.")

    live = [entry for entry in dossier.source_audit if entry.status == "live"]
    lines.append(f"{len(live)} source(s) returned live data, {len(dossier.entities)} identifiers found.")

    for signal in dossier.signals:
        if signal.kind == "temporal_cooccurrence":
            observed = signal.observed
            pairs = observed.get("pairs") or []
            if pairs:
                first = pairs[0]
                delta = first.get("delta_minutes") or int((first.get("delta_hours") or 0) * 60)
                lines.append(
                    f"temporal hit: {observed.get('with')} logged {first.get('film')} within "
                    f"{delta} minutes of the subject, inside a {observed.get('window_hours')} hour window."
                )
        if signal.kind == "new_follows" and (signal.observed.get("burner_candidates") or []):
            burners = signal.observed["burner_candidates"]
            lines.append(
                f"graph movement: {len(burners)} new follow(s) on {signal.observed.get('source')} "
                f"with burner shape, including {burners[0].get('handle')}."
            )
        if signal.kind == "off_baseline_co_watch":
            lines.append(
                "taste deviation: " + ", ".join(signal.observed.get("films") or []) +
                " sits outside the subject's own logged films."
            )
        if signal.kind == "email_registration" and (signal.observed.get("sensitive") or []):
            lines.append(
                f"email trail: {signal.observed.get('email')} is registered on "
                + ", ".join(signal.observed["sensitive"][:4]) + "."
            )
        if signal.kind == "unlisted_public_playlist":
            names = [p.get("name") or p.get("id") for p in (signal.observed.get("playlists") or [])]
            lines.append(
                f"spotify: {signal.observed.get('count')} public playlist(s) exist that are not published to the "
                "profile, including " + ", ".join(str(n) for n in names[:3]) + "."
            )
        if signal.kind == "playlist_collaborator":
            lines.append(
                f"shared playlist: {signal.observed.get('account')} added "
                f"{signal.observed.get('tracks_added')} track(s) to {signal.observed.get('playlist')}."
            )
        if signal.kind == "baseline_established":
            lines.append("first file on this subject: baseline stored, no deviation to report yet.")

    score = dossier.score
    if score is None:
        lines.append("no score. the run did not finish.")
    elif score.value is None:
        lines.append("no score. " + score.rationale)
    else:
        lines.append(f"roster risk {score.value} out of 100, band {score.band}.")
        for indicator in (score.indicators or [])[:3]:
            lines.append(f"  {indicator.label}, plus {indicator.weight}.")

    if dossier.verdict:
        lines.append(dossier.verdict)

    unavailable = [entry for entry in dossier.source_audit if entry.status in ("unavailable", "blocked", "needs-key")]
    if unavailable:
        lines.append(
            "what i could not see: "
            + "; ".join(f"{entry.source} ({entry.status})" for entry in unavailable[:6]) + "."
        )

    if dossier.pinned:
        dropped = f", {dossier.excluded_entities} observation(s) on other handles excluded" if dossier.excluded_entities else ""
        lines.append(f"the caller pinned this case to the handle {dossier.pinned.get('handle')}{dropped}.")

    if dossier.prior_lore:
        lines.append(f"this subject has {len(dossier.prior_lore)} earlier file(s) in the graph.")

    lines.append(f"case {dossier.case_id}, expires {dossier.expires_at}.")
    return "\n".join(lines)
