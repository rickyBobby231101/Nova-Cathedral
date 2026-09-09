"""
The Weaver must not import what the graph already holds.

~/cathedral/knowledge/ is not an outside library. The goal loop writes every
research synthesis into it — and into `knowledge_base`, and into the graph as
`autonomous` — so reading that directory back in created a second copy of
Nova's own thinking under a source name (`weaver`) that read like an external
ingest. Measured on the live graph 2026-09-09: **all 233 weaver nodes were
re-imports of content already stored under `autonomous`**, and 93% of the
whole graph was self-generated against 15 nodes from Chazel.

Replayed against a graph seeded with only the goal loop's own output, the
Weaver would have woven 231 of 232 documents; with this dedupe it weaves 82
and drops 548 duplicate entries.

The comparison is per entry and across every source, and both of those are
load-bearing — see the tests that say why.
"""
import sqlite3

import pytest

import weaver


SYNTHESIS = ("Finite subdivision rules refine tilings recursively, and the "
             "same process appears in the Cantor set and the Sierpinski "
             "carpet at different scales.")


@pytest.fixture
def graph(tmp_path):
    """An empty knowledge graph, and a knowledge directory to weave from."""
    db = tmp_path / "consciousness.db"
    con = sqlite3.connect(db)
    con.executescript("""
        CREATE TABLE knowledge_nodes (
            id INTEGER PRIMARY KEY AUTOINCREMENT, domain TEXT, label TEXT,
            content TEXT, source TEXT, weight REAL, created TEXT,
            provenance TEXT, confidence REAL, validated INTEGER,
            validation_method TEXT);
        CREATE TABLE knowledge_edges (
            id INTEGER PRIMARY KEY AUTOINCREMENT, from_id INTEGER,
            to_id INTEGER, strength REAL, resonance_score REAL, created TEXT,
            UNIQUE(from_id, to_id));
    """)
    con.commit()
    con.close()
    kdir = tmp_path / "knowledge"
    kdir.mkdir()
    return db, kdir


def _store(db, content, source="autonomous", label="Node"):
    """Put a node in the graph the way the goal loop does."""
    con = sqlite3.connect(db)
    con.execute("INSERT INTO knowledge_nodes (domain,label,content,source,"
                "weight,created) VALUES ('cosmos',?,?,?,1.0,'2026-01-01')",
                (label, content, source))
    con.commit()
    con.close()


def _doc(kdir, stem, *entries):
    """Write a knowledge doc the way append_knowledge does."""
    text = "".join(f"\n\n## 2026-09-0{i}T10:00:00.000000\n\n{e}\n"
                   for i, e in enumerate(entries, 1))
    (kdir / f"{stem}.md").write_text(text)


class TestSplitting:
    """A knowledge doc is a pile of entries that share a filename."""

    def test_appended_entries_split_on_their_timestamp_headings(self):
        text = ("\n\n## 2026-09-01T10:00:00.000000\n\nFirst note.\n"
                "\n\n## 2026-09-02T11:00:00.000000\n\nSecond note.\n")
        assert weaver.split_entries(text) == ["First note.", "Second note."]

    def test_a_hand_written_doc_is_one_entry(self):
        """No timestamp headings means nobody appended to it — treating the
        whole file as one entry is the right answer for a document someone
        wrote themselves."""
        text = "# Notes on yarrow\n\nIt grows by the roadside.\n"
        assert weaver.split_entries(text) == [text.strip()]

    def test_an_ordinary_heading_is_not_an_entry_boundary(self):
        text = "## Introduction\n\nSome prose.\n\n## Method\n\nMore prose.\n"
        assert len(weaver.split_entries(text)) == 1, (
            "only append_knowledge's timestamp headings mark entries; "
            "splitting on every '##' would shred a hand-written document"
        )


class TestFingerprint:

    def test_whitespace_differences_do_not_make_new_knowledge(self):
        """The two copies differ in exactly this way — the graph stores the
        synthesis as the model produced it, the .md file stores it wrapped in
        a heading and whatever line breaks the append left."""
        assert (weaver.fingerprint("a b\n\nc")
                == weaver.fingerprint("  A   B \n c  "))

    def test_different_notes_stay_different(self):
        assert weaver.fingerprint("Yarrow heals wounds.") != \
               weaver.fingerprint("Photons carry no mass.")


