"""
Contract tests for provenance — what counts as evidence.

The loop, named by an outside review on 2026-09-07: Nova generates a
conclusion, stores it as knowledge, retrieves it later as context, and uses
it to justify the next conclusion. Weak inference becomes self-reinforcing,
because the system treats its own prior output as evidence.

Measured on the live graph on 2026-09-09, which is why this is a module and
not a note: of 847 nodes, 15 came from Chazel — and all 233 `weaver` nodes
turned out to be re-imports of content already stored under `autonomous`,
because the goal loop writes each synthesis to ~/cathedral/knowledge/*.md
and the Weaver reads that directory back in under a source name that looks
like an external ingest. The graph was not merely full of Nova's own output;
it held a second copy of it, wearing a label that made it look corroborated.
"""
import sys
from pathlib import Path

import pytest

REPO_ROOT   = Path(__file__).resolve().parent.parent
MODULES_DIR = REPO_ROOT / "Cathedral" / "nova" / "modules"
if str(MODULES_DIR) not in sys.path:
    sys.path.insert(0, str(MODULES_DIR))

import provenance as pv


class TestClassification:

    @pytest.mark.parametrize("source,cls", [
        ("chazel",          pv.OBSERVER),
        ("chazel_taught",   pv.OBSERVER),
        ("chazel_answered", pv.OBSERVER),
        ("herbal_corpus",   pv.EXTERNAL),
        ("web_search",      pv.EXTERNAL),
        ("feed:browse.py",  pv.EXTERNAL),
        ("file_read",       pv.MEASURED),
        ("self_read",       pv.MEASURED),
        ("code_library",    pv.MEASURED),
        ("autonomous",      pv.GENERATED),
        ("neuronode",       pv.GENERATED),
        ("reflect",         pv.GENERATED),
        ("eyemoeba",        pv.DERIVED),
        ("council",         pv.DERIVED),
    ])
    def test_every_live_source_classifies(self, source, cls):
        """These are the source strings actually in the database, not invented
        ones — the mapping is worthless if it does not cover what exists."""
        assert pv.classify(source) == cls

    def test_weaver_is_generated_not_external(self):
        """The finding this module was built on.

        The Weaver reads ~/cathedral/knowledge/*.md, which the goal loop
        writes with Nova's own research. Classifying it as an external corpus
        would let her own output validate her own output by taking a trip
        through the filesystem.
        """
        assert pv.classify("weaver") == pv.GENERATED
        assert not pv.can_validate("weaver")

    def test_reflect_is_generated(self):
        """`reflect` researches a question by recalling past conversations.
        Its evidence is Nova's own earlier words — the contamination loop
        with no external step in it at all."""
        assert pv.classify("reflect") == pv.GENERATED

    def test_an_unknown_source_is_generated_not_trusted(self):
        """A writer that does not declare itself gets the weakest treatment.
        The opposite default would let anything launder itself into authority
        by picking a name nobody had mapped — which is how `weaver` got its
        standing in the first place."""
        assert pv.classify("some_new_importer") == pv.GENERATED
        assert pv.classify("") == pv.GENERATED
        assert pv.classify(None) == pv.GENERATED

    def test_classification_is_case_insensitive(self):
        assert pv.classify("Chazel") == pv.OBSERVER
        assert pv.classify("  WEB_SEARCH ") == pv.EXTERNAL


class TestTheRule:
    """Self-generated material may not validate self-generated material."""

    def test_generated_cannot_validate_generated(self):
        ok, why = pv.check_validation("autonomous", "reflect")
        assert not ok
        assert "self-generated material may not validate" in why

    def test_a_synthesis_cannot_validate_its_own_kind(self):
        # Seven answers are seven claims; a synthesis over them is an eighth.
        ok, why = pv.check_validation("autonomous", "eyemoeba")
        assert not ok and "derived" in why

    def test_the_weaver_round_trip_is_refused(self):
        """The specific laundering path: research → .md file → back into the
        graph as `weaver`. If that could validate, the loop would close."""
        ok, _ = pv.check_validation("autonomous", "weaver")
        assert not ok

    @pytest.mark.parametrize("evidence", ["chazel", "web_search", "self_read"])
    def test_observer_external_and_measured_may_validate(self, evidence):
        ok, why = pv.check_validation("autonomous", evidence)
        assert ok and evidence in why

    def test_the_refusal_says_why(self):
        """Stored and read back — a refusal that does not explain itself is
        indistinguishable from a validation nobody attempted."""
        _, why = pv.check_validation("autonomous", "autonomous")
        assert "autonomous" in why and len(why) > 40


class TestConfidence:

    def test_ceilings_are_ordered_by_grounding(self):
        assert (pv.CEILING[pv.OBSERVER] > pv.CEILING[pv.EXTERNAL]
                > pv.CEILING[pv.MEASURED] > pv.CEILING[pv.DERIVED]
                > pv.CEILING[pv.GENERATED])

    def test_every_class_has_a_ceiling(self):
        for cls in pv.CLASSES:
            assert cls in pv.CEILING

    def test_validation_raises_a_generated_claim_but_not_to_authority(self):
        before = pv.confidence_for("autonomous")
        after  = pv.confidence_for("autonomous", validated=True)
        assert after > before
        assert after < pv.CEILING[pv.OBSERVER], (
            "checking a generated claim against a document makes it "
            "well-supported, not authoritative"
        )

    def test_a_synthesis_is_never_stronger_than_its_weakest_input(self):
        assert pv.derived_confidence(["chazel", "autonomous"]) <= pv.CEILING[pv.GENERATED]
        assert pv.derived_confidence(["chazel", "chazel"]) <= pv.CEILING[pv.GENERATED]

    def test_a_synthesis_over_nothing_is_not_free_confidence(self):
        assert pv.derived_confidence([]) == pv.CEILING[pv.GENERATED]


class TestStanding:
    """The phrase that reaches the prompt."""

    def test_generated_material_says_it_is_unverified(self):
        s = pv.standing(0.3, False, pv.GENERATED)
        assert "unverified" in s and "your own" in s

    def test_a_derived_claim_is_named_as_synthesis(self):
        assert "synthesis" in pv.standing(0.3, False, pv.DERIVED)

    def test_chazel_is_named(self):
        assert "Chazel" in pv.standing(1.0, False, pv.OBSERVER)

    def test_validated_wins_over_class(self):
        assert pv.standing(0.9, True, pv.GENERATED) == "verified"

    def test_standing_is_words_not_a_number(self):
        """A 3B model can act on 'your own earlier output, unverified' and
        will ignore 'confidence: 0.30'."""
        for cls in pv.CLASSES:
            s = pv.standing(0.5, False, cls)
            assert s and not any(ch.isdigit() for ch in s)


class TestSchemaSpec:

    def test_the_columns_are_declared_once_for_both_stores(self):
        names = [c[0] for c in pv.COLUMNS]
        assert names == ["provenance", "confidence", "validated", "validation_method"]

    def test_no_column_carries_a_default(self):
        """Existing rows must land as NULL — that is the marker saying 'this
        predates provenance and still needs classifying'. A DEFAULT would
        declare all of history GENERATED and make the backfill unverifiable."""
        for col in pv.COLUMNS:
            assert len(col) == 2, "a default would silently classify history"

    def test_the_migration_is_idempotent(self):
        assert pv.alter_statements("t", []) != []
        assert pv.alter_statements("t", [c[0] for c in pv.COLUMNS]) == []

    def test_it_only_adds_what_is_missing(self):
        stmts = pv.alter_statements("t", ["provenance", "confidence"])
        assert len(stmts) == 2
        assert all("validat" in s for s in stmts)
