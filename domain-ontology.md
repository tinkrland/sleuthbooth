# domain ontology & deterministic heuristics: thesleuthbooth


## core objective for the coding agent

you are building the backend intelligence engine for thesleuthbooth, an automated osint and personal threat-intelligence platform.
the core thesis: "situationships" do not exist; they are a euphemism for low effort or active roster management. your job is to translate chronically online pattern recognition into deterministic, testable python heuristics that detect when a target ("him") is breadcrumbing the caller while maintaining secret connections with third parties (e.g., "sophia").
implement the exact deterministic anomaly rules below.

## deterministic pattern rules (indicators of compromise)


### deep-archive photo dump engagement (the "years-old carousel" rule)
- data source: public post metadata (post_created_at, media_type, carousel_slide_count) and interaction timestamps.
- rule: compute post_age_days = (interaction_ts - post_created_at).days.
- trigger condition: post_age_days >= 365 AND post_author != caller.
- severity multiplier (+15 pts): if media_type == "CAROUSEL" (a multi-photo dump) OR interaction_hour between 00:00 and 04:00, upgrade severity to DEEP_ARCHIVE_DUMP_LURK (proves deliberate profile excavation, not accidental feed scrolling).

### active-status vs. reply asymmetry (the "active but ignoring you" rule)
- data source: caller-supplied timestamp of last unread message (caller_last_msg_ts) vs. all scraped public telemetry timestamps (spotify_added_at, letterboxd_logged_at, venmo_tx_ts, new_follow_ts, public_like_ts, last_active_status).
- rule: find the maximum timestamp across all public activity feeds (max_public_activity_ts).
- trigger condition: max_public_activity_ts > caller_last_msg_ts AND (now - caller_last_msg_ts) >= 3 hours.
- classification: ACTIVE_ONLINE_IGNORING_CALLER (mathematically disproves "i haven't looked at my phone all day").

### stealth dating app detection (the "secret hinge/bumble" rule)

#### data source:
- emails extracted during stage-1 link-in-bio / github / domain recon (worker_pivot).
- target's public profile avatars across instagram, spotify, linkedin, and letterboxd.
- trigger conditions:
	- email registration check (holehe): any extracted email returns exists: true on hinge, bumble, tinder, or feeld.
	- cross-platform avatar reuse (perceptual_hash): target's public avatar matches an indexed dating-profile photo or uses a freshly cropped solo photo not yet posted to his main grid.
	- account state change: target suddenly adds a new prompt-style bio or updates his spotify top artists (common pre-dating-app profile refresh behavior).
- classification: STEALTH_DATING_APP_PRESENCE.

### temporal co-occurrence (the "watch party" rule)

- data source: letterboxd public rss feeds (/rss/) or spotify collaborative playlists.
- rule: compare target timestamps against any recurring third-party handle (suspects).
- trigger condition: target.film_title == suspect.film_title AND abs(target.timestamp - suspect.timestamp) <= 6 hours.
- severity multiplier (+25 pts): if film.genre is romance or drama (e.g., the notebook, normal people) AND < 15% of the target's historical watch logs are in that genre, flag as UNAUTHORIZED_WATCH_PARTY.

### lateral movement to secondary/burner nodes (the "spam account" rule)

- data source: recursive link-in-bio crawling (linktr.ee, beacons.ai), username permutations (maigret), and periodic following-list diffs (current_following - previous_following).
- trigger condition: target follows a newly discovered low-follower/high-privacy account (followers < 150, no full name in bio, repeated letters/underscores in handle like sophiaa.priv).
- classification: LATERAL_MOVEMENT_TO_BURNER.

### cryptic ledger micro-transactions (the "venmo emoji" rule)

- data source: public venmo feed (venmo.com<handle>).
- trigger condition: transaction involving a recurring third-party name where note is a single food/drink/transit emoji (🍜, ☕, 🍵, 🚕, 🍷) OR timestamp is between 22:00 and 03:00.
- classification: CRYPTIC_VENMO_LEDGER.

## deterministic scoring & verdict mapping

every triggered rule adds weighted points to threat_score (capped at 100):
- STEALTH_DATING_APP_PRESENCE: +50
- UNAUTHORIZED_WATCH_PARTY: +45
- DEEP_ARCHIVE_DUMP_LURK (years-old photo dump): +40
- ACTIVE_ONLINE_IGNORING_CALLER: +35
- LATERAL_MOVEMENT_TO_BURNER: +30
- CRYPTIC_VENMO_LEDGER: +25

## output verdict rules (for threat_score.py)

- 0–29 (LOW_SIGNAL): "insufficient public telemetry to confirm roster activity, though baseline effort remains suspect."
- 30–69 (ELEVATED_RISK): "multiple indicators of compromise detected. he is active online while ignoring your message and keeping options open."
- 70–100 (CRITICAL_ROSTER_DETECTED): "high-confidence roster management confirmed. this is not a complicated situationship—he simply does not like you very much."
