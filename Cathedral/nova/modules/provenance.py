#!/usr/bin/env python3
"""
Where a claim came from, and what it is therefore allowed to support.

The loop this closes, named by an outside review on 2026-09-07: Nova
generates a conclusion, stores it as knowledge, later retrieves it as
context, and uses it to justify another self-modification. Weak inference
becomes self-reinforcing, because the system treats its own prior output as
evidence. Nothing in the schema could tell the difference — `knowledge_nodes`
and `knowledge_base` both had a `source` column and nothing else: no
confidence, no validation, and no rule that self-generated material may not
validate more self-generated material.

**Measured on the live graph, 2026-09-09** — this is not hypothetical, and
it turned out to have a laundering step nobody had noticed:

    autonomous   430    Nova's own research synthesis
    weaver       233    ← all 233 are re-imports of those same syntheses
    neuronode     70    a 4.8M-parameter model continuing her own prompts
    eyemoeba      56    synthesis over the nodes above
    herbal_corpus 43    genuinely external
    chazel        15    the Observer

The goal loop writes each research synthesis three times: to `knowledge_base`,
to `~/cathedral/knowledge/<domain>.md`, and to `knowledge_nodes` as
`autonomous`. The Weaver then reads that directory back in as `weaver` — a
source name that reads like an external ingest. Checked row by row: **233 of
233 weaver nodes contain content already stored under `autonomous`.** So the
graph did not merely contain Nova's own output; it contained a second copy
of it wearing a label that made it look corroborated.

Five classes, ordered by what they are grounded in:

  OBSERVER   Chazel said it. The only human authority in the system.
  EXTERNAL   came from outside — a corpus, a fetched page, an import.
  MEASURED   grounded in an artifact on this machine that can be re-checked:
             a source file, a log, a database row. The prose is still
             model-written; what makes it measured is that the thing it
             describes is still there to check it against.
  GENERATED  model output grounded in nothing re-checkable. `reflect`, which
             researches by recalling past conversations, is the purest case:
             its evidence is Nova's own earlier words.
  DERIVED    synthesis over other stored claims. Never stronger than the
             weakest thing it was built from.

**The rule.** Only OBSERVER, EXTERNAL and MEASURED may validate anything.
Generated material cannot validate generated material — that is the loop,
stated as a predicate — and a synthesis cannot validate its own inputs.

Unknown sources classify as GENERATED, deliberately. A new writer that
forgets to declare itself gets the weakest treatment rather than the
strongest; the opposite default would let anything launder itself into
authority by using an unrecognised name, which is exactly what `weaver`
did by accident.

Pure and stdlib-only. No I/O, no db handle, no daemon state — the callers
own the storage, this owns the judgment.

**Inside the trust boundary** (`_SELF_EDIT_PROTECTED`): a system that can
edit its own definition of what counts as evidence has no definition of
evidence.
"""

# ── the classes ─────────────────────────────────────────────────────────────
OBSERVER  = "observer"
EXTERNAL  = "external"
MEASURED  = "measured"
GENERATED = "generated"
DERIVED   = "derived"

CLASSES = (OBSERVER, EXTERNAL, MEASURED, GENERATED, DERIVED)

# What may support a claim. The whole point of the module is this set.
VALIDATING = frozenset({OBSERVER, EXTERNAL, MEASURED})

# What a claim of each class may be trusted to, absent validation. These are
# ceilings, not scores: nothing here measures whether a particular claim is
# true, only how much weight its origin can bear.
CEILING = {
    OBSERVER:  1.00,
    EXTERNAL:  0.80,
    MEASURED:  0.70,
    DERIVED:   0.40,
    GENERATED: 0.30,
}

# What validation by a qualifying source raises a claim to. Not 1.0: someone
# checking a generated claim against a real document makes it well-supported,
# not authoritative.
VALIDATED_CONFIDENCE = 0.90

# ── the source vocabularies, as they actually exist in the live database ────
# Two stores with two vocabularies. knowledge_nodes names its writer;
# knowledge_base names the *method* that produced the row, which is more
# useful — the method is what says whether anything grounded it.
SOURCE_CLASS = {
    # knowledge_nodes — the graph
    "chazel":         OBSERVER,
    "herbal_corpus":  EXTERNAL,
    "autonomous":     GENERATED,
    "neuronode":      GENERATED,   # a 4.8M char-level model continuing her own text
    "eyemoeba":       DERIVED,     # cross-domain motifs over the nodes above
    "dream":          GENERATED,
    "insight":        DERIVED,
    "council":        DERIVED,     # a synthesis is an 8th claim, not agreement
    # `weaver` is GENERATED, not EXTERNAL, and the distinction is the entire
    # finding above: it reads ~/cathedral/knowledge/*.md, and that directory
    # is written by the goal loop with Nova's own research. All 233 rows
    # checked. If genuinely external documents are ever dropped there, they
    # need their own source — re-import must not be able to promote a claim.
    "weaver":         GENERATED,
    # A document a person put in the knowledge directory rather than the
    # research loop appending it — detected structurally, by the absence of
    # the "## <iso timestamp>" heading append_knowledge always writes.
    # EXTERNAL, not OBSERVER: someone placing a downloaded article there is
    # still someone placing a file, and the honest claim is only that this
    # entered from outside Nova. A document that is actually the Observer's
    # says so in its frontmatter (`source: chazel`) and is stored as such.
    "hand_placed":    EXTERNAL,

    # knowledge_base — the sidecar the Observer's prompt reads as "Learned:"
    "chazel_taught":  OBSERVER,
    "chazel_answered": OBSERVER,
    "web_search":     EXTERNAL,
    "file_read":      MEASURED,
    "self_read":      MEASURED,
    "code_library":   MEASURED,
    "code_study":     MEASURED,
    # `reflect` researches a question by recalling past conversations. Its
    # evidence is Nova's own earlier output; it is the contamination loop
    # with no external step at all.
    "reflect":        GENERATED,
}

