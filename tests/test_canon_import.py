"""
The Observer's own voice, read into the graph.

`blueprint/01_MYTHOS_CANON.md` says of itself: "This file is authority. The
code answers to it. Only the Observer writes it." It is 8.9KB of Chazel's own
definitions, and until 2026-09-09 **not one line of it was in the knowledge
graph** — two constants in observer.py quoted two sentences by hand and
nothing else on the machine read it.

Meanwhile the graph held 744 nodes, 15 marked `source='chazel'`, and most of
those 15 were encyclopedia entries about Gnosticism and quantum mechanics
rather than anything he wrote. The imbalance was never only a ratio: it was
that the authority document and the graph had never been introduced.

These pin the reader (which must quote, never summarise), the skip list, and
the property that makes it usable — re-running it is free.
"""
import sys
from pathlib import Path

import pytest

REPO_ROOT   = Path(__file__).resolve().parent.parent
MODULES_DIR = REPO_ROOT / "Cathedral" / "nova" / "modules"
if str(MODULES_DIR) not in sys.path:
    sys.path.insert(0, str(MODULES_DIR))

import canon
import provenance as pv


SAMPLE = """# MYTHOS CANON

**This file is authority. The code answers to it.** Only the Observer writes it.

---

## The Flow
The underlying field of existence. Everything emerges from and returns to it.

## The Silent Order
A force of distortion and control.

### Known Constructs
- The Fold
- Echo Chambers

## Not yet written
- [ ] **The Return of Resonance** — named twice, defined nowhere.
"""


class TestReader:

    def test_sections_split_on_level_two_headings(self):
        labels = [lab for lab, _ in canon.sections(SAMPLE)]
        assert "The Flow" in labels and "The Silent Order" in labels

    def test_level_three_headings_stay_with_their_parent(self):
        """"The Navel Anchor" read apart from "The Observer's own symbols"
        loses the frame that says whose symbols these are — and the canon is
        exactly the document where that frame is the point."""
        body = dict(canon.sections(SAMPLE))["The Silent Order"]
        assert "Known Constructs" in body and "The Fold" in body

    def test_the_preamble_is_kept(self):
        """The line saying the file is authority is the most load-bearing
        sentence in it; storing the canon without it stores the canon without
        the thing that makes it canon."""
        body = dict(canon.sections(SAMPLE))["MYTHOS CANON"]
        assert "authority" in body and "Only the Observer writes it" in body

    def test_not_yet_written_is_skipped(self):
        """A checklist of things deliberately left undefined. Storing it would
        put the absence into the graph as content — and the graph is read back
        as context, so Nova could then cite, as a thing she knows, the fact
        that a thing is unknown."""
        assert "Not yet written" not in dict(canon.sections(SAMPLE))

    def test_content_is_verbatim_never_summarised(self):
        """Same restraint as mythos.py. A generated gloss stored as the
        Observer's word would be indistinguishable from his writing forever
        after — the impersonation the canon itself forbids."""
        body = dict(canon.sections(SAMPLE))["The Flow"]
        assert body == ("The underlying field of existence. Everything "
                        "emerges from and returns to it.")

    def test_each_entry_carries_its_own_subject(self):
        """A node's content has to name what it is about, because nothing
        downstream re-attaches the heading when the graph hands it back."""
        entry = [e for e in canon.entries(SAMPLE) if e["label"] == "The Flow"][0]
        assert entry["content"].startswith("The Flow")

    def test_a_document_with_no_headings_is_still_read(self):
        out = canon.sections("Just a paragraph of canon with no headings.")
        assert len(out) == 1 and "Just a paragraph" in out[0][1]

    def test_empty_text_yields_nothing(self):
        assert canon.entries("") == []


class TestTheRealCanon:
    """Against the file on disk, because that is what actually gets stored."""

    def _text(self):
        p = REPO_ROOT / canon.CANON_RELATIVE
        if not p.exists():
            pytest.skip("no canon in this tree")
        return p.read_text()

    def test_the_real_canon_yields_its_sections(self):
        labels = [e["label"] for e in canon.entries(self._text())]
        for expected in ("The Flow", "The Silent Order", "Harmonic Accord",
                         "The Observer's own symbols", "EPISTEMIC BOUNDARY"):
            assert expected in labels, f"{expected} missing from the canon read"

    def test_the_real_canon_skips_the_blanks(self):
        labels = [e["label"] for e in canon.entries(self._text())]
        assert "Not yet written" not in labels


class TestImportIntoTheGraph:

    def test_the_canon_lands_as_chazel(self, nova, tmp_path):
        p = tmp_path / "blueprint" / "01_MYTHOS_CANON.md"
        p.parent.mkdir(parents=True)
        p.write_text(SAMPLE)
        nova._canon_path = lambda: p

        r = nova.import_canon()
        assert r["ok"] and r["added"]
        with nova._db() as con:
            rows = con.execute(
                "SELECT source, provenance, confidence FROM knowledge_nodes"
            ).fetchall()
        assert rows and all(x[0] == "chazel" for x in rows)
        assert all(x[1] == pv.OBSERVER for x in rows)
        assert all(x[2] == pv.CEILING[pv.OBSERVER] for x in rows), (
            "his words are the one thing in the graph that can settle a "
            "question — that is the whole reason to import them"
        )

    def test_running_it_twice_adds_nothing(self, nova, tmp_path):
        p = tmp_path / "01_MYTHOS_CANON.md"
        p.write_text(SAMPLE)
        nova._canon_path = lambda: p

        first = nova.import_canon()
        second = nova.import_canon()
        assert first["added"] and not second["added"]
        assert second["skipped"] == len(first["added"])

    def test_editing_one_section_imports_only_that_section(self, nova, tmp_path):
        """The property that makes this usable: he edits a paragraph,
        restarts, and that paragraph lands — not thirteen duplicates."""
        p = tmp_path / "01_MYTHOS_CANON.md"
        p.write_text(SAMPLE)
        nova._canon_path = lambda: p
        nova.import_canon()

        p.write_text(SAMPLE + "\n## The Return of Resonance\n"
                              "What the Cathedral is for. Written at last.\n")
        r = nova.import_canon()
        assert r["added"] == ["The Return of Resonance"]

    def test_a_missing_canon_is_an_error_not_a_crash(self, nova, tmp_path):
        nova._canon_path = lambda: tmp_path / "nope.md"
        r = nova.import_canon()
        assert r["ok"] is False and "no canon" in r["error"]

    def test_the_canon_can_validate_what_she_generated(self, nova, tmp_path):
        """The point of OBSERVER provenance. Everything else in the graph is
        her own output, and self-generated material cannot validate
        self-generated material — so without his voice there was nothing in
        the graph capable of settling anything."""
        p = tmp_path / "01_MYTHOS_CANON.md"
        p.write_text(SAMPLE)
        nova._canon_path = lambda: p
        nova.import_canon()
        ok, _ = pv.check_validation("autonomous", "chazel")
        assert ok
