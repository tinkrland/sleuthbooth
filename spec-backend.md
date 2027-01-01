# sleuthbooth engine — decoupled osint backend

status: runs end to end, no telephony, no voice coupling.

the desk is now a client. this is the thing it calls.

## the contract, first

everything else in this file is an implementation detail of these four endpoints.

```http
POST /api/cases/start          -> tier 1 in the budget, workers dispatched
GET  /api/cases/{id}/intel      -> progress or the finished dossier
GET  /api/cases/{id}/briefing   -> plain text, ready for a voice synthesizer
GET  /api/cases/{id}/candidates -> every handle the case found, seed first
POST /api/cases/{id}/pin        -> {"key": "tyler"} the caller says which one is the subject
DELETE /api/cases/{id}          -> purge early, because 24h is a ceiling not a promise
```

a pin is optional, and the case is honest without one: `candidates` reports `required: true` when
stage 1 found more than one handle, and the dossier carries `pinned`, `excluded` and
`excluded_entities` either way. pinning narrows the identity graph and never touches the signals or
the score, because excluding a handle says who the subject is not. `POST /api/cases/start` also
accepts `"pin": "tyler"` for a client that already knows.

```bash
curl -s localhost:8080/api/cases/start \
  -H 'content-type: application/json' \
  -d '{"seed":"tyler","candidates":["sophia"],"depth":"standard"}'
```

```json
{
  "case_id": "SB-20270101-tyler-58a790",
  "status": "running",
  "expires_at": "2027-01-02T05:16:40+00:00",
  "dispatched": ["pivot", "email_recon", "letterboxd", "spotify", "social_diff", "vision"],
  "surface": {
    "resolved": true, "handle": "tyler", "followers": 337123,
    "avatar_tags": ["studio backdrop portrait", "corporate headshot pose"],
    "avatar_tags_cached": true, "latency_ms": 145
  },
  "poll": "/api/cases/SB-20270101-tyler-58a790/intel"
}
```

## two-tier latency split, measured

| tier | what | budget | measured (2027-01-01, live) |
|---|---|---|---|
| 1 | surface identity + cached avatar cliche tags | 800ms | **145ms** |
| 2 | stage 1 pivot, then stage 2..n in parallel, then synthesis | 180s deadline | **7.8–8.2s** |

tier 1 runs two probes concurrently (`github`, `bluesky`) and keeps whatever lands inside
`budget - 150ms`. anything slow is not awaited, it is dispatched. the avatar tagger is the
reason the cache exists: a vision call costs seconds, so tier 1 serves cached tags and the
`vision` worker fills the cache for next time. third run on the same subject served tags in
145ms, which is the whole design in one number.

## layers

```
client ──▶ engine/api.py (fastapi, stateless)
                 │  tier 1: workers/surface.py
                 └──▶ engine/queue.py ──▶ celery chain of chords ──▶ stages
                              (thread pool if no broker)                 │
                        stage 1  pivot
                        stage 2  email_recon + letterboxd + spotify
                                 + social_diff + vision, in parallel      │
                 ┌───────────────────────────────────────────────────────┘
                 ▼
         engine/analysis (baseline, threat_score, payload, synthesize)
                 │
                 ├──▶ engine/store.py      redis, 24h hard ttl (fakeredis / memory fallback)
                 └──▶ engine/persistence   postgres+pgvector, or sqlite
```

### workers

