# sleuthbooth — build spec

status: every layer below is built and runs end to end in text. **telephony is the only missing
layer.** the three gaps that used to sit in this file (disambiguation, caller evidence, session
memory) landed 2027-01-01 and are documented where they live.

the readme is the pitch. this file is the machine.

## the one design rule

the product is not the voice. the product is a tool layer that only says things it can cite, plus a
persona that refuses to turn evidence into a verdict. every architectural choice below serves that.

## layers

```
caller ──voice──▶ desk (persona + tool loop) ──▶ recon (public sources) ──▶ brief (report)
                        │                    │                                ▲
                        │                    └── identity (who is this?)      │
                        ├── memory (this caller, this subject, last 30 min) ───┤
                        └──────────── docket (evidence, urls, confidence) ─────┘
```

### 1. `recon/` — the tool layer
- `net.py` — one user agent, 15s timeouts, 15min disk cache, no dependencies.
- `signals.py` — `Signal` (source, kind, observed, url, confidence) and `Docket` (the file).
  confidence is a four-rung ladder: `confirmed`, `partial`, `blocked`, `unavailable`.
  nothing enters the docket without a url, because an investigation without evidence is a vibe.
- `sources/` — one adapter per platform. `capability.py` holds the capability matrix, including
  every source that does not exist, and `registry.py` reports it. see `research/SOURCES.md` for the
  probe log behind it. sixteen sources: ten reachable, and four of those are metered (`instagram`,
  `tiktok`, `x`, `snapchat`) so they never run unless named in `--sources` or `SLEUTH_ALLOW_METERED=1`.
  reddit becomes an eleventh the moment a free script app's id and secret are in the env. five dormant
  or keyless, one that is the caller. x is a named refusal, not a gap: it is in the matrix precisely so the audit can say so.
- `vision.py` — one image read, four routes, the free ones first, walked until one answers. `GEMINI_API_KEY`
  (`gemini-2.5-flash`) is checked first, then `VISION_BASE_URL` + `VISION_API_KEY` for any
  openai-compatible free provider (groq, openrouter, cerebras), then `NEBIUS_API_KEY`.
  `SLEUTH_VISION_MODEL` overrides the model. no key means the file is reported as filed but not
  read. a key that authenticates but has no credit is the failure mode this project keeps hitting
  (gemini 403 "free tier is not available for this project", mistral 402 "you need a subscription"),
  so a billing refusal falls through to the next route and every refusal is reported when none
  answer. `python -m recon.vision` probes with a 1x1 png and says which route actually read, because
  "a key exists" and "a key can read" are different facts and only one of them was being checked.
- `identity.py` — candidates, disagreement, and the caller's pin. see below.
- `sources/evidence.py` — caller-supplied material. see below.

### 2. `desk/` — the intake desk
- `persona.py` — the voice. deadpan, zero judgment, no verdicts, and a hard rule that real distress
  drops the bit entirely.
- `tools.py` — thirteen tools the model uses mid-call: `open_case`, `pull_footprint`,
  `read_activity`, `record_observation`, `record_engagement`, `check_asymmetry`, `list_candidates`,
  `pin_subject`, `add_evidence`, `recall_prior`, `flag_signal`, `source_audit`, `file_briefing`.
  the two arithmetic tools (`record_engagement`, `check_asymmetry`) exist because a caller's feeling
  is not a finding and a timestamp is.
- `agent.py` — the tool loop. model returns tool calls, desk executes, model speaks. five hops max.
  a caller turn containing dating vocabulary arrives with a grounding note attached.
- `llm.py` — nebius token factory, openai-compatible, liat's own credits. `glm-5.3-flash` for the
  live call, `glm-5.4` when a briefing needs a harder read. verified tool-calling 2027-01-01.
- `memory.py` — session memory. see below.
- `glossary.py` — 45 sourced terms for how callers describe situationships, rendered to
  `research/GLOSSARY.md`. vocabulary, not evidence.
- `chat.py` — the call without the voice. `python3 -m desk.chat`
- `webhook.py` — `POST /tool/<name>`, plus vapi and elevenlabs payload shapes. any hosted voice
  platform can point at this instead of hosting tools itself.

### 3. `brief/` — the report
- `analyse.py` — nine heuristics, each named in the output so the briefing can be argued with:
  late-night share, account freshness, follower ratio, presence, mention extraction, silence,
  deep-archive engagement, activity asymmetry, and cross-source **handle collision**.
- `render.py` — situation report: footprint, activity read, flagged signals, assessment,
  containment options, and a mandatory **source audit** listing what refused and what does not
  exist. the pin and the caller's own material appear in sections 1 and 2, labelled as such.

## disambiguation: one handle is not one person

the first live test resolved `torvalds` to github (portland), steam (indonesia) and letterboxd
(jurassic world rebirth, four stars). three people, one string.

- `recon/identity.py` lists every identity the docket can support, names the fields they disagree
  on, and records the caller's pin as a `manual`, `partial` signal. excluded identities stay in the
  file, marked, because deleting them would hide the reason the desk asked.
- the desk asks: `pull_footprint` returns `disambiguation.required` with labelled candidates, the
  persona stops, and `pin_subject` files the answer. `read_activity` refuses an excluded source.
