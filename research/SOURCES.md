# source probe log — 2027-01-01

every row below was actually called from the sandbox, not assumed. unauthenticated unless noted.

| source | endpoint | result | what we get |
|---|---|---|---|
| github | `api.github.com/users/{h}` | 200 | identity, followers, created_at, location, bio |
| github | `api.github.com/users/{h}/events/public` | 200 | 60 event timestamps, event mix, repo frequency |
| bluesky | `public.api.bsky.app/xrpc/app.bsky.actor.getProfile` | 200 | did, followers, follows, posts, created |
| bluesky | `.../app.bsky.feed.getAuthorFeed` | 200 | 50 posts with timestamps, likes, replies |
| letterboxd | `letterboxd.com/{h}/rss/` | 200 | watch dates, ratings, rewatch flag |
| steam | `steamcommunity.com/id/{h}/?xml=1` | 200 | steamid64, online state, privacy, member since |
| steam | `.../games?xml=1` | 200 | playtime, only when profile is public |
| reddit | `www.reddit.com/user/{h}/about.json` | **403** | blocked for datacenter ips, browser ua does not help |
| venmo | `venmo.com/u/{h}` | 200 but empty | client-rendered; no `friends_count`, no transactions in html |
| instagram | — | no route | no public read api |
| spotify | `api.spotify.com` | needs key | client credentials app required |
| lastfm | `ws.audioscrobbler.com` | needs key | api key required |

## what the readme promised vs what is reachable

- "social graphs" → **partly real**. bluesky gives a genuine follower ledger with no auth. github
  gives a follow list. instagram does not.
- "music streaming telemetry" → **real but gated**. spotify needs an app registration and the user
  profile endpoint is inconsistent without user auth. lastfm needs a key. both are one key away.
- "peer-to-peer payment ledgers" → **not real in 2026**. venmo shut its developer api to new
  integrations in 2016, and in may 2026 flipped new accounts' payment feeds to friends-only by
  default. the profile page is client-rendered. the only honest path is the caller describing what
  they saw, which the desk files as caller-supplied.
- "cross-platform reconnaissance" → **real for 4 sources**, and the main risk is not coverage, it is
  handle collision. see `recon/identity.py` and `recon/sources/capability.py`.

## legal note

logged-out collection of public pages is the safe side of the line (bright data v. linkedin, and the
2026 reading of it: tos breach is not cfaa). authenticated scraping and private accounts are the
risky side. the desk never logs in as anyone, ever, which is both the ethical position and the
reason it can be shipped.

## if we want to widen coverage later

in rough order of value per unit of effort:

1. reddit via a registered oauth app (free, 100 qpm) — the single biggest missing signal.
2. spotify client credentials — playlists and listening, needs a key only.
3. lastfm — scrobbles, key only.
4. instagram via a managed provider (xpoz has a free tier, hikerapi ~$0.0006/request) — only if
   someone pays, and only logged-out public profiles.
5. strava, goodreads (html), letterboxd full diary — cheap scrapes, low signal.

## glossary research — 2027-01-01

the vocabulary layer (`desk/glossary.py`, rendered to `research/GLOSSARY.md`) is built from pages
that were actually fetched, not recalled. firecrawl v2 scrape and tavily search, both from the
sandbox with keys.

| page | via | what it gave |
|---|---|---|
| `merriam-webster.com/dictionary/situationship` | firecrawl | the dictionary definition, which is the floor for the core term |
| `yougov.com/.../half-of-18-to-34-aged-americans-have-been-in-a-situationship` | firecrawl | base rates: 39% of adults, 50% of 18-34s, 55% started in person, 17% social media, 7% apps |
| `theknot.com/content/gen-z-slang-dating-terms` | firecrawl | 41 terms with definitions, the bulk of the table |
| `bebs.app/blog/gen-z-dating-slang-25-modern-dating-terms-explained` | firecrawl | the 2026 terms: solo-maxxing, pheromone-maxxing, 180-dating, shrekked, and the flag vocabulary |
| `en.wikipedia.org/wiki/Glossary_of_2020s_slang` | firecrawl | cross-check only; the markdown strips the definition table, so nothing is cited from it |
| `threema.com`, `revealchat.fr`, `vice.com`, `dbknews.com`, `merriam-webster.com/wordplay` | tavily | left on read, double texting, soft block, close friends, finsta |

what is *not* in the glossary: terms that turned up only in low-authority listicles or in urban
dictionary mirrors. the rule for a word is the rule for a signal, so if a term had no source worth
citing it did not make the table.
