# thesleuthbooth

*hello, you've reached thesleuthbooth.* <br>
*how can we help you? <br>*
> know your situationship

the real threat actors were men who had you on a roster all along.

### about

an autonomous osint voice receptionist for personal threat intelligence, micro-cheating forensics, and emotional opsec. 

### problem

while most cyber tools today focus on business intelligence, attack/defense for enterprise-grade security, and protecting your data. we're in the business of protecting your heart.

organizations spend millions on threat intelligence and digital forensics to monitor their attack surface, yet individuals navigating modern dating are left completely defenseless against bad actors.

<img width="1728" height="910" alt="image" src="https://github.com/user-attachments/assets/b8b9e367-f126-4892-9f79-0c8042381468" />



### solution

thesleuthbooth is the first situationship as a service (saas) platform built at the intersection of offensive osint and conversational ai.
we operationalize open-source intelligence for personal risk assessment. callers connect to an autonomous voice intake desk that ingests target identifiers, runs real-time cross-platform reconnaissance, and delivers a deadpan, intelligence-grade briefing. with zero judgment, 99.9% uptime, and infinite bandwidth to hear about him.

### capabilities

- **passive recon & footprinting:** mid-call tool execution queries public endpoints across social graphs, watch and listening telemetry, public archives and the open web to map his digital footprint.
- **behavioral anomaly detection:** flags deviations from baseline activity, including suspiciously enthusiastic commenting on a girl named sophia, sudden playlist shifts, and cryptic late-night venmo timestamps.
- **disambiguation, on the record:** one handle is not one person. the desk lists the colliding identities, asks which one is the subject, and pins it, so the report says who was excluded instead of quietly briefing the wrong man.
- **caller evidence, filed honestly:** a screenshot described or uploaded is fingerprinted, its handles and timestamps extracted, and filed as caller-supplied. never as verified.
- **session memory:** the second call about the same subject reuses the last collection and states its age out loud, because a cache presented as a live run is just another bluff.
- **incident response:** translates weak signals into an actionable threat assessment and recommends immediate containment strategies (e.g., enforcing a 4-hour delivery delay, deploying a low-effort "haha" payload, or initiating full roster rotation).

**what each source is worth, and what it is not.** one row per source, the route that actually works today, and the sign it yields. a dash means the source is a named refusal: there is no public route, and the report says so instead of implying an empty result.

| source | route | the sign it yields | what it does in a case |
| --- | --- | --- | --- |
| github | keyless api | identity, public events with timestamps, repo activity | identity anchor, activity clock |
| bluesky | keyless, the account's own pds | profile, likes with their author and hour, replies, follower ledger | who he engages, and at what hour |
| steam | keyless api | identity, presence, playtime | "online, not replying" |
| letterboxd | keyless rss | films watched, ratings, rewatch flag, watch timestamps | co-watch windows (a clock) |
| stats.fm | keyless api | recent streams with utc end times, top artists | listening clock, taste |
| twitch | keyless graphql | channel profile, live state, category, tags | manosphere alarm on his own channel |
| discord | lanyard, opt-in only | status, current activity, spotify track, devices | presence, and a listening clock |
| archive | wayback cdx + pullpush dump | capture dates, post text recovered from captures, reddit bodies the site no longer serves | deleted posts, recovered not proven |
| adult | keyless handle check | a profile existing under his handle on a cam or tube site | handle edge: registration, never use |
| querit | keyed | web mentions | off-platform mentions |
| reddit | free script app (key) | account age, karma, comments, submissions, last activity | his own words, last activity |
| spotify | developer app (key) | public playlists, saved episodes, follower counts | curation clock, podcast saves |
| ghunt | google session (key) | account presence, gaia id, containers | email to google, dormant until a session |
| instagram | apify, metered | profile, posts, engagement, on-image text | his media feed, read frame by frame |
| tiktok | apify, metered | profile, videos, engagement | his media feed |
| x | apify, metered | profile, posts, replies, reposts, last post | public statements, and replies to creators |
| snapchat | apify, metered | public profile, public stories, snap-count delta between two checks | "moved while he was quiet" |
| last.fm | apify, metered | totals, top artists, top albums, scrobbling since | taste, never a clock |
| dating apps (tinder, bumble, hinge, feeld, grindr) | email or phone, via holehe and ignorant | whether an account exists for his address or number | registration only: last active is unobservable |
| linkedin | caller-supplied url, or full name plus city | real name, employer, school | ground-truth pin, before any fuzzy handle match |
| venmo | friends-only ledger | a payment, only if a friend reads it or the caller supplies a screenshot | caller-supplied breadcrumb, never verified |
| imessage | — | — | read receipts are per-conversation and end-to-end |
| whatsapp | — | — | no public presence, last-seen or location; a linked device needs his code |
| apple location sharing | — | — | find my shares account-to-account, never publicly |
| snap map | — | — | location is shared with friends he added; the scraper returns profile and spotlights only |
| audible, podcasts | — | — | no listening api anywhere |
| reverse image search | — | — | tineye, yandex and lens need a browser session or a paid key; a hit is a candidate to pin |