# Sources are also written as prefixes — the feed importer emits
# "feed:browse.py", "feed:mythos_index.json". Longest prefix wins.
PREFIX_CLASS = {
    "feed:":   EXTERNAL,
    "chazel":  OBSERVER,
    "gemini:": EXTERNAL,
    "claude:": EXTERNAL,
    "gpt:":    EXTERNAL,
}


# ── who wrote it, for the rose window ───────────────────────────────────────
# Provenance classes answer "may this validate a claim?". The window answers
# a plainer question: whose words are these? Four buckets, named the way a
# person scanning the glass would group the writers that actually exist.
#
#   owner  Chazel's own notes, and the imports he brought in (a corpus, a
#          feed file, a page, another model's transcript).
#   nova   Her research and the syntheses made from it, including the Weaver
#          re-import of that same research.
#   dream  Neuronode and the dream loop — her own text continued, not researched.
#   other  Measured artifacts, unnamed writers, anything the lists don't know.
BUCKET_OWNER = "owner"
BUCKET_NOVA  = "nova"
BUCKET_DREAM = "dream"
BUCKET_OTHER = "other"

BUCKETS = (BUCKET_OWNER, BUCKET_NOVA, BUCKET_DREAM, BUCKET_OTHER)

BUCKET_LABEL = {
    BUCKET_OWNER: "Your notes & imports",
    BUCKET_NOVA:  "Nova's research",
    BUCKET_DREAM: "Dreams & neuronode",
    BUCKET_OTHER: "Other",
}

SOURCE_BUCKET = {
    "chazel":          BUCKET_OWNER,
    "chazel_taught":   BUCKET_OWNER,
    "chazel_answered": BUCKET_OWNER,
    "herbal_corpus":   BUCKET_OWNER,
    "hand_placed":     BUCKET_OWNER,
    "web_search":      BUCKET_OWNER,
    "autonomous":      BUCKET_NOVA,
    "weaver":          BUCKET_NOVA,
    "reflect":         BUCKET_NOVA,
    "eyemoeba":        BUCKET_NOVA,
    "insight":         BUCKET_NOVA,
    "council":         BUCKET_NOVA,
    "code_study":      BUCKET_NOVA,
    "nova":            BUCKET_NOVA,
    "neuronode":       BUCKET_DREAM,
    "dream":           BUCKET_DREAM,
}

# Longest prefix wins, same rule as provenance. "chazel" is listed so a
# source like "chazel:notebook" still lands with him; the exact names above
# are checked first, so "chazel_taught" does not depend on this prefix.
PREFIX_BUCKET = {
    "feed:":      BUCKET_OWNER,
    "chazel":     BUCKET_OWNER,
    "gemini:":    BUCKET_OWNER,
    "claude:":    BUCKET_OWNER,
    "gpt:":       BUCKET_OWNER,
    "neuronode":  BUCKET_DREAM,
    "dream":      BUCKET_DREAM,
}


def source_bucket(source: str) -> str:
    """Which rose-window bucket a knowledge source belongs in.

    Unknown sources are `other`, not `nova`. A writer that has not declared
    itself should not be painted as her research, and should not be painted
    as the Observer's either.
    """
    s = (source or "").strip().lower()
    if s in SOURCE_BUCKET:
        return SOURCE_BUCKET[s]
    for prefix in sorted(PREFIX_BUCKET, key=len, reverse=True):
        if s.startswith(prefix):
            return PREFIX_BUCKET[prefix]
    return BUCKET_OTHER


def classify(source: str) -> str:
    """The provenance class of a source string.

    Unknown sources are GENERATED. A writer that does not declare itself
    should get the weakest treatment available, not the strongest — the
    alternative lets anything launder itself into authority by picking an
    unrecognised name.
    """
    s = (source or "").strip().lower()
    if s in SOURCE_CLASS:
        return SOURCE_CLASS[s]
    for prefix in sorted(PREFIX_CLASS, key=len, reverse=True):
        if s.startswith(prefix):
            return PREFIX_CLASS[prefix]
    return GENERATED


