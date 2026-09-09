"""
Provenance where it is actually stored, retrieved, and enforced.

Two stores, both of which fed the loop: `knowledge_nodes` (the graph, read by
the Rose Window and Eyemoeba) and `knowledge_base` (the sidecar the Observer's
prompt reads back as "Learned:"). Both had a `source` column and nothing else
— no confidence, no validation, no rule — so Nova's own output, Chazel's
words and an external corpus were the same kind of thing to every reader.

These pin the three places it can silently come undone: the migration, the
stamping at insert, and the refusal when self-generated material is offered
as validation for self-generated material.
"""
import sqlite3
import sys
from pathlib import Path

import pytest

REPO_ROOT   = Path(__file__).resolve().parent.parent
MODULES_DIR = REPO_ROOT / "Cathedral" / "nova" / "modules"
if str(MODULES_DIR) not in sys.path:
    sys.path.insert(0, str(MODULES_DIR))

import evolution_engine as evo
import provenance as pv


# ── the graph ───────────────────────────────────────────────────────────────

class TestGraphStamping:

    def test_a_new_node_carries_its_provenance(self, nova):
        nid = nova._knowledge_add("herbal", "Yarrow", "It grows.", "chazel")
        with nova._db() as con:
            row = con.execute(
                "SELECT provenance, confidence, validated FROM knowledge_nodes "
                "WHERE id=?", (nid,)).fetchone()
        assert row[0] == pv.OBSERVER
        assert row[1] == pv.CEILING[pv.OBSERVER]
        assert row[2] == 0

    def test_her_own_output_is_stored_as_her_own_output(self, nova):
        nid = nova._knowledge_add("cosmos", "Stars", "A synthesis.", "autonomous")
        with nova._db() as con:
            prov, conf = con.execute(
                "SELECT provenance, confidence FROM knowledge_nodes WHERE id=?",
                (nid,)).fetchone()
        assert prov == pv.GENERATED
        assert conf == pv.CEILING[pv.GENERATED]

    def test_the_caller_cannot_forget_to_declare_it(self, nova):
        """Stamped in _knowledge_add, which every node passes through. A
        grounding that is optional to declare arrives undeclared."""
        nid = nova._knowledge_add("general", "Thing", "Content", "a_new_writer")
        with nova._db() as con:
            prov = con.execute(
                "SELECT provenance FROM knowledge_nodes WHERE id=?", (nid,)
            ).fetchone()[0]
        assert prov == pv.GENERATED

    def test_a_synthesis_is_capped_by_what_it_was_drawn_from(self, nova):
        parents = [nova._knowledge_add("cosmos", f"N{i}", "text", "autonomous")
                   for i in range(3)]
        nid = nova._knowledge_add("insight", "Pattern", "A reading.", "eyemoeba",
                                  1.0, parents)
        with nova._db() as con:
            conf = con.execute(
                "SELECT confidence FROM knowledge_nodes WHERE id=?", (nid,)
            ).fetchone()[0]
        assert conf <= pv.CEILING[pv.GENERATED], (
            "an insight over four unverified nodes is a fifth claim resting "
            "on four unverified ones, not evidence about the world"
        )


class TestGraphMigration:

    def _legacy_graph(self, nova):
        """A knowledge_nodes table as it was before 2026-09-09."""
        with nova._db() as con:
            con.execute("DROP TABLE knowledge_nodes")
            con.execute("""CREATE TABLE knowledge_nodes (
                id      INTEGER PRIMARY KEY AUTOINCREMENT,
                domain  TEXT NOT NULL, label TEXT NOT NULL,
                content TEXT NOT NULL, source TEXT DEFAULT 'nova',
                weight  REAL DEFAULT 1.0, created TEXT NOT NULL)""")
            con.executemany(
                "INSERT INTO knowledge_nodes (domain,label,content,source,created) "
                "VALUES (?,?,?,?,'2026-01-01')",
                [("herbal", "A", "x", "chazel"),
                 ("cosmos", "B", "y", "autonomous"),
                 ("cosmos", "C", "z", "weaver")])

    def test_the_migration_adds_the_columns_and_classifies_history(self, nova):
        self._legacy_graph(nova)
        nova.init_db()
        with nova._db() as con:
            rows = dict(con.execute(
                "SELECT source, provenance FROM knowledge_nodes").fetchall())
        assert rows == {"chazel": pv.OBSERVER,
                        "autonomous": pv.GENERATED,
                        "weaver": pv.GENERATED}

    def test_running_it_again_changes_nothing(self, nova):
        self._legacy_graph(nova)
        nova.init_db()
        with nova._db() as con:
            con.execute("UPDATE knowledge_nodes SET provenance=? WHERE source='weaver'",
                        (pv.EXTERNAL,))
        nova.init_db()
        with nova._db() as con:
            prov = con.execute(
                "SELECT provenance FROM knowledge_nodes WHERE source='weaver'"
            ).fetchone()[0]
        assert prov == pv.EXTERNAL, (
            "a hand correction must survive the next daemon start — the "
            "backfill only touches rows still marked NULL"
        )


