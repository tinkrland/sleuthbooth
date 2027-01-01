# sleuthbooth — build spec

status: desk runs end to end in text. telephony is the only missing layer.

the readme is the pitch. this file is the machine.

## the one design rule

the product is not the voice. the product is a tool layer that only says things it can cite, plus a
persona that refuses to turn evidence into a verdict. every architectural choice below serves that.

## layers

```
caller ──voice──▶ desk (persona + tool loop) ──▶ recon (public sources) ──▶ brief (report)
                        │                                                       ▲
                        └──────────── docket (evidence, urls, confidence) ───────┘
```

### 1. `recon/` — the tool layer
- `net.py` — one user agent, 15s timeouts, 15min disk cache, no dependencies.
- `signals.py` — `Signal` (source, kind, observed, url, confidence) and `Docket` (the file).
  confidence is a four-rung ladder: `confirmed`, `partial`, `blocked`, `unavailable`.
  nothing enters the docket without a url, because an investigation without evidence is a vibe.
- `sources/` — one adapter per platform. `registry.py` holds the capability matrix, including
  every source that does not exist. see `research/SOURCES.md` for the probe log behind it.

### 2. `desk/` — the intake desk
- `persona.py` — the voice. deadpan, zero judgment, no verdicts, and a hard rule that real distress
  drops the bit entirely.
- `tools.py` — the callable surface the model uses mid-call: `open_case`, `pull_footprint`,
  `read_activity`, `record_observation`, `flag_signal`, `source_audit`, `file_briefing`.
  `record_observation` is the honest escape hatch: anything the caller saw with their own eyes is
  filed as caller-supplied, never as verified.
- `agent.py` — the tool loop. model returns tool calls, desk executes, model speaks. five hops max.
- `llm.py` — nebius token factory, openai-compatible, liat's own credits. `glm-5.3-flash` for the
  live call, `glm-5.4` when a briefing needs a harder read. verified tool-calling 2027-01-01.
- `chat.py` — the call without the voice. `python3 -m desk.chat`
- `webhook.py` — `POST /tool/<name>`, plus vapi and elevenlabs payload shapes. any hosted voice
  platform can point at this instead of hosting tools itself.

### 3. `brief/` — the report
- `analyse.py` — heuristics, each one named in the output so the briefing can be argued with:
  late-night share, account freshness, follower ratio, presence, mention extraction, silence,
  and cross-source **handle collision** (the same handle is not the same person).
- `render.py` — situation report: footprint, activity read, flagged signals, assessment,
  containment options, and a mandatory **source audit** listing what refused and what does not exist.

## honest limits, by design

| capability | status | why |
|---|---|---|
| github identity + event timestamps | live | public api, token optional |
| bluesky identity, follower ledger, posts | live | `public.api.bsky.app`, no auth |
| letterboxd watch activity | live (partial) | rss only, api is dead, handle not ownership-verified |
| steam presence + playtime | live | public xml profile |
| reddit history | blocked | 403 to datacenter ips without oauth |
| venmo payment ledger | unavailable | no public api since 2016, feed friends-only since may 2026, client-rendered profile |
| instagram graph / comments | unavailable | no public read api; needs a paid managed scraper |
| spotify listening telemetry | needs key | client-credentials app required |
| lastfm scrobbles | needs key | api key required |

the desk says these out loud mid-call. a receptionist that bluffs about its tools is worse than no
receptionist at all.

## handle collision is the real threat model problem

the first live test (2027-01-01) resolved `torvalds` to github (portland, or) and steam (indonesia)
and letterboxd (jurassic world rebirth, four stars). three different people, one string. the desk now
flags cross-source disagreement on location and name as a high-severity finding, because the failure
mode of this product is not "found nothing", it is "confidently briefed the wrong man".

## running it

```bash
python3 -m recon.cli torvalds                      # collection only
python3 -m recon.cli torvalds --brief              # + situation report
python3 -m desk.chat                               # interactive intake call
python3 -m desk.chat --once "he liked a 2021 photo at 1:43am, github torvalds"
python3 -m desk.webhook                            # http tool endpoint for vapi/elevenlabs
```

env: `NEBIUS_API_KEY` (or `NEBIUS_STATIC_KEY_ID` + `NEBIUS_STATIC_KEY_SECRET`), optional
`GITHUB_TOKEN_2` for the higher rate limit. nothing else is required.

## next, in order

1. telephony. `research/VOICE_STACK.md` has the comparison and the recommendation.
2. disambiguation step before collection: ask which of the collided identities is the subject,
   and let the caller pin one. right now collision is detected after the fact, and stage 1
   marks every handle permutation as a candidate rather than a match.
3. a `sources/evidence.py` adapter for caller screenshots: caller describes or uploads, the desk
   extracts handles and dates, files them as `manual`. the group chat already does this by hand.
4. session memory across calls: the same caller calling about the same subject twice should not
   re-run collection from zero.
