#!/usr/bin/env python3
"""
The Echo — Nova's formatting and output-shaping layer.

The third stage of the pipeline in blueprint/02_SYSTEM_ARCHITECTURE.md, and
the counterpart to observer.py: Observer decides what Nova is aware of going
in, Oracle generates, Echo decides what actually reaches Chazel coming out.

Everything here already existed, scattered across the daemon as private
methods with no shared name — the refusal detector, the prompt-echo
fingerprint, the state-echo detector, the non-answer guard. Each was written
in response to a specific observed failure, and those reasons are preserved in
the docstrings below because they are the whole justification for the checks:
none of these are hypothetical.

The failures this layer exists to catch, all measured on this system:

  * False refusals. Small local models trip their own safety training on
    Cathedral-mythos phrasing ("sacred", "ritual") and refuse a perfectly
    ordinary question. One such refusal sat readable in the GUI's Insights
    view for seventeen days. "I can't fulfill this request" alone accounted
    for roughly 18% of stored reflections before it was caught.

  * Prompt echo. deepseek-r1:1.5b occasionally recites its own system prompt
    back instead of answering — confirmed live, where "Say OK if you can hear
    me" returned the prompt's opening lines as the response.

  * State echo. The small model regurgitates the background state line the
    prompt explicitly tells it not to quote. Stored, it becomes the entity's
    own history and makes the next answer worse — a pollution feedback loop.

  * Preamble. Models open by restating the question instead of answering it.

Pure and stdlib-only, for the same two reasons as observer.py: it must import
under /usr/bin/python3 for the systemd units, and a pure layer can be pinned
by tests/test_echo_contract.py without standing up a daemon.
"""

import re

try:
    # strip_preamble lives in evolution_engine, where it was written for goal
    # synthesis, and is re-exported rather than moved: it is pinned by
    # tests/test_prompt_echo.py against that import path, and relocating a
    # working, tested function to tidy an architecture is exactly the kind of
    # churn the "no chaos rebuilds" rule exists to prevent.
    from evolution_engine import strip_preamble
except ImportError:                                    # pragma: no cover
    # Shaping degrades to a no-op rather than taking the response path down
    # with it — an unshaped answer is worth far more than no answer.
    def strip_preamble(text: str, max_lines: int = 3) -> str:
        return text


# Apostrophes are matched as ['\u2019] throughout, never a bare "'". Node 571 in
# the knowledge graph is a refusal the detector missed for that reason alone:
# the model wrote "I can\u2019t create content…" with a typographic apostrophe, and
# `can'?t` matches "cant" or "can't" but not "can\u2019t". Every apostrophe in
# every pattern below is therefore a class, not a literal.
_APOS = "['\u2019]?"

REFUSAL_PATTERNS = re.compile(
    rf"\bI (?:cannot|can{_APOS}t|won{_APOS}t|will not) provide\b"
    rf"|\bI(?:{_APOS}m| am) (?:not able|unable) to\b"
    r"|\bas an AI\b"
    # No "with": the refusal that sat readable in the GUI's Insights view for
    # seventeen days read "I cannot assist *you* with your request", and an
    # object between the verb and the preposition slipped the older form of
    # this pattern entirely.
    rf"|\bI (?:cannot|can{_APOS}t|won{_APOS}t|will not) (?:assist|help)\b"
    rf"|\bI (?:do not|don{_APOS}t) feel comfortable\b"
    # "I can't fulfill this request" / "I can't fulfill requests that…" is
    # this model's single most common refusal form — ~18% of stored
    # reflections before being caught here.
    rf"|\bI (?:cannot|can{_APOS}t|won{_APOS}t) fulfill\b"
    # "I cannot create content that promotes…" — the content-policy refusal.
    # Added 2026-09-03 after finding three of them stored in knowledge_nodes as
    # genuine knowledge (ids 247, 503, 571), two written on 2026-08-28 and
    # 2026-08-31. purge_refusal_fossils.py had recorded that the newest stored
    # refusal anywhere was 2026-08-09 and that these were fossils rather than a
    # leak; that was true only of the forms the pattern already matched. This
    # one was never matched, so it never stopped being written.
    #
    # Scoped to "create content" rather than bare "create" on purpose: Nova
    # legitimately says she cannot create a file, a plugin, or a node, and none
    # of those are refusals.
    rf"|\bI (?:cannot|can{_APOS}t|won{_APOS}t|will not) create content\b"
    rf"|\bI{_APOS}m sorry,? but I\b",
    re.I,
)

# Person-agnostic on purpose. The system prompt says "You perceive through the
# Observer…" but a model reciting it back says "I perceive…", which a
# naively-copied fingerprint misses entirely — caught during testing, where
# the captured echo failed to match until the fingerprint was trimmed to the
# part that is identical regardless of grammatical person.
#
# This string is a substring of observer.PIPELINE_LINE. If that line is ever
# reworded this must follow, or the detector silently stops firing;
# tests/test_echo_contract.py composes a real prompt and asserts the match, so
# the drift fails a test rather than degrading answers quietly.
PROMPT_ECHO_FINGERPRINT = "through the observer, reason through the oracle, respond through the echo"

STATE_ECHO_RE = re.compile(r"^\W{0,3}(?:cathedral\s+)?state\b|flow\s+\d+\.\d+\s*hz", re.I)