**how the data points join up.** a source is only useful if its output plugs into another source's output, so every signal carries one of three join keys:

- **handles** are edges. stage 4 entity resolution merges profiles into a person when two independent edges agree, so the same man is one row across github, bluesky, reddit and steam, and a pin can narrow which one is him without touching the evidence.
- **clocks** are timestamps in utc. only four sources carry one: letterboxd watch times, stats.fm stream end times, spotify playlist and episode saves, and discord presence. stage 3 lines them up and reports the windows where two independent clocks ran inside six hours, because that is the only version of "he was up" that is not a guess.
- **text** is what the alarm reads. twitch tags and titles, reddit subreddits, bsky posts, and the words inside his memes all run through one watchlist lexicon, so a captionless repost still trips the manosphere alarm on its own text.

**enumeration first, then the sources above.** sherlock and whatsmyname sweep the handle and its variants across thousands of sites; maigret does the same with a tag filter, so `maigret <username> --tags dating,porn` narrows the sweep to the sites this case actually cares about; holehe turns an email into the sites that answer for it, ignorant does the same for a phone number, and blackbird and cupidcrawl add username-to-email correlation and people-search coverage. those tools find the accounts, the adapters above read them, and the capability matrix refuses to blur the two.

**what a registration proves, and what it does not.** mobile dating apps have no public usernames, so a handle sweep returns zero and the only pivot is the address or number the caller supplies: a hit on hinge or okcupid proves an account exists and cannot say whether he swiped yesterday or last logged in during 2023, so the desk states "registered account detected; last active is unobservable via public routes". the same discipline applies to adult platforms, where a regular guy registers a standard viewer account to comment, tip or save favourites and rarely changes the username: `pornhub`, `xhamster`, `chaturbate`, `cam4` and `myfreecams` are checked for his handle, and a hit is filed as a handle edge that joins his gaming or github name to a cam or tube site, with no bio, no linktree and no text needed. it is one edge and it is never a clock: these sites answer an age gate or a login wall from a datacenter ip, so a miss is unverified rather than a clean history. the public replies and likes that do carry clocks come from elsewhere: bsky and x replies to creators, and reddit comment history in nsfw or local r4r subs through the free script app. linkedin is the opposite case: it is not scraped, and a caller-supplied profile, or a full name plus city matched to his linktree or instagram, is filed as a pin so his real name, employer and school are settled before any fuzzy handle match runs. and because guys rarely have many good photos, a caller-supplied solo photo is the input for a reverse image search, which is a candidate to pin rather than a match.

**media is read, not described.** a post that is a picture carries its argument in the pixels, so local tesseract transcribes meme text, stickers and captions verbatim, free and offline: greyscale, tripled, psm 6. a reel is read the same way across time, since its caption changes: frames are sampled over the duration, read one by one, and a line held on screen collapses to one line of evidence. what cannot be read is refused by name, never reported as a silent video or an empty profile.

### target demographic

girls who have already sent the screenshots to six friends and need an automated soc (security operations center) to validate their instincts.

