# voice stack — what to put a phone number on

researched 2027-01-01. figures are what the cited sources report, not measurements we took.

## the constraint that decides it

the desk's persona is the product. a deadpan duty officer either lands or does not, and it lands on
delivery: pacing, flatness, the pause before "understood." that pushes toward the best tts, not the
lowest latency. the tool layer is already ours and already provider-agnostic (`desk/webhook.py`), so
switching orchestrators later costs one webhook url.

## the three real options

| | latency (inbound, standard config) | price | notes |
|---|---|---|---|
| **elevenlabs agents** | ~1.04s on real calls (oct 2026 benchmark) | free 15 min/mo, then ~$0.08/min | best voice quality. server tools post straight to a webhook, which is exactly the shape we built. |
| **retell** | 250–400ms standard inbound, ~1.04s real calls | per-minute, competitive | fastest first-audio. less voice character, more call-center energy. |
| **vapi** | 500–800ms standard, ~1.56s real calls | $0.05–0.07/min orchestration, plus stt/llm/tts/telephony at provider cost ($0 with your own keys) | most control, most assembly required. best if we want nebius as the llm mid-call. |

sources: cozzo.io phone-call benchmark (oct 2026), stackbinary and ringlyn pricing comparisons,
agenticsalescall vapi-vs-retell. all january 2027 readings.

## recommendation

**start on elevenlabs agents.** reasons, in order:

1. the voice is the joke. flat delivery is the entire bit, and elevenlabs is the best at flat.
2. it has a real free tier (15 min/month) so the first demo costs nothing, and the paid step is
   ~$0.08/min. a hundred six-minute calls is roughly $48. estimate, not a quote.
3. its server tools map one-to-one onto `POST /tool/<name>`, which is already written and tested.
4. if latency becomes the complaint, retell is a config swap, not a rewrite.

**keep the vapi path open** for the version where we want nebius glm as the in-call brain, since vapi
bills orchestration only when we bring our own stt/llm/tts keys.

## what is missing to make a real call

- an elevenlabs (or retell) account and an api key. none is present in the workspace.
- a phone number: elevenlabs and retell both resell telephony, or we bring a twilio number.
- a public https endpoint for the tool webhook. `desk/webhook.py` runs locally; it needs a tunnel or
  a small deploy for the platform to reach it. this is the actual blocker, and it is a five minute
  fix once the account exists.

## the self-hosted alternative

pipecat or livekit agents + deepgram + cartesia + twilio gives full control and no per-minute
platform fee, at the cost of owning the turn-taking, barge-in, and telephony plumbing. not worth it
for a desk whose differentiation is a personality and a tool layer.

## one design note for the voice version

`pull_footprint` takes three to six seconds against four live sources. on a phone call that is a
long silence, so the persona says "checks are running" in one line and then goes quiet, which is
also exactly what a real duty officer does. do not fill that gap with chatter. the silence is
on-brand.
