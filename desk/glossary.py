"""the vocabulary layer: what the caller says, and what it actually describes.

a glossary is not decoration here. the desk takes a call from someone describing a relationship
in the words their generation uses for it, and those words already carry a claim about
structure: who is keeping options warm, who is avoiding a sentence, who is being kept available
without being chosen. reading the vocabulary lets the desk name the pattern in the caller's own
language instead of translating them into therapy-speak they did not use.

three rules, in the spirit of the rest of the repo:

  - every term cites a url. the same rule as a signal: no claim without a source.
  - a word is not evidence. `detectable` marks the terms whose trace can appear in public data;
    everything else exists only in what the caller reports, and the desk says which is which.
  - no term is a verdict. the pattern names a structure, never a person's intent.

`route` names the desk tool that can turn a report into arithmetic rather than a feeling, when
one exists. `research/GLOSSARY.md` is rendered from this table by `python3 -m desk.glossary`,
so the document cannot drift from the data.
"""

from __future__ import annotations

import dataclasses
import re

SOURCES = {
    "mw": "https://www.merriam-webster.com/dictionary/situationship",
    "yougov": "https://yougov.com/en-us/articles/48492-half-of-18-to-34-aged-americans-have-been-in-a-situationship",
    "theknot": "https://www.theknot.com/content/gen-z-slang-dating-terms",
    "bebs": "https://bebs.app/blog/gen-z-dating-slang-25-modern-dating-terms-explained",
    "wikipedia": "https://en.wikipedia.org/wiki/Glossary_of_2020s_slang",
    "threema": "https://threema.com/en/blog/internet-slang-explained",
    "revealchat": "https://revealchat.fr/en/articles/double-texting",
    "vice": "https://www.vice.com/en/article/is-soft-blocking-a-healthy-or-toxic-breakup-trend",
    "dbknews": "https://dbknews.com/2020/01/28/instagram-close-friends-stories-friends-finsta",
    "mwwordplay": "https://www.merriam-webster.com/wordplay/what-does-finsta-mean-fake-instagram",
}

# pattern -> what the desk is allowed to say about it. one line each, no moralising.
PATTERNS = {
    "deniability": "the arrangement is unnamed on purpose; ambiguity is the structure, not a stage of it",
    "roster_management": "several people kept warm so no single one is a loss",
    "low_effort": "attention maintained at the cost of nothing",
    "disengagement": "leaving without saying so",
    "escalation_avoidance": "steering around the next sentence",
    "escalation": "stating terms early, which is the opposite of the above and worth crediting",
    "public_private_split": "visible to some audiences and not others",
    "affection_inflation": "intensity arriving faster than knowledge",
    "self_deception": "the caller supplying the meaning the other person withheld",
    "deception": "a smaller lie where the bigger one would be caught",
    "signalling": "vocabulary that names a flag rather than a behaviour",
    "timing": "seasonal pressure, which explains a start date and nothing else",
    "self_focus": "choosing the single life on purpose, not as a holding pattern",
}


@dataclasses.dataclass(frozen=True)
class Term:
    term: str
    meaning: str
    pattern: str
    read: str
    signal: str
    source: str
    aliases: tuple[str, ...] = ()
    detectable: bool = False
    route: str = ""


def _t(term, meaning, pattern, read, signal, source, aliases=(), detectable=False, route=""):
    return Term(term=term, meaning=meaning, pattern=pattern, read=read, signal=signal,
                source=source, aliases=tuple(aliases), detectable=detectable, route=route)


