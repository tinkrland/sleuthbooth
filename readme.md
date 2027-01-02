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

- **passive recon & footprinting:** mid-call tool execution queries public endpoints across social graphs, music streaming telemetry, and peer-to-peer payment ledgers to map his digital footprint.
- **the open network, read properly:** bluesky publishes likes and replies as public records on the account's own PDS, so the desk samples what he liked, whose posts they were, what hour he liked them at, and who he replies to. instagram, tiktok, x and snapchat have no public read api, so they run through metered apify actors that are named, priced and capped, and never fire unless asked for. reddit needs only a free script app. a post he deleted is not gone either: the internet archive's capture index dates every snapshot of his profile, and the pullpush reddit dump keeps bodies reddit no longer serves, so the words come back with the hour they were written and are labelled recovered rather than proven deleted. imessage has no last-seen surface at all, and the audit says so instead of implying otherwise. where a post is a picture rather than a sentence, the words in the picture are read: local tesseract transcribes meme text, stickers and overlaid captions verbatim, free and offline, so a repost with no caption still carries the argument it was reposting. a reel is read the same way but across time, since its caption changes: frames are sampled over the duration, read one by one, and a line held on screen collapses to one line of evidence.
- **behavioral anomaly detection:** flags deviations from baseline activity, including suspiciously enthusiastic commenting on a girl named sophia, sudden playlist shifts, and cryptic late-night venmo timestamps.
- **disambiguation, on the record:** one handle is not one person. the desk lists the colliding identities, asks which one is the subject, and pins it, so the report says who was excluded instead of quietly briefing the wrong man.
- **caller evidence, filed honestly:** a screenshot described or uploaded is fingerprinted, its handles and timestamps extracted, and filed as caller-supplied. never as verified.
- **session memory:** the second call about the same subject reuses the last collection and states its age out loud, because a cache presented as a live run is just another bluff.
- **incident response:** translates weak signals into an actionable threat assessment and recommends immediate containment strategies (e.g., enforcing a 4-hour delivery delay, deploying a low-effort "haha" payload, or initiating full roster rotation).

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