### observation
there is a massive, underserved gap in the investigative services market. right now, if you are experiencing acute uncertainty in an ambiguous romantic arrangement, your options are terrible:
- **hire a licensed private investigator:** even if you could afford a $150/hour retainer, legacy investigative agencies lack the cultural threat intelligence required for modern digital ecosystems. a 52-year-old former detective understands corporate fraud and physical surveillance, not zero-day romantic exploits. if you hand him a folder of evidence and ask him to investigate:
  - why a man liked a girl's photo from 2021 at 1:43 am
  - lateral movement to someone's private spam account
  - an unverified female follower appearing on his spotify profile
  
he will not recognize the indicators of compromise. he does not understand the assignment.
meanwhile, existing mitigation strategies:
- **crowdsource to your group chat:** effective, but high latency. your friends have jobs, sleep schedules, and eventually get tired of analyzing the same three screenshots.
- **manual osint (stalking his following list at 2:14 am):** prone to human error, accidental likes, and emotional spiraling.


### structure

thesleuthbooth is an ai-powered voice intake desk that treats your 2 am overthinking with the operational rigor of a federal intelligence agency with
- **voice intake & triage:** low-latency conversational agent answers the line, extracts target handles, and maintains federal-agency composure while you spiral.
- **cultural-context osint:** mid-call tool calling cross-references public digital footprints. detecting suspiciously enthusiastic commenting patterns, burner/spam account connections, spotify follower anomalies, and cryptic venmo timestamps.

`desk/glossary.py` is the vocabulary layer: 45 sourced terms for how callers actually describe situationships, rendered to `research/GLOSSARY.md` and injected into the intake as grounding, because a caller's own words are the only ontology they will accept.

### market
legacy systems like private investigators were not made for this era of gen z dating market. so we're essentially bridging the gap between traditional investigative services and the modern consumer's need for accessible, culturally relevant romantic intelligence.

traditional private investigators were built for traditional relationship problems. but modern dating has evolved. soft launches, orbiting, breadcrumbing, microcheating, the contemporary romantic landscape requires a different kind of investigative literacy. 

at sleuthbooth, we believe in the living tree doctrine and sit on the uncaptured market segment by the traditional investigative services and cater to the modern gen z dating market. you bring the tea. we bring the due diligence. 

we're disrupting the traditional private investigation industry by making microcheating detection accessible to the chronically online. `# romantic paranoia as a service (rpaas)`, `# situationship as a service`, ` # emotional resource investigating`

instead of drawing cards to tell you he has complicated feelings, thesleuthbooth collects the tea, organises the publicly visible evidence, and gives you a suspiciously professional-looking report. while the former methods rely on intuition, we rely on data and documentation. 

so you no longer have to ask the ubiquitous "universe" if he's the one since the universe has been replaced by a search database. 

> *we don't predict your future. we investigate your present*



### credits and inspiration
sincerely, the autistic friend who doesn't for a second believe "situationships" are anything but wishful thinking but as a girlsgirl is forced to validate this in groupchats every time and put pattern recognition spidey senses to use.

while i have no respect for the institution of situationships, i'm externalising the delulumaxxing yap to be absorbed and dealt with by a neutral, non-judgmental customer service experience to avoid pulling my hair out explaining the "situation" in *situation*ship is that he just doesn't like you very much.

---

## // running the desk

the desk is real. the voice is not wired to a phone number yet.

```
pip install -r requirements.txt               # engine deps; the desk itself is stdlib only

python3 -m recon.cli torvalds                 # collection only
python3 -m recon.cli torvalds --brief         # + situation report
python3 -m desk.chat                          # the intake call, in text
python3 -m desk.webhook                       # http tool endpoint for vapi / elevenlabs
```

the engine (the actual backend) is a headless osint service: fastapi gateway, a staged
pipeline (pivot, then email recon and the collectors, then synthesis), deterministic scoring,
24h dossier ttl. `uvicorn engine.api:app --port 8080` then
`python3 -m engine.demo torvalds --depth surface`. measured latency and the stage contracts are in
the module docstrings under `engine/`.

the honest capability matrix is code, not prose: `recon/sources/capability.py`, served at
`/api/capabilities`. what each source actually returns, probed: [research/SOURCES.md](research/SOURCES.md).
what to put a phone number on: [research/VOICE_STACK.md](research/VOICE_STACK.md). the scoring
vocabulary and its weights: [culture/domain-ontology.md](culture/domain-ontology.md).
