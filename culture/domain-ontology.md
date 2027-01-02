# domain ontology & deterministic heuristics: thesleuthbooth

status: reconciled with the code on 2027-01-01. `engine/analysis/threat_score.py` is the
authority; this file is the argument you can have with it. `tests/test_stages.py` fails if the
weight table below drifts from `WEIGHTS` in that file, because a spec that quietly disagrees
with the scorer is worse than no spec.

## core objective

thesleuthbooth is an automated osint and personal threat-intelligence engine. the thesis:
"situationships" are a euphemism for low effort or active roster management. the job is to
translate chronically online pattern recognition into deterministic, testable python, and to
refuse to output a number that the evidence does not support.

## the one scoring rule

an indicator without evidence contributes nothing. every point in the score comes from a
signal with a url or a concrete observed value, and a case with no live source and no resolved
identity returns `null`, band `insufficient`, rather than a flattering zero.

## indicator table

| indicator id | weight | signal kind | gate |
|---|---|---|---|
| `stealth_dating_app_presence` | 30 | `email_registration` + `username_presence` | both routes independently name a dating-shaped platform. one route alone is already counted below, so this is corroboration, not a second charge for the same fact |
| `hidden_alt_account` | 25 | `username_presence`, `email_registration` | handle claimed on a dating-shaped platform, or one email registered on 25+ sites |
| `deep_archive_dump_lurk` | 22 | `deep_archive_engagement` | post age >= 365 days, not the caller's own post, AND (carousel media OR interaction between 00:00 and 04:00). caller-supplied |
| `email_linked_dating_app` | 20 | `email_registration` | an address from stage 2 is registered on hinge, bumble, tinder, feeld, grndr, raya and friends |
| `active_online_ignoring` | 18 | `activity_asymmetry` | newest public activity is later than the caller's unanswered message AND the gap is >= 3 hours. caller supplies the message time |
| `co_watch_off_baseline` | 18 | `off_baseline_co_watch` | a co-watched title sits outside the target's own logged films |
| `burner_new_follow` | 15 | `new_follows` | a new follow with burner shape (no avatar, empty bio, <= 5 followers, account <= 90 days, generated-looking handle) |
| `unlisted_public_playlist` | 14 | `unlisted_public_playlist` | a public playlist that is deliberately absent from the profile listing |
| `late_night_activity` | 12 | any activity signal | late-night share >= 30% of sampled timestamps, 01:00 to 04:00 |
| `co_watch_in_window` | 10 | `temporal_cooccurrence` | same film, both logged inside the window (default 6h) |
| `playlist_collaborator` | 8 | `playlist_collaborator` | an outside account adding tracks to a shared playlist. one indicator however many playlists, because five playlists is not five times the finding |
| `unfollow_burst` | 8 | `unfollows` | 3+ accounts dropped since the stored snapshot |
| `account_freshness` | 8 | tier-1 surface | primary account younger than 120 days |
| `synchronised_activity_window` | 12 | `cross_source_window` | at least 2 windows where two independent sources were both active for the same subject inside 6h. letterboxd pubDate carries a per-user timezone offset, so the window is 6h and the signal is `partial` |
| `saved_track_burst` | 8 | `saved_track_burst` | 6+ tracks saved inside 60 minutes. a bulk import looks identical, so this is a window to read, not a finding |
| `manosphere_consumption` | 14 | reddit history, follows, public text, twitch channel | public attachment to manosphere-adjacent spaces, matched through `recon/watchlist.py`: a subreddit he posts in, a watched account he follows, jargon he writes, or the category and tags on his own channel. nobody's watch history is public, so this reads what he said and joined, never what he viewed |
| `adult_handle_edge` | 16 | adult platform profiles | the same handle resolves to a profile on a cam or tube site (chaturbate, xhamster, pornhub, cam4, myfreecams). a regular viewer account needs no bio and no linktree, so the handle itself is the edge. registration only: these sites answer an age gate or a login wall, so a miss is unverified and use is never observable |
| `phone_linked_dating_app` | 20 | phone reverse lookup (`ignorant`) | the caller's number is registered on a dating platform. mobile dating apps have no public usernames, so a handle sweep returns nothing and the number is the pivot. account existence only: last active is unobservable via public routes, and the evidence says so |
| `multi_platform_presence` | 5 | `username_presence` | 8+ public profiles under one handle |

## bands

| band | score | verdict shape |
|---|---|---|
| `clear` | 0 to 24 | nothing crossed a threshold. absence of signals is a finding, not a promise |
| `elevated` | 25 to 54 | pattern present, strength moderate. the file supports asking one direct question |
| `high` | 55 to 100 | multiple indicators of compromise. the desk still refuses to call it a verdict about a person |
| `insufficient` | `null` | no source returned live data, or no identifier resolved. a zero would be a lie |

## the two caller-supplied rules

these exist because the signal they need is not public. they are filed at `partial`
confidence, labelled caller-supplied in the report, and they never pretend otherwise.

**deep archive dump lurk** (the "1:43am like on a 2021 photo" rule). the caller gives two
timestamps and the media type. the desk computes `post_age_days` and `interaction_hour`.
a year-old post is profile excavation rather than feed scrolling, and the desk says so
without claiming it saw the like.

**active status vs reply asymmetry** (the "active but ignoring you" rule). the caller gives
when their message went unread; the desk compares it against the newest timestamp it actually
collected. it reports the gap in hours. it does not report what the gap means.

## deliberately not implemented, and why

| rule from the pitch | status | reason |
|---|---|---|
| cryptic venmo ledger (emoji notes, 22:00 to 03:00) | not implemented | venmo closed its public api to new integrations in 2016 and flipped new accounts to friends-only feeds in may 2026. the profile page is client-rendered. there is no honest source, so the rule stays a caller observation |
| stealth dating app via avatar perceptual hash | not implemented | needs an indexed corpus of dating-profile photos, which does not exist publicly. the email route (holehe) and the username route (maigret) are the two that do exist |
| instagram comment velocity, story activity | not implemented | no public read api. a managed scraper is a paid dependency and a legal position we have not taken |
| "he liked a girl's 2021 post" as a collected fact | not implemented | requires the caller's own logged-in view of a private interaction. the desk never logs in as anyone, so this arrives as a caller observation or not at all |

## adding a rule

1. emit a signal with a `kind` that names the observation, not the conclusion
2. add the id and weight to `WEIGHTS`, and a row to the table above
3. gate it on evidence in `compute()`. if you cannot write the evidence line, the rule is a
   vibe and it does not ship