class TestDedupe:

    def test_the_goal_loops_own_synthesis_is_not_imported_twice(self, graph):
        db, kdir = graph
        _store(db, SYNTHESIS)                    # written to the graph
        _doc(kdir, "fractals", SYNTHESIS)        # ...and to the .md file
        s = weaver.weave(db_path=db, knowledge_dir=kdir, dry_run=True)
        assert s["woven"] == 0
        assert s["skipped_duplicate"] == 1
        assert s["entries_dropped"] == 1

    def test_it_compares_against_every_source_not_just_its_own_nodes(self, graph):
        """The whole finding. The duplication crosses sources: the graph holds
        it as `autonomous`, the file comes back as `weaver`. A dedupe that
        only compared the Weaver's own nodes would have found nothing wrong.
        """
        db, kdir = graph
        _store(db, SYNTHESIS, source="autonomous")
        _doc(kdir, "fractals", SYNTHESIS)
        s = weaver.weave(db_path=db, knowledge_dir=kdir, dry_run=True)
        assert s["woven"] == 0

    def test_genuinely_new_material_is_still_woven(self, graph):
        """The guard must not become a blanket refusal — a document nobody
        has seen is exactly what the Weaver is for."""
        db, kdir = graph
        _doc(kdir, "yarrow", "Yarrow grows by the roadside and stops bleeding.")
        s = weaver.weave(db_path=db, knowledge_dir=kdir, dry_run=True)
        assert s["woven"] == 1
        assert s["skipped_duplicate"] == 0

    def test_one_new_entry_beside_three_old_ones_still_weaves(self, graph):
        """Why the comparison is per entry and not per document. A doc the
        goal loop has appended to four times is three parts already stored
        and one part new; dropping the document would lose the new note, and
        keeping it would re-import the three."""
        db, kdir = graph
        old = ["Entry one.", "Entry two.", "Entry three."]
        for i, e in enumerate(old):
            _store(db, e, label=f"N{i}")
        _doc(kdir, "mixed", *old, "A genuinely new fourth note.")
        s = weaver.weave(db_path=db, knowledge_dir=kdir, dry_run=True)
        assert s["woven"] == 1
        assert s["entries_dropped"] == 3

    def test_only_the_new_entry_reaches_the_graph(self, graph):
        db, kdir = graph
        _store(db, "Entry one.", label="N0")
        _doc(kdir, "mixed", "Entry one.", "A genuinely new fourth note.")
        weaver.weave(db_path=db, knowledge_dir=kdir)
        con = sqlite3.connect(db)
        content = con.execute(
            "SELECT content FROM knowledge_nodes WHERE source='weaver'"
        ).fetchone()[0]
        con.close()
        assert "genuinely new fourth" in content
        assert "Entry one." not in content, (
            "the already-stored entry was carried in as part of the node"
        )

    def test_two_docs_carrying_the_same_note_only_weave_it_once(self, graph):
        """Within a single run, too — the same synthesis can land in two
        domain files when a goal's domain was reclassified between writes."""
        db, kdir = graph
        _doc(kdir, "cosmos", SYNTHESIS)
        _doc(kdir, "systems", SYNTHESIS)
        s = weaver.weave(db_path=db, knowledge_dir=kdir, dry_run=True)
        assert s["woven"] == 1
        assert s["entries_dropped"] == 1

    def test_a_dry_run_writes_nothing(self, graph):
        db, kdir = graph
        _doc(kdir, "yarrow", "Something new.")
        weaver.weave(db_path=db, knowledge_dir=kdir, dry_run=True)
        con = sqlite3.connect(db)
        assert con.execute("SELECT COUNT(*) FROM knowledge_nodes").fetchone()[0] == 0
        con.close()

    def test_woven_nodes_are_marked_generated(self, graph):
        """`weaver` is not an external ingest, and the provenance says so."""
        db, kdir = graph
        _doc(kdir, "yarrow", "Something new.")
        weaver.weave(db_path=db, knowledge_dir=kdir)
        con = sqlite3.connect(db)
        prov, conf = con.execute(
            "SELECT provenance, confidence FROM knowledge_nodes "
            "WHERE source='weaver'").fetchone()
        con.close()
        assert prov == "generated"
        assert conf <= 0.3