def is_self_generated(source_or_class: str) -> bool:
    """True when this is Nova talking to herself, under either spelling."""
    cls = source_or_class if source_or_class in CLASSES else classify(source_or_class)
    return cls in (GENERATED, DERIVED)


def can_validate(source_or_class: str) -> bool:
    """Whether material from here is allowed to support another claim."""
    cls = source_or_class if source_or_class in CLASSES else classify(source_or_class)
    return cls in VALIDATING


def confidence_for(source_or_class: str, validated: bool = False) -> float:
    """The confidence a claim from this source is stored at."""
    cls = source_or_class if source_or_class in CLASSES else classify(source_or_class)
    if validated and can_validate(cls) is False:
        # A generated claim someone checked against a real document is
        # well-supported. It does not become authoritative by being checked.
        return VALIDATED_CONFIDENCE
    if validated:
        return max(CEILING[cls], VALIDATED_CONFIDENCE)
    return CEILING[cls]


def derived_confidence(parent_sources) -> float:
    """A synthesis is never stronger than the weakest thing it was built on.

    The Council's own framing, from 2026-09-04: seven answers are seven
    claims, and a synthesis over them is an eighth — not their agreement.
    Same arithmetic for Eyemoeba's motifs over the graph.
    """
    parents = list(parent_sources or [])
    if not parents:
        return CEILING[GENERATED]
    return min(CEILING[GENERATED],
               min(confidence_for(p) for p in parents))


def check_validation(claim_source: str, evidence_source: str):
    """May `evidence_source` validate a claim from `claim_source`?

    Returns (ok, reason). The reason is written to be stored and read back —
    a refusal that does not say why is indistinguishable from a validation
    that never got attempted.
    """
    ev = classify(evidence_source)
    cl = classify(claim_source)
    if ev in VALIDATING:
        return True, f"validated by {evidence_source} ({ev})"
    if cl in (GENERATED, DERIVED) and ev in (GENERATED, DERIVED):
        return False, (
            f"refused: {evidence_source} ({ev}) cannot validate "
            f"{claim_source} ({cl}) — self-generated material may not "
            f"validate self-generated material"
        )
    return False, (
        f"refused: {evidence_source} ({ev}) is not a validating source; "
        f"only {', '.join(sorted(VALIDATING))} may validate"
    )


def standing(confidence: float, validated: bool, prov: str) -> str:
    """One short phrase for how much weight a claim carries, for the prompt.

    The retrieval side is where contamination actually bites: a generated
    claim read back as context is indistinguishable from a fact unless the
    context says so. This is what makes it say so, in words a 3B model can
    act on rather than a number it will ignore.
    """
    if validated:
        return "verified"
    if prov == OBSERVER:
        return "from Chazel"
    if prov == EXTERNAL:
        return "from an outside source"
    if prov == MEASURED:
        return "measured on this machine"
    if prov == DERIVED:
        return "your own synthesis, unverified"
    return "your own earlier output, unverified"


# ── identity ────────────────────────────────────────────────────────────────
def fingerprint(text: str) -> str:
    """What makes two pieces of knowledge the same piece of knowledge.

    Lives here rather than in the Weaver because two callers need it and only
    one of them is optional: the Weaver uses it to refuse a re-import, and the
    canon importer uses it to stay re-runnable. Asking "have I already got
    this claim?" is the same question as asking where a claim came from,
    answered from the other side.

    Whitespace-normalised and truncated, because that is exactly how the
    copies differ — the graph stores a synthesis as the model produced it, a
    .md file stores the same string wrapped in a heading with whatever line
    breaks an append left behind. 200 characters was checked against the real
    corpus, not chosen.
    """
    import re as _re
    return _re.sub(r"\s+", " ", text).strip().lower()[:200]


# ── schema ──────────────────────────────────────────────────────────────────
# The columns both knowledge stores carry. Declared here, once, so the two
# schemas cannot drift apart — but applied by each store with its own
# connection, because this module does no I/O.
#
# No DEFAULT on purpose. Existing rows get NULL, which is the marker that
# says "this row predates provenance and still needs backfilling"; a default
# would silently declare every historical row GENERATED and make the backfill
# unverifiable. New rows always stamp explicitly.
COLUMNS = (
    ("provenance",        "TEXT"),
    ("confidence",        "REAL"),
    ("validated",         "INTEGER"),
    ("validation_method", "TEXT"),
)


def alter_statements(table: str, existing_columns) -> list:
    """The ALTER TABLE statements `table` still needs. Pure string building.

    `existing_columns` comes from the caller's PRAGMA table_info, so this
    stays a function of values and the migration stays idempotent: run it on
    every daemon start and it does nothing after the first.
    """
    have = set(existing_columns or ())
    return [f"ALTER TABLE {table} ADD COLUMN {name} {sql_type}"
            for name, sql_type in COLUMNS if name not in have]