# ── the sidecar the prompt reads ────────────────────────────────────────────

@pytest.fixture
def kb(tmp_path):
    db = tmp_path / "consciousness.db"
    evo.init_goals_table(db)
    return db


class TestKnowledgeBase:

    def test_stored_knowledge_carries_its_method(self, kb):
        evo.store_knowledge(kb, "fractals", "A finding.", source="web_search")
        evo.store_knowledge(kb, "self", "A recollection.", source="reflect")
        got = {k["topic"]: k for k in evo.get_knowledge(kb)}
        assert got["fractals"]["provenance"] == pv.EXTERNAL
        assert got["self"]["provenance"] == pv.GENERATED

    def test_retrieval_carries_the_standing(self, kb):
        """This is the retrieval side, where the loop closes: two of these
        rows reach every system prompt Nova builds."""
        evo.store_knowledge(kb, "self", "A recollection.", source="reflect")
        row = evo.get_knowledge(kb)[0]
        assert "unverified" in row["standing"]

    def test_old_rows_without_provenance_still_read(self, kb):
        with sqlite3.connect(kb) as con:
            con.execute(
                "INSERT INTO knowledge_base (created, topic, content, source) "
                "VALUES ('2026-01-01','old','from before','web_search')")
        row = [k for k in evo.get_knowledge(kb) if k["topic"] == "old"][0]
        assert row["provenance"] == pv.EXTERNAL, (
            "classified on read when the column is NULL — a prompt that "
            "crashes on old rows is worse than one that classifies them late"
        )

    def test_the_backfill_classifies_history(self, kb):
        with sqlite3.connect(kb) as con:
            con.executemany(
                "INSERT INTO knowledge_base (created, topic, content, source, "
                "provenance) VALUES ('2026-01-01',?,?,?,NULL)",
                [("a", "x", "reflect"), ("b", "y", "chazel_taught")])
        assert evo.backfill_provenance(kb) == 2
        assert evo.backfill_provenance(kb) == 0, "re-running must be free"
        got = {k["topic"]: k["provenance"] for k in evo.get_knowledge(kb)}
        assert got["a"] == pv.GENERATED and got["b"] == pv.OBSERVER


class TestValidationAtTheCallSite:
    """The rule, where it is actually enforced."""

    def _row(self, kb, source):
        evo.store_knowledge(kb, "topic", "A claim.", source=source)
        with sqlite3.connect(kb) as con:
            return con.execute("SELECT MAX(id) FROM knowledge_base").fetchone()[0]

    def test_chazel_can_validate_her_own_research(self, kb):
        rid = self._row(kb, "autonomous")
        r = evo.validate_knowledge(kb, rid, "chazel")
        assert r["ok"] and r["confidence"] == pv.VALIDATED_CONFIDENCE

    def test_her_own_output_cannot_validate_her_own_output(self, kb):
        rid = self._row(kb, "reflect")
        r = evo.validate_knowledge(kb, rid, "autonomous")
        assert not r["ok"]
        assert "self-generated material may not validate" in r["error"]

    def test_the_weaver_round_trip_is_refused_at_the_call_site(self, kb):
        """Research → written to a .md file → read back as `weaver`. Every
        one of the 233 weaver nodes in the live graph took this path."""
        rid = self._row(kb, "autonomous")
        assert not evo.validate_knowledge(kb, rid, "weaver")["ok"]

    def test_a_refused_validation_is_recorded_not_dropped(self, kb):
        rid = self._row(kb, "autonomous")
        evo.validate_knowledge(kb, rid, "eyemoeba")
        row = [k for k in evo.get_knowledge(kb)][0]
        assert "refused" in row["validation_method"]
        assert row["validated"] is False, (
            "a refusal nobody can see is identical to one nobody tried"
        )

    def test_validating_a_missing_row_is_an_error_not_a_silent_pass(self, kb):
        assert not evo.validate_knowledge(kb, 9999, "chazel")["ok"]
