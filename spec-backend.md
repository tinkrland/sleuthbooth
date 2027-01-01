# sleuthbooth engine — decoupled osint backend

status: runs end to end, no telephony, no voice coupling.

the desk is now a client. this is the thing it calls.

## the contract, first

everything else in this file is an implementation detail of these four endpoints.

```http
POST /api/cases/start        -> tier 1 in the budget, workers dispatched
GET  /api/cases/{id}/intel    -> progress or the finished dossier
GET  /api/cases/{id}/briefing -> plain text, ready for a voice synthesizer
DELETE /api/cases/{id}        -> purge early, because 24h is a ceiling not a promise
```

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
  "dispatched": ["footprint", "letterboxd", "spotify", "social_diff", "vision"],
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
| 2 | 5 collectors in parallel, then synthesis | 180s deadline | **7.8–8.2s** |

tier 1 runs two probes concurrently (`github`, `bluesky`) and keeps whatever lands inside
`budget - 150ms`. anything slow is not awaited, it is dispatched. the avatar tagger is the
reason the cache exists: a vision call costs seconds, so tier 1 serves cached tags and the
`vision` worker fills the cache for next time. third run on the same subject served tags in
145ms, which is the whole design in one number.

## layers

```
client ──▶ engine/api.py (fastapi, stateless)
                 │  tier 1: workers/surface.py
                 └──▶ engine/queue.py ──▶ celery chord ──▶ workers/*  ──┐
                              (thread pool if no broker)                 │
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
| `footprint` | `maigret --top-sites N` (2,500 sites at depth `deep`) + `holehe` for each harvested email | both are rate limited from datacenter ips. maigret reported 0 error lines on a 40-site run and heavy bot-protection on larger ones. absence is not proof. |
| `letterboxd` | rss `pubDate` for both parties, `abs(t1-t2) <= 6h` join, plus same-day fallback on `watchedDate` | `pubDate` is each user's local diary time, so the delta carries a timezone offset. it narrows a window, it does not prove a sofa. |
| `spotify` | client-credentials token, `/playlists/{id}/tracks` `added_at` histogram, late-night share | needs `SPOTIFY_CLIENT_ID` / `SECRET`. no follower list, no private listening, no profile a user has not published. |
| `social_diff` | bluesky `getFollows` + github `/following` snapshots, set difference vs the stored snapshot, burner heuristic | instagram and venmo have no public route. the playwright path is described and not installed; nothing here pretends otherwise. |
| `vision` | nebius `Nemotron-3.5-Super-VL` on the avatar, asked for cliches only | tags are a vibe check on a photo, filed as `partial`, cached forever keyed by avatar url |

`workers/surface.py` and `recon/` are shared: the desk and the engine read letterboxd through
one parser (`recon.sources.letterboxd.fetch_entries`), so a feed change breaks one place.

## scoring

`analysis/threat_score.py` is deterministic and evidence-gated. an indicator without a url or
a concrete observation contributes nothing.

| ioc | weight |
|---|---|
| hidden alt account | 25 |
| email linked to a dating-shaped platform | 20 |
| co-watch outside the target's own taste | 18 |
| new follow with burner shape | 15 |
| late-night activity share >= 30% | 12 |
| co-watch inside the window | 10 |
| unfollow burst | 8 |
| account younger than 120 days | 8 |
| 8+ public profiles under one handle | 5 |

bands: `0-24 clear`, `25-54 elevated`, `55+ high`, and a separate `insufficient` band with a
**null score** when no source returned live data. a zero would be a lie, so the engine refuses
to print one.

`analysis/baseline.py` compares a target only to themselves over time: stored watch baseline,
jaccard shift, late-night share delta. first case on a subject stores the baseline and says
so instead of manufacturing a deviation.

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
python3 -m unittest discover -s tests -v     # 14 tests, no network
python3 -m engine.demo torvalds --candidates dave --depth surface
```

`GET /healthz` reports which backend each layer actually selected, and every dossier carries
the same `mode` block, so a report can never claim redis when it ran on memory.

## what is not built, on purpose

1. **no telephony.** explicitly out of scope for this pass. the engine has no audio code path.
2. **no playwright browser backend.** `social_diff` is public-api only. the stealth-browser
   path for instagram and venmo would need a proxy pool and a login, and a login is where the
   legal position gets bad.
3. **the embedding is a hash fingerprint**, not a semantic vector. it makes "have i looked at
   this person before" cheap and honest. swap in a real embedder before pgvector earns its
   ivfflat index.
4. **no webhook out.** the briefing text is the payload; wiring it to a webhook is a delivery
   concern, not an engine one.