TERMS: tuple[Term, ...] = (
    # ---- structure and ambiguity -------------------------------------------------------
    _t("situationship",
       "a sexual or romantic relationship nobody has defined, specifically unclear on commitment and future expectation",
       "deniability",
       "the ambiguity is the arrangement. asking what it is, is asking the question the arrangement exists to avoid",
       "caller report only; a public feed can show the pair repeatedly without ever showing a label",
       "mw",
       aliases=("situationships", "situation-ship", "situationship"),
       route="record_observation"),
    _t("talking stage",
       "the early phase of getting to know someone, before anything is defined",
       "deniability",
       "talking with no plan to meet is not a stage, it is a destination. count the plans, not the messages",
       "caller report; message volume is invisible to this desk, so the claim stays the caller's",
       "theknot",
       aliases=("talking stage", "talking stages"),
       route="record_observation"),
    _t("sneaky link",
       "a secret sexual partner, kept off every public surface",
       "deniability",
       "secrecy is the product, so absence of evidence is the expected state and proves nothing either way",
       "detectable only as the negative: no tagged photos, no shared public traces",
       "theknot",
       aliases=("sneaky link", "sneaky links", "sneaky-link")),
    _t("pocketing",
       "refusing to introduce a partner to friends or family, or to post them",
       "public_private_split",
       "this one leaves a real trace: what a person posts is public, and who never appears is a choice",
       "detectable in aggregate: years of public posting with no partner present in any of it",
       "theknot",
       aliases=("pocketing", "pocketed"),
       detectable=True),
    _t("soft launch",
       "revealing a relationship through cropped, obscured or partial photos",
       "public_private_split",
       "a soft launch is a claim with an exit. the crop is the deniability",
       "detectable: a recurring shoulder, hand or interior in the grid with no face and no tag",
       "theknot",
       aliases=("soft launch", "soft-launch", "softlaunch"),
       detectable=True),
    _t("DTR",
       "the define-the-relationship conversation",
       "escalation_avoidance",
       "the fact that the conversation has a name and an acronym is the finding. ask when it was last attempted",
       "caller report only",
       "theknot",
       aliases=("dtr", "define the relationship", "defining the relationship")),
    _t("delusionship",
       "a relationship that exists mainly in one person's idealisation of it",
       "self_deception",
       "the desk does not diagnose this. it reports what is public and lets the caller compare",
       "caller report only",
       "theknot",
       aliases=("delusionship", "delusionships")),

    # ---- roster management -------------------------------------------------------------
    _t("roster",
       "the set of people someone is talking to or dating at once",
       "roster_management",
       "a roster is only a roster if someone is counting. the count is a claim, and it needs the caller's own tally",
       "not directly detectable; overlapping activity across platforms is the closest public proxy",
       "bebs",
       aliases=("roster", "rosters"),
       route="record_observation"),
    _t("benching",
       "keeping someone as an option without committing to them",
       "roster_management",
       "benched people get contact without progression. the pattern is effort that never becomes a plan",
       "caller report; the observable version is long gaps between replies that resume on their schedule",
       "theknot",
       aliases=("benching", "benched", "on the bench")),
    _t("cushioning",
       "flirting with backups while already in a relationship",
       "roster_management",
       "this is the one term here that describes cheating by structure. the desk reports activity, not verdicts",
       "not detectable from public data; a public follow list that grows while a relationship is private is a shape, not proof",
       "theknot",
       aliases=("cushioning", "cushioned")),
    _t("breadcrumbing",
       "giving just enough attention to hold someone's interest without progressing",
       "low_effort",
       "measure it in plans made versus messages sent. breadcrumbing has volume and no calendar",
       "caller report; engagement tool can timestamp the likes, which is the arithmetic version of the complaint",
       "theknot",
       aliases=("breadcrumbing", "breadcrumb", "breadcrumbs", "breadcrumbed"),
       route="record_engagement"),

    # ---- disengagement -----------------------------------------------------------------
    _t("orbiting",
       "stopping direct communication while continuing to watch and react on social platforms",
       "low_effort",
       "present in the audience, absent from the conversation. this is the most checkable claim on the list",
       "detectable: story views, likes and follows with no message. check_asymmetry turns it into counts",
       "theknot",
       aliases=("orbiting", "orbited", "orbit"),
       detectable=True,
       route="check_asymmetry"),
    _t("ghosting",
       "stopping all communication without explanation",
       "disengagement",
       "the absence of a message is data. the absence of a reply to a direct question is the strongest version",
       "detectable as a boundary in the caller's own records; this desk cannot read their inbox",
       "theknot",
       aliases=("ghosting", "ghosted", "ghost")),
    _t("slow fade",
       "ending things by steadily reducing contact instead of saying so",
       "disengagement",
       "a fade has a slope. if the caller has dates, the slope is computable, and that beats an impression",
       "caller report with timestamps; otherwise not visible",
       "theknot",
       aliases=("slow fade", "slow fading", "slow-fade"),
       route="record_observation"),
    _t("zombieing",
       "reappearing after ghosting, usually without acknowledging the ghosting",
       "disengagement",
       "the return is the interesting part: it usually coincides with another option closing",
       "detectable only as a gap in the caller's own thread",
       "theknot",
       aliases=("zombieing", "zombied", "zombie")),
    _t("left on read",
       "a message seen and not answered, with the read receipt proving it",
       "low_effort",
       "a receipt is a timestamp, so this one is arithmetic rather than feeling. record it, do not argue about it",
       "detectable by the caller in their own app, which is exactly why it belongs in the record",
       "threema",
       aliases=("left on read", "on read", "left me on read"),
       route="record_engagement"),
    _t("double texting",
       "sending a second message after no reply to the first",
       "low_effort",
       "the desk takes no position on double texting. it takes a position on patterns of asymmetry",
       "caller report; the desk can count the pattern only if the caller supplies timestamps",
       "revealchat",
       aliases=("double text", "double-text"),
       route="record_engagement"),
    _t("soft block",
       "quietly restricting or removing someone so the relationship ends without a conversation",
       "disengagement",
       "a soft block is designed to be deniable, so the desk reports the effect, not the intent",
       "detectable: a follow that disappears with no message and no confrontation",
       "vice",
       aliases=("soft block", "soft blocking", "soft-block", "soft blocked"),
       detectable=True,
       route="record_observation"),

    # ---- audience control --------------------------------------------------------------
    _t("finsta",
       "a second, private instagram account kept for a smaller audience",
       "public_private_split",
       "two audiences means two versions of the same week. the desk only ever sees the public one",
       "partially detectable: a second handle that surfaces in a bio or a tag, and nothing more",
       "mwwordplay",
       aliases=("finsta", "finstas"),
       detectable=True),
    _t("close friends",
       "an instagram story audience restricted to a chosen list",
       "public_private_split",
       "being on or off that list is a real, dated change in access. ask which side the caller is on, and when it changed",
       "not visible to the desk; visible to the caller as presence or absence of stories",
       "dbknews",
       aliases=("close friends", "close friends story", "close friends list"),
       route="record_observation"),

    # ---- signals and flags -------------------------------------------------------------
    _t("red flag",
       "a warning sign about a person's behaviour",
       "signalling",
       "a red flag is a claim, not a finding. the desk asks what was observed, then dates it",
       "caller report only",
       "bebs",
       aliases=("red flag", "red flags"),
       route="record_observation"),
    _t("green flag",
       "a good sign about a person's behaviour",
       "signalling",
       "green flags are evidence too, and the desk records them with the same rigour. a one-sided case is a bad case",
       "caller report only",
       "bebs",
       aliases=("green flag", "green flags"),
       route="record_observation"),
    _t("beige flag",
       "a quirk that is neither good nor bad, just odd",
       "signalling",
       "the useful part of this term is that it exists at all: not everything is diagnostic",
       "caller report only",
       "theknot",
       aliases=("beige flag", "beige flags")),
    _t("ick",
       "a sudden, often superficial turn-off that ends attraction",
       "signalling",
       "an ick is unrecoverable and unarguable. the desk does not litigate it, and does not count it as evidence about the other person",
       "caller report only",
       "theknot",
       aliases=("ick", "the ick", "icks")),
    _t("rizz",
       "charisma, or the ability to attract by charm",
       "signalling",
       "describes a style of talk, not a pattern of behaviour. not diagnostic",
       "caller report only",
       "theknot",
       aliases=("rizz", "rizzed", "unspoken rizz")),
    _t("loud-looking",
       "stating relationship goals openly on a dating profile",
       "escalation",
       "the opposite of deniability, and worth crediting when it is present",
       "detectable in profile text, where a profile is public",
       "theknot",
       aliases=("loud-looking", "loud looking"),
       detectable=True),
    _t("hardballing",
       "stating expectations before a first date",
       "escalation",
       "this is the behaviour the rest of this glossary describes the absence of. if it is present, say so",
       "detectable in profile text and in the caller's account of the first conversation",
       "theknot",
       aliases=("hardballing", "hardball", "hardballed")),
    _t("future-proofing",
       "asking compatibility questions early on purpose",
       "escalation",
       "an early serious question is a green flag with a timestamp. record it as one",
       "caller report; profile text sometimes shows it",
       "theknot",
       aliases=("future-proofing", "future proofing", "future-proofed")),
    _t("intentional dating",
       "dating only people who match stated values and goals",
       "escalation",
       "a stated standard is checkable against behaviour later, which is what makes it useful",
       "caller report; profile text sometimes shows it",
       "theknot",
       aliases=("intentional dating", "intentional dater")),

    # ---- inflation and deception -------------------------------------------------------
    _t("love bombing",
       "excessive flattery and gifts used to manipulate",
       "affection_inflation",
       "intensity that arrives before knowledge is the signal. the desk dates the escalation instead of judging it",
       "partially detectable: a public trail of gifts, posts and declarations that starts abruptly",
       "theknot",
       aliases=("love bombing", "love bomb", "love bombed", "love-bombing"),
       detectable=True,
       route="record_observation"),
    _t("kittenfishing",
       "small misrepresentations on a dating profile, short of full catfishing",
       "deception",
       "the small lie is usually the one with a public correction available: height, age, job, photo recency",
       "detectable only where the profile is public and the claim is checkable against another source",
       "theknot",
       aliases=("kittenfishing", "kittenfish", "kittenfished"),
       detectable=True),
    _t("yap-trapping",
       "talking only about yourself on a date and never asking about the other person",
       "low_effort",
       "the desk cannot see a conversation. it can note the claim and ask whether they have ever asked a question",
       "caller report only",
       "theknot",
       aliases=("yap-trapping", "yap trapping", "yap-trap")),
    _t("stonewalling",
       "shutting down emotionally or physically during conflict",
       "disengagement",
       "silence during conflict and silence during calm are different findings. ask which one it is",
       "caller report only",
       "theknot",
       aliases=("stonewalling", "stonewall", "stonewalled")),
    _t("enmeshment",
       "a relationship where boundaries between two people have blurred",
       "affection_inflation",
       "the observable version is shared accounts, shared calendars and no separate friends. none of that is a crime",
       "partially detectable through public entanglement, and easy to over-read",
       "theknot",
       aliases=("enmeshment", "enmeshed")),
    _t("roommate syndrome",
       "a relationship that has become platonic in practice",
       "disengagement",
       "describes a cohabiting dynamic, so it is a report about the caller's home, not the other person's feed",
       "caller report only",
       "theknot",
       aliases=("roommate syndrome", "roommate-syndrome")),
    _t("soul tie",
       "a deep emotional or spiritual bond between two people",
       "affection_inflation",
       "a spiritual frame for intensity. the desk does not argue with it and does not score it",
       "caller report only",
       "theknot",
       aliases=("soul tie", "soul ties")),
    _t("twin flame",
       "an intense soul connection, sometimes used to explain an unstable relationship",
       "affection_inflation",
       "often deployed to make volatility feel fated. note the frame, do not adopt it",
       "caller report only",
       "theknot",
       aliases=("twin flame", "twin flames")),
    _t("groundhogging",
       "repeatedly dating the same type of person and expecting a different result",
       "self_deception",
       "the pattern is in the caller's own history, which is the one dataset this desk can actually accumulate",
       "detectable across cases: prior lore on the same seed is exactly this",
       "theknot",
       aliases=("groundhogging", "groundhogged"),
       detectable=True),
    _t("freak matching",
       "looking for a partner who shares your specific obsessions",
       "signalling",
       "a compatibility claim. the desk can check it against public data where both people post about it",
       "partially detectable through shared niche interests in public activity",
       "theknot",
       aliases=("freak matching", "freak match", "freak-matched")),
    _t("micro-mance",
       "small romantic gestures rather than grand ones",
       "signalling",
       "small gestures are still gestures, and the desk counts them like any other effort",
       "caller report only",
       "theknot",
       aliases=("micro-mance", "micro romance", "micromance")),

    # ---- timing and self-focus ---------------------------------------------------------
    _t("cuffing season",
       "the colder months, when people look for a relationship",
       "timing",
       "a start date in november explains a start date in november. it does not explain a february",
       "detectable in aggregate: activity that begins seasonally across many cases",
       "theknot",
       aliases=("cuffing season", "cuffing"),
       detectable=True),
    _t("solo-maxxing",
       "investing in single life on purpose rather than waiting for a partner",
       "self_focus",
       "not a holding pattern. if the caller describes this, the desk should not treat singleness as a deficit",
       "partially detectable: a public feed full of solo travel, hobbies and no partner content",
       "bebs",
       aliases=("solo-maxxing", "solo maxxing", "solo-maxxed")),
    _t("180-dating",
       "deliberately dating against your usual type",
       "self_focus",
       "a stated change of pattern is a claim the desk can later check against the roster of cases",
       "caller report only",
       "bebs",
       aliases=("180-dating", "180 dating", "180-dated")),
    _t("pheromone-maxxing",
       "leaning into in-person chemistry and scent over screen-based matching",
       "self_focus",
       "a preference for the room over the app. it explains why a public trail may be thin and it is not suspicious",
       "not detectable",
       "bebs",
       aliases=("pheromone-maxxing", "pheromone maxxing")),
    _t("shrekked",
       "dating someone you assumed would treat you better, and being treated badly anyway",
       "self_deception",
       "the lesson in the term is the one the desk keeps repeating: attention is not a proxy for character",
       "not detectable",
       "bebs",
       aliases=("shrekked", "shrekking")),
)