- the engine asks over REST: `GET /api/cases/{id}/candidates`, `POST /api/cases/{id}/pin`, and an
  optional `pin` on `POST /api/cases/start` for a client that already knows.
- stage 1 still marks handle permutations as candidates rather than matches. that was always right.
  what changed is that the candidate set is now something a caller can resolve instead of a note in
  the report.
- **a pin narrows identity, never evidence.** entities on other handles leave the identity graph,
  the signals they produced stay, and the score is unaffected. excluding a handle says who the
  subject is not; it is not a reason to delete what a source said.

## caller evidence: the screenshot in the group chat

`recon/sources/evidence.py`, source name `manual`, and the only source in the matrix that is never
verified. `add_evidence` takes what the caller describes and, optionally, a file.

- extraction is deterministic: handles, urls, dates (iso, d/m/y, month names), times, and the
  platform names in the text. no model, no guessing, nothing invented from plain prose.
- an attachment is fingerprinted (sha256, size, mime) and read only if `NEBIUS_API_KEY` and
  `SLEUTH_VISION_MODEL` are configured. otherwise the signal says the file was filed and not
  understood, because a file that was filed is not a file that was understood.
- every one of these lands as `partial`, attributed to the caller, and the report prints them under
  "caller-supplied, not verified by the desk".

## session memory: the second call is cheaper and says so

`desk/memory.py`. a snapshot of the last collection per caller and subject, 30 minute ttl, plain
json under `.state/memory`.

- `pull_footprint` restores a fresh snapshot instead of re-running four adapters, and returns
  `reused` with the age in minutes. the persona has to say the age out loud. a cache presented as a
  live collection would be the same lie as a source that bluffs.
- caller observations recorded before a restore survive it: snapshots merge, they do not overwrite.
- `recall_prior` lists what this caller has asked about before, so nobody repeats themselves.
- `fresh: true` forces collection. the engine keeps its own prior-lore path through the graph.

## honest limits, by design

| capability | status | why |
|---|---|---|
| github identity + event timestamps | live | public api, token optional |
| bluesky identity, follower ledger, posts | live | `public.api.bsky.app`, no auth |
| bluesky **like history** and replies | live | like records are public on the account's own PDS; the hour is when he liked it |
| letterboxd watch activity | live (partial) | rss only, api is dead, handle not ownership-verified |
| steam presence + playtime | live | public xml profile |
| caller-supplied evidence | live, never verified | the caller is a source, not an authority |
| google account presence (ghunt) | needs-key | an authenticated google session; the desk never logs in as anyone |
| spotify listening telemetry | needs key | client-credentials app required |
| lastfm scrobbles | needs key | api key required |
| reddit account, comments, submissions | live with a free script app | unauthenticated json is 403, but oauth client_credentials reads public comments for nothing |
| venmo payment ledger | unavailable | no public api since 2016, feed friends-only since may 2026, client-rendered profile |
| instagram profile, posts, engagement | live, **metered** | no public read api; `apify/instagram-scraper` at $0.0023 per item, capped and opt-in |
| tiktok follows | unavailable | the scraper returns videos and the author block, never the following list |
| x profile, posts, replies, last post | live, **metered** | no free read api; `apidojo/tweet-scraper` at $0.0001 per tweet. likes he made are not public on any plan |
| snapchat public profile and stories | live, **metered** | no account api at all; `tri_angle/snapchat-scraper` at $0.005 per profile, public add page only |
| imessage last seen | unavailable | there is no last-seen to read: receipts are per-conversation and end-to-end. a `chat.db` the caller owns is parsed instead |

the desk says these out loud mid-call. a receptionist that bluffs about its tools is worse than no
receptionist at all.

## running it

```bash
python3 -m recon.cli torvalds                      # collection only
python3 -m recon.cli torvalds --brief              # + situation report
python3 -m desk.chat                               # interactive intake call
python3 -m desk.chat --once "he liked a 2021 photo at 1:43am, github torvalds"
python3 -m desk.webhook                            # http tool endpoint for vapi/elevenlabs
uvicorn engine.api:app --port 8080                 # the headless engine, docs at /docs
python3 -m engine.demo torvalds                    # engine, in a terminal
```

env: `NEBIUS_API_KEY` (or `NEBIUS_STATIC_KEY_ID` + `NEBIUS_STATIC_KEY_SECRET`) for the desk,
optional `GITHUB_TOKEN_2` for the higher rate limit, optional `SPOTIFY_CLIENT_ID` +
`SPOTIFY_CLIENT_SECRET` for stage 3, optional `GEMINI_API_KEY` (free tier, checked first) or `NEBIUS_API_KEY` for screenshots and avatar
tags, with `SLEUTH_VISION_MODEL` to pick the model. every
variable and its fallback is listed in `.env.example`; nothing there is required to start.

## next

1. telephony. `research/VOICE_STACK.md` has the comparison and the recommendation. it is the last
   layer, and the desk already exposes the two shapes a hosted voice platform wants: a tool webhook
   and a REST engine.
2. optional keys, not code: spotify so stage 3 runs on live cases instead of reporting blocked, and a
   working vision key (gemini, mistral, or any openai-compatible free provider) so caller screenshots
   are read rather than filed.
3. metered routes are opt-in on purpose. a default that spends money on every intake is a trap, so
   `collect_all` names the skipped source and says why instead of running it.