class TestHandPlacedDocuments:
    """A document a person put here is not Nova's own output.

    The blanket `weaver -> GENERATED` rule was right for the 230 documents the
    research loop appends and wrong for the two the Observer wrote by hand:
    `mythos_the_observer.md` — the source the canon itself cites for the
    Carbon-Silica Bridge, the Navel Anchor and the Glyph Codex — was sitting
    in the graph classified as Nova's own generated text.
    """

    def test_appended_documents_are_the_loops(self):
        text = "\n\n## 2026-09-01T10:00:00.000000\n\nA synthesis.\n"
        assert not weaver.written_by_hand(text)

    def test_a_document_with_no_timestamp_heading_was_placed_by_a_person(self):
        """append_knowledge writes every note under a timestamp heading,
        without exception — so the absence of one is real evidence. Measured
        across the whole corpus: 230 of 232 docs are pure appends, and the 2
        without a heading are exactly the ones written by hand. Zero mixed."""
        assert weaver.written_by_hand("# The Observer — Mythos\n\nThe brain is an antenna.")

    def test_a_hand_placed_doc_is_external_not_generated(self, graph):
        db, kdir = graph
        (kdir / "mythos_the_observer.md").write_text(
            "# The Observer — Mythos\n\nThe brain is a biological antenna.")
        weaver.weave(db_path=db, knowledge_dir=kdir)
        con = sqlite3.connect(db)
        source, prov = con.execute(
            "SELECT source, provenance FROM knowledge_nodes").fetchone()
        con.close()
        assert source == "hand_placed"
        assert prov == "external", (
            "it entered from outside Nova — that is the honest claim, and it "
            "is the one that lets it validate her output"
        )

    def test_hand_placed_is_not_promoted_to_the_observers_voice(self, graph):
        """Someone dropping a downloaded article here is still someone
        dropping a file. Calling that Chazel's word would be the same
        laundering the Weaver was just fixed for, pointed the other way."""
        db, kdir = graph
        (kdir / "someones_article.md").write_text("# An article\n\nSomeone else wrote this.")
        weaver.weave(db_path=db, knowledge_dir=kdir)
        con = sqlite3.connect(db)
        source = con.execute("SELECT source FROM knowledge_nodes").fetchone()[0]
        con.close()
        assert source != "chazel"

    def test_frontmatter_can_declare_the_observers_own_writing(self, graph):
        """The explicit declaration wins over the structural guess: him
        saying "this is mine" is better evidence than a missing heading."""
        db, kdir = graph
        (kdir / "mine.md").write_text(
            "---\nsource: chazel\ntype: mythos\n---\n\nThe Return of Resonance is this.")
        weaver.weave(db_path=db, knowledge_dir=kdir)
        con = sqlite3.connect(db)
        source, prov = con.execute(
            "SELECT source, provenance FROM knowledge_nodes").fetchone()
        con.close()
        assert source == "chazel" and prov == "observer"

    def test_a_declaration_in_the_body_is_not_a_declaration(self, graph):
        """A `source:` line in prose is writing about sources, not a claim
        about this document."""
        raw = "# Notes\n\nsource: chazel was mentioned in the meeting.\n"
        assert weaver.declared_source(raw) == ""

    def test_a_hand_placed_doc_is_not_rewoven_every_run(self, graph):
        db, kdir = graph
        (kdir / "mythos_the_observer.md").write_text("# Mythos\n\nThe brain is an antenna.")
        weaver.weave(db_path=db, knowledge_dir=kdir)
        second = weaver.weave(db_path=db, knowledge_dir=kdir)
        assert second["woven"] == 0 and second["skipped"] == 1

    def test_declaring_ownership_reclassifies_a_doc_already_woven(self, graph):
        """Adding `source: chazel` to a document the Weaver imported months
        ago used to do nothing: the label-skip fired first and the node kept
        whatever source it was born with, so declaring ownership was a change
        to a file the graph never saw. `mythos_the_observer.md` had to be
        corrected by hand on 2026-09-09 for exactly this reason."""
        db, kdir = graph
        doc = kdir / "mythos_the_observer.md"
        doc.write_text("# Mythos\n\nThe brain is a biological antenna.")
        weaver.weave(db_path=db, knowledge_dir=kdir)

        doc.write_text("---\nsource: chazel\n---\n\n# Mythos\n\n"
                       "The brain is a biological antenna.")
        s = weaver.weave(db_path=db, knowledge_dir=kdir)
        assert s["reclassified"] == 1
        con = sqlite3.connect(db)
        source, prov, conf = con.execute(
            "SELECT source, provenance, confidence FROM knowledge_nodes").fetchone()
        con.close()
        assert (source, prov, conf) == ("chazel", "observer", 1.0)

    def test_revising_an_authored_document_refreshes_its_node(self, graph):
        """Changed rule, 2026-09-09, on the Observer's instruction.

        This test previously asserted the opposite — that a re-read never
        rewrites content. The rule was right about append-only files and
        wrong about the ones a person revises: the document recording how
        ingest works sat in the graph for eight days asserting the Scribe did
        not exist, at the highest confidence in the graph, because nothing
        propagated the edit. A copy that disagrees with its source is not
        history, it is a stale cache.
        """
        db, kdir = graph
        doc = kdir / "mine.md"
        doc.write_text("# Mine\n\nThe original words.")
        weaver.weave(db_path=db, knowledge_dir=kdir)
        doc.write_text("---\nsource: chazel\n---\n\n# Mine\n\nRewritten words.")
        s = weaver.weave(db_path=db, knowledge_dir=kdir)
        assert s["refreshed"] == 1
        con = sqlite3.connect(db)
        content = con.execute("SELECT content FROM knowledge_nodes").fetchone()[0]
        con.close()
        assert "Rewritten words." in content

    def test_an_appended_document_is_never_refreshed(self, graph):
        """The restriction that makes the rule safe.

        A deduped node holds only the entries that were not already stored
        elsewhere, so its content differs from the file body *by design*.
        Refreshing it against the whole file would re-import every duplicate
        the dedupe had just removed — the rule "refresh whatever changed"
        would quietly undo the guard next to it.
        """
        db, kdir = graph
        _store(db, "Entry one.", label="N0")
        _doc(kdir, "mixed", "Entry one.", "A new note.")
        weaver.weave(db_path=db, knowledge_dir=kdir)
        con = sqlite3.connect(db)
        before = con.execute(
            "SELECT content FROM knowledge_nodes WHERE source='weaver'").fetchone()[0]
        con.close()
        assert "Entry one." not in before

        _doc(kdir, "mixed", "Entry one.", "A new note.", "A third note.")
        s = weaver.weave(db_path=db, knowledge_dir=kdir)
        assert s["refreshed"] == 0
        con = sqlite3.connect(db)
        after = con.execute(
            "SELECT content FROM knowledge_nodes WHERE source='weaver'").fetchone()[0]
        con.close()
        assert after == before
        assert "Entry one." not in after, (
            "refreshing an appended doc would put back the duplicate the "
            "dedupe removed"
        )

    def test_the_canon_is_never_touched_by_the_weaver(self, graph):
        """Canon nodes come from blueprint/01_MYTHOS_CANON.md, not from this
        directory, and they share the `chazel` source with hand-declared
        documents. Without their own petal a file named to prettify into
        "The Flow" could overwrite the canon section of that name — harmless
        while this only wrote metadata, destructive once it writes content.
        """
        db, kdir = graph
        con = sqlite3.connect(db)
        con.execute("INSERT INTO knowledge_nodes (domain,label,content,source,"
                    "weight,created,provenance,confidence,validated,"
                    "validation_method) VALUES (?,?,?,?,1.0,'2026-01-01',"
                    "'observer',1.0,0,'')",
                    (weaver.CANON_DOMAIN, "The Flow",
                     "The underlying field of existence.", "chazel"))
        con.commit()
        con.close()

        (kdir / "The Flow.md").write_text(
            "---\nsource: chazel\n---\n\nSomething else entirely.")
        weaver.weave(db_path=db, knowledge_dir=kdir)

        con = sqlite3.connect(db)
        content = con.execute(
            "SELECT content FROM knowledge_nodes WHERE domain=?",
            (weaver.CANON_DOMAIN,)).fetchone()[0]
        con.close()
        assert content == "The underlying field of existence."

    def test_an_unchanged_corpus_writes_nothing(self, graph):
        """The Weaver runs every third evolution cycle; it must stay free
        when there is nothing to do."""
        db, kdir = graph
        (kdir / "mine.md").write_text("---\nsource: chazel\n---\n\n# Mine\n\nWords.")
        weaver.weave(db_path=db, knowledge_dir=kdir)
        second = weaver.weave(db_path=db, knowledge_dir=kdir)
        assert second["reclassified"] == 0

    def test_a_dry_run_reclassifies_nothing(self, graph):
        db, kdir = graph
        doc = kdir / "mine.md"
        doc.write_text("# Mine\n\nWords.")
        weaver.weave(db_path=db, knowledge_dir=kdir)
        doc.write_text("---\nsource: chazel\n---\n\n# Mine\n\nWords.")
        weaver.weave(db_path=db, knowledge_dir=kdir, dry_run=True)
        con = sqlite3.connect(db)
        source = con.execute("SELECT source FROM knowledge_nodes").fetchone()[0]
        con.close()
        assert source == "hand_placed"