BY_TERM = {term.term: term for term in TERMS}


def _alias_index() -> list[tuple[str, Term]]:
    pairs: list[tuple[str, Term]] = []
    for term in TERMS:
        for alias in {term.term, *term.aliases}:
            pairs.append((alias.lower(), term))
    # longest first, so "talking stage" wins over "talking" and "soft launch" over "launch"
    return sorted(pairs, key=lambda pair: -len(pair[0]))


_INDEX = _alias_index()


def lookup(name: str) -> Term | None:
    """one term by name or alias, for tools and tests."""
    key = (name or "").strip().lower()
    return BY_TERM.get(key) or next((term for alias, term in _INDEX if alias == key), None)


def terms_in(text: str) -> list[Term]:
    """every glossary term the caller actually used, in the order they used them.

    longest alias wins and a span is consumed once, so "soft launch" is not also counted as a
    launch, and "talking stage" does not report the word talking.
    """
    if not text:
        return []
    remaining = text.lower()
    hits: list[tuple[int, Term]] = []
    for alias, term in _INDEX:
        # inflections are part of the vocabulary: "soft launched", "benched", "orbiting".
        # the stem carries the meaning, so match the stem plus one common suffix rather than
        # enumerating every form a caller might use.
        pattern = (r"(?<![a-z0-9])" + re.escape(alias) + r"(?:s|es|ed|d|ing|in)?(?![a-z0-9])")
        for match in re.finditer(pattern, remaining):
            hits.append((match.start(), term))
        remaining = re.sub(pattern, lambda m: "\0" * len(m.group(0)), remaining)
    ordered: list[Term] = []
    seen: set[str] = set()
    for _, term in sorted(hits, key=lambda hit: hit[0]):
        if term.term not in seen:
            seen.add(term.term)
            ordered.append(term)
    return ordered