| worker | real mechanism | honest limit |
|---|---|---|
| `pivot` (stage 1) | `maigret --top-sites N` (2,500 sites at depth `deep`) **and** `sherlock` concurrently, handle permutations (`tyler_`, `nottyler`), then a bounded crawl of link-in-bio pages (`linktr.ee`, `beacons.ai`, `carrd.co`, `stan.store`) for outbound platform handles and addresses | both enumerators are rate limited from datacenter ips. a variant that resolves is a candidate, not the same person. the crawl stops at `max_depth` / `max_nodes`. absence is not proof. sherlock 0.16 claimed 119 sites for one well-known handle, so its hits are filed `partial` and never count toward multi-platform presence on their own. |
| `email_recon` (stage 2) | `holehe` on every address stage 1 harvested, plus `ghunt email <addr> --json` when a session is present | holehe is loud from datacenter ips, so a negative is not proof. ghunt needs an authenticated google session, which the desk will not manufacture, so it reports `needs-key` until one is handed over |
| `forensics` (stage 3) | no network at all: one utc timeline built from every signal that carries a real clock (`letterboxd` pubDate, `spotify` added_at), then the windows where two independent sources were both active inside 6h, plus bursts of 6+ saves in one hour | a window is arithmetic, not proof: pubDate is diary-log time in each user's own timezone, so it carries a few hours of offset error and the signal stays `partial`. with fewer than two clocked sources the stage reports `blocked` rather than a quiet zero |
| `resolve` (stage 4) | no network: union-find over the dossier's identifiers. joins on identifier equality (a platform profile carrying the handle) and on an email local-part matching a handle, which stays `partial`. handle permutations only merge when a second, independent edge corroborates them | the failure mode of this stage is manufacturing people, so a variant alone stays two people and a co-watch stays an association rather than an identity. nothing here raises the score: it decides which accounts are one person and shows the edges that did it |
| `letterboxd` | rss `pubDate` for both parties, `abs(t1-t2) <= 6h` join, plus same-day fallback on `watchedDate` | `pubDate` is each user's local diary time, so the delta carries a timezone offset. it narrows a window, it does not prove a sofa. |
| `spotify` | resolves the account from the seed, then enumerates playlists itself: profile listing, owner-filtered `/search`, browser scrape, caller ids as a last resort. then `added_at` histograms and `added_by` contributors | needs `SPOTIFY_CLIENT_ID` / `SECRET`. `/users/{id}/playlists` returns 403 on apps created after nov 2024, which is expected. no follower list, no private listening. |
| `social_diff` | bluesky `getFollows` + github `/following` snapshots, set difference vs the stored snapshot, burner heuristic | instagram and venmo have no public route. the playwright path is described and not installed; nothing here pretends otherwise. |
| `vision` | nebius `Nemotron-3.5-Super-VL` on the avatar, asked for cliches only | tags are a vibe check on a photo, filed as `partial`, cached forever keyed by avatar url |

`workers/surface.py` and `recon/` are shared: the desk and the engine read letterboxd through
one parser (`recon.sources.letterboxd.fetch_entries`), so a feed change breaks one place.

## scoring

`analysis/threat_score.py` is deterministic and evidence-gated. an indicator without a url or
a concrete observation contributes nothing.

| ioc | weight |
|---|---|
| two identifiers converging on a dating-shaped platform | 30 |
| hidden alt account | 25 |
| engagement with a post over a year old (caller-supplied) | 22 |
| email linked to a dating-shaped platform | 20 |
| public activity after an unanswered message (caller-supplied) | 18 |
| co-watch outside the target's own taste | 18 |
| new follow with burner shape | 15 |
| public playlist kept off the profile | 14 |
| late-night activity share >= 30% | 12 |
| co-watch inside the window | 10 |
| outside account adding tracks to a shared playlist | 8 |
| unfollow burst | 8 |
| account younger than 120 days | 8 |
| 8+ public profiles under one handle | 5 |

### skeletons: the sources we cannot reach

`recon/sources/capability.py` holds the matrix, and `recon/sources/registry.py` reads it, so
there is exactly one place that says a source is unavailable and exactly one reason per
source. each unreachable source has a module (`venmo`, `instagram`, `tiktok`, `lastfm`,
`reddit`, `ghunt`) built on `_skeleton.Skeleton`: `collect()` records the refusal on the
docket and `lookup()` raises, so a caller that forgets to check `status()` fails loudly
instead of scoring a silent zero as if it had looked. `GET /api/capabilities` reports every
source with `implemented` and `reachable`, and the demo prints the split.

`ghunt` is the exception: real code, dormant by default. see below.

### handing ghunt a session

ghunt 2.x reads one base64 blob from `<HOME>/.malfrats/ghunt/creds.m`: cookies, osids and
an android master token, all belonging to a real google account. the worker takes it either
way, and materialises it into a throwaway home that is deleted after the run:

```bash
GHUNT_CREDS_B64=<blob from the GHunt Companion extension>   # simplest
GHUNT_CREDS_FILE=/path/to/creds.m                           # or point at ghunt's own file
```