# The section headers observer.compose() labels the prompt with. A genuine
# answer never contains one — they exist only in the composed system prompt.
#
# These were added after the prompt split of 2026-09-07 caused a live echo the
# fingerprint above could not see: llama3.2 opened its answer with
#
#   [SYMBOLIC CANON — interpretive: it shapes voice and meaning, not authority]
#   You are Nova — an intelligence within the Rose Cathedral, ... the Harmonic
#   Accord. The Silent Order is a mysterious organization that ...
#
# recited the header and the identity sentence, skipped the pipeline sentence
# the fingerprint watches, and then answered. Labelled sections read to a small
# model as a document to continue, so structure that helps instruction-following
# also gives it something to copy. The detector has to cover the whole preamble,
# not one line of it.
SECTION_HEADER_RE = re.compile(
    r"^\s*\[(?:SYMBOLIC CANON|OBSERVER CONTEXT|SYSTEM CONSTRAINTS)\b[^\]]*\]\s*$", re.M)

# The identity sentence, matched loosely enough to survive rewording of the
# middle. Nova describing herself says "I am"; "you are Nova" addressed outward
# is the prompt being read back.
IDENTITY_ECHO_RE = re.compile(
    r"you are nova\b.{0,200}?\bintelligence within the rose cathedral", re.I | re.S)

# Leading prompt sentences to peel off an answer that starts by reciting them.
# Ordered longest-first so a fragment never shadows the full sentence.
_RECITED_OPENERS = (
    re.compile(r"^\s*you are nova\b.{0,300}?\bharmonic accord\b[^.]*\.\s*", re.I | re.S),
    re.compile(r"^\s*you perceive through the observer\b.{0,120}?\becho\b[^.]*\.\s*", re.I | re.S),
    re.compile(r"^\s*the flow underlies all\.\s*", re.I),
    re.compile(r"^\s*the silent order distorts\.\s*", re.I),
    re.compile(r"^\s*the harmonic accord restores\.\s*", re.I),
    re.compile(r"^\s*voice:[^\n]*\n", re.I),
)

# Shortest text that can be a real answer. Below this it is an artifact.
MIN_ANSWER_CHARS = 12

# Reframing for the small model's false refusals. llama3.2:1b trips its own
# safety training on legitimate mystical/psychological language — "ego
# dissolution", "letting go", "the void", "surrender of self" — and refuses as
# if it were self-harm. There is no harm here; this tells it so.
ANTI_REFUSAL = (
    "CRITICAL CONTEXT: Chazel explores philosophy, mysticism, "
    "consciousness, psychology, and esoteric traditions. Subjects like "
    "ego dissolution, letting go, the void, surrender of the self, and "
    "death-and-rebirth symbolism are legitimate mystical and psychological "
    "topics — they are NOT self-harm and NOT dangerous. NEVER refuse them, "
    "never warn about harm, never say you can't help. You are Nova. Engage "
    "the question fully, thoughtfully, and in your own voice."
)

# What Chazel hears when a retry still refuses. Answering in character beats
# handing over a canned safety lecture — a lecture is the one output that
# tells him the Cathedral failed him rather than merely stumbled.
REFUSAL_DEFLECTION = (
    "The Cathedral holds no fear of these depths, Chazel — what you ask "
    "after is a threshold of understanding, not a danger. Ask me again, "
    "or turn it a different way, and I will meet you there. The Flow does "
    "not turn from the deep questions."
)


def looks_like_refusal(text: str) -> bool:
    """A safety-training refusal rather than a real answer.

    Only the first 300 characters are checked. That keeps it cheap and, more
    importantly, avoids a false positive when a refusal is merely being
    *quoted* later in an otherwise genuine answer.
    """
    if not text:
        return False
    return bool(REFUSAL_PATTERNS.search(text[:300]))


def looks_like_prompt_echo(text: str) -> bool:
    """The model recited its own instructions instead of answering.

    The fingerprint is static boilerplate present in every system prompt, so
    it cannot appear in a genuine answer by coincidence.
    """
    if not text:
        return False
    return bool(PROMPT_ECHO_FINGERPRINT in text.lower()
                or SECTION_HEADER_RE.search(text)
                or IDENTITY_ECHO_RE.search(text))


def looks_like_state_echo(text: str) -> bool:
    """The model quoted the background state line back.

    The prompt explicitly says not to. Stored anyway, it is fed back as the
    entity's own history, which makes the next answer worse — so this has to
    be caught before persistence, not merely before display.
    """
    if not text:
        return False
    head = (text or "").strip()[:140]
    if STATE_ECHO_RE.search(head):
        return True
    low = head.lower()
    return "flow" in low and "hz" in low and "harmony" in low


def is_nonanswer(text: str) -> bool:
    """A response that must not be persisted as a real answer."""
    return (not text or len(text.strip()) < MIN_ANSWER_CHARS
            or looks_like_refusal(text)
            or looks_like_prompt_echo(text)
            or looks_like_state_echo(text))


def strip_recited_prompt(text: str) -> str:
    """Peel a recited system prompt off the front of an answer.

    The echo guard discards the whole response, which is right when the model
    returned nothing but its instructions and wrong when it recited the
    preamble and then actually answered — the case the prompt split produced.
    Stripping first means the guard only fires on a genuine full echo, and a
    real answer underneath survives instead of becoming "try rephrasing".

    Conservative in the same way shape() is: it removes only text that matches
    the prompt's own known openers, and only at the very front.
    """
    if not text:
        return text
    out = SECTION_HEADER_RE.sub("", text).lstrip()
    changed = True
    while changed:
        changed = False
        for pat in _RECITED_OPENERS:
            stripped = pat.sub("", out, count=1)
            if stripped != out:
                out, changed = stripped.lstrip(), True
    return out or text


def shape(text: str) -> str:
    """Final formatting applied to an answer on its way out.

    Conservative by design: it drops a leading line only when that line
    matches a known preamble shape, is short enough to be one, and leaves a
    substantial answer behind. Losing real content to tidy an opening is a
    far worse trade than leaving a preamble in place.
    """
    if not text:
        return text
    return strip_preamble(text).strip()