def read_for(text: str) -> list[dict]:
    """what the desk should notice about the caller's vocabulary, ready to inject as grounding."""
    return [
        {
            "term": term.term,
            "pattern": term.pattern,
            "pattern_means": PATTERNS[term.pattern],
            "read": term.read,
            "signal": term.signal,
            "detectable": term.detectable,
            "route": term.route,
            "source": SOURCES[term.source],
        }
        for term in terms_in(text)
    ]


def patterns_in(text: str) -> list[str]:
    """the distinct patterns present, deduplicated, in order of first appearance."""
    out: list[str] = []
    for term in terms_in(text):
        if term.pattern not in out:
            out.append(term.pattern)
    return out


def to_markdown() -> str:
    """render research/GLOSSARY.md from the table, so the doc cannot drift from the data."""
    lines = [
        "# glossary — the vocabulary the desk has to read",
        "",
        "rendered from `desk/glossary.py` by `python3 -m desk.glossary`. edit the table, not this file.",
        "",
        "every term carries a source url, because the same rule applies to a word as to a signal: no",
        "claim without one. `detectable` marks the terms whose trace can appear in public data; the rest",
        "exist only in what the caller reports, and the desk says which is which.",
        "",
        f"{len(TERMS)} terms across {len(PATTERNS)} patterns.",
        "",
        "## patterns",
        "",
        "| pattern | what it means | terms |",
        "|---|---|---|",
    ]
    for name, meaning in PATTERNS.items():
        members = [term.term for term in TERMS if term.pattern == name]
        lines.append(f"| `{name}` | {meaning} | {', '.join(members)} |")

    lines += ["", "## terms", "",
              "| term | pattern | what it means | what the desk does with it | in public data | source |",
              "|---|---|---|---|---|---|"]
    for term in TERMS:
        signal = term.signal if term.detectable else f"{term.signal} (caller report only)"
        lines.append(
            f"| **{term.term}** | `{term.pattern}` | {term.meaning} | {term.read} | {signal} | [{term.source}]({SOURCES[term.source]}) |"
        )

    lines += [
        "",
        "## the two anchors",
        "",
        "- **merriam-webster** defines a situationship as a loosely defined sexual or romantic relationship",
        "  where the partners are unclear about commitment and future expectations. the dictionary entry is",
        "  the floor, not the ceiling: the desk works from the definition, not from the vibe.",
        "- **yougov (1,110 us adults)** found 39% of adults and 50% of 18-to-34s have been in one, with 55%",
        "  starting in person, 17% via social media (29% among 18-to-34s) and 7% via dating apps. that is the",
        "  base rate, and it is why the desk refuses to treat ambiguity as unusual.",
        "",
        "## what this glossary is not",
        "",
        "it is not a personality test, and no term here raises a score. the patterns name structures, not",
        "people. a caller who says \"situationship\" has told you the structure is undefined; they have not",
        "told you anyone is lying, and the desk will not pretend otherwise.",
        "",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    import pathlib

    target = pathlib.Path(__file__).resolve().parent.parent / "research" / "GLOSSARY.md"
    target.write_text(to_markdown())
    print(f"wrote {target} ({len(TERMS)} terms)")