the session belongs to the operator, never to the target, and it grants that account a lot
(ghunt's own warning compares the master token to a password), so a throwaway google account
is the right one to burn. google invalidates these sessions regularly; when it does, ghunt
exits non-zero with `master token is invalid` and the audit carries that line verbatim
instead of a silent zero.

`domain-ontology.md` carries the gate for each one, and a test fails if the two drift apart.

measured live on 2027-01-01 with the enumerators actually installed (maigret 0.6.8, sherlock
0.16.2, holehe 1.61, ubuntu 24.04, python 3.12): maigret 40 sites -> 16 claimed, 0 error
lines; sherlock -> 119 claimed; holehe -> 121 modules against a platform mailbox with no
registrations, as expected. the whole pivot stage took 112s wall clock, which is why it runs
in the background and not inside the call.

bands: `0-24 clear`, `25-54 elevated`, `55+ high`, and a separate `insufficient` band with a
**null score** when no source returned live data. a zero would be a lie, so the engine refuses
to print one.

`analysis/baseline.py` compares a target only to themselves over time: stored watch baseline,
jaccard shift, late-night share delta. first case on a subject stores the baseline and says
so instead of manufacturing a deviation.

### spotify discovery, because publishing is not visibility

a playlist can be public and still absent from a profile: `profile visibility -> playlists`
is a separate toggle from `public`. so playlist ids are never required from the caller.

```
1. /users/{id}/playlists      what the profile shows          (403 is normal on new apps)
2. /search?type=playlist      the only route to a public playlist that was never published;
                              query the handle and display name, keep owner.id == subject
3. profile page scrape        js shell, so playwright-only, reported unavailable when absent
4. caller-supplied ids        still accepted, no longer needed
```

`inventory()` merges those routes and sets `listed_on_profile`. anything found by 2 or 4 but
missing from 1 is flagged, scored at 14, and called out in the briefing: a public playlist the
subject chose not to put on their profile is a deliberate act, not an oversight.

the anonymous web token (`open.spotify.com/get_access_token`) is blocked from datacenter ips
with `403 URL Blocked`, so there is no keyless path. a client id is the entry fee.

## persistence

- **case store**: redis `setex`, ttl capped at 86400 and not extendable. fakeredis in-process
  when there is no server, so the expiry path is still exercised; memory as the last resort.
  `GET /api/cases/{id}/ttl` reports the remaining seconds.
- **entity graph**: postgres + pgvector in production (`engine/persistence/schema.sql`),
  sqlite otherwise. holds entities, following-list snapshots, baselines, avatar tags and case
  embeddings. snapshots and baselines deliberately outlive the case ttl, because a set
  difference needs a past and a deviation needs a norm.
- `prior_lore` on a dossier lists earlier cases on the same seed. third run on one seed
  reported 3 earlier files.

## run it

```bash
pip install -r requirements.txt

# api only, thread-pool fallback, no services needed
uvicorn engine.api:app --port 8080

# with redis + celery
export SLEUTH_REDIS_URL=redis://localhost:6379/0
celery -A engine.celery_app worker -c 4 -l info

# with postgres + pgvector
psql $SLEUTH_DATABASE_URL -f engine/persistence/schema.sql

# prove it
python3 -m unittest discover -s tests -v     # 58 tests, no network
python3 -m engine.demo torvalds --candidates dave --depth surface
```

a case runs its stages in order because stage 2 consumes stage 1's output: email recon cannot
reverse-look-up addresses the pivot has not found yet. workers inside a stage run in parallel.
the inline thread pool and the celery chain do exactly the same thing in the same order, which
is what `TestStagedPipeline` asserts.

`GET /healthz` reports which backend each layer actually selected, and every dossier carries
the same `mode` block, so a report can never claim redis when it ran on memory.

## what is not built, on purpose

1. **no telephony.** explicitly out of scope for this pass. the engine has no audio code path.
   this is now the only layer missing from the product as a whole: disambiguation, caller evidence
   and session memory all landed 2027-01-01 and are documented in `spec.md`.
2. **no playwright browser backend.** `social_diff` is public-api only. the stealth-browser
   path for instagram and venmo would need a proxy pool and a login, and a login is where the
   legal position gets bad.
3. **the embedding is a hash fingerprint**, not a semantic vector. it makes "have i looked at
   this person before" cheap and honest. swap in a real embedder before pgvector earns its
   ivfflat index.
4. **no webhook out.** the briefing text is the payload; wiring it to a webhook is a delivery
   concern, not an engine one.
