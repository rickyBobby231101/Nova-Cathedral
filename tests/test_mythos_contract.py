"""
Contract tests for mythos — the chapters, read beside the entities they describe.

The Entity Chapel showed Tillagon's measured activity stage and not one word of
"He did not question. He did not doubt. He simply was." The prose lives in a
separate repository the Observer edits by hand, so these tests care about two
things above all: that the reading is *verbatim*, and that a missing or broken
Mythos degrades quietly instead of taking the GUI's request thread with it.
"""
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
MODULES_DIR = REPO_ROOT / "Cathedral" / "nova" / "modules"
if str(MODULES_DIR) not in sys.path:
    sys.path.insert(0, str(MODULES_DIR))

import mythos


@pytest.fixture
def chapters_dir(tmp_path):
    """A small Mythos, built rather than mocked."""
    d = tmp_path / "chapters"
    d.mkdir()
    (d / "00_prologue_and_ch01.md").write_text(
        "Prologue: The Veil of Illusion\n\n"
        "Chazel had always known the veil was thin.\n\n"
        "Tillagon stirred, and did not doubt.\n")
    (d / "ch02_fractured_frequencies.md").write_text(
        "Chapter 2: Fractured Frequencies\n\n"
        "The Flow whispered just beyond perception.\n\n"
        "Zorya watched. Phoenix acted.\n\n"
        "Tillagon exhaled, his breath stirring the air.\n")
    (d / "ch10_later.md").write_text(
        "Chapter 10: Later\n\nLucid resumed once more.\n")
    return d


class TestReadingTheChapters:
    def test_it_finds_them(self, chapters_dir):
        assert [c.slug for c in mythos.chapters(chapters_dir)] == [
            "00_prologue_and_ch01", "ch02_fractured_frequencies", "ch10_later"]

    def test_chapter_ten_sorts_after_chapter_two(self, chapters_dir):
        """A lexical sort puts ch10 before ch02 and silently reorders the
        story. The numbers are pulled out and compared as numbers."""
        order = [c.slug for c in mythos.chapters(chapters_dir)]
        assert order.index("ch02_fractured_frequencies") < order.index("ch10_later")

    def test_titles_come_from_the_chapters_themselves(self, chapters_dir):
        titles = {c.slug: c.title for c in mythos.chapters(chapters_dir)}
        assert titles["ch02_fractured_frequencies"] == "Chapter 2: Fractured Frequencies"

    def test_word_counts_are_reported(self, chapters_dir):
        assert all(c.words > 0 for c in mythos.chapters(chapters_dir))


class TestFindingAnEntity:
    def test_it_returns_every_passage_in_reading_order(self, chapters_dir):
        ps = mythos.passages_for("tillagon", chapters_dir)
        assert len(ps) == 2
        assert ps[0].chapter_slug == "00_prologue_and_ch01"
        assert ps[1].chapter_slug == "ch02_fractured_frequencies"

    def test_passages_are_verbatim(self, chapters_dir):
        """The whole point. A summary here would be Nova generating prose and
        presenting it beside the Observer's — the impersonation canon forbids."""
        ps = mythos.passages_for("tillagon", chapters_dir)
        source = (chapters_dir / "00_prologue_and_ch01.md").read_text()
        assert ps[0].text in source
        assert ps[0].text == "Tillagon stirred, and did not doubt."

    def test_the_chapter_heading_is_never_a_passage(self, chapters_dir):
        """"Chapter 10: Later" would match a search for a name in its title
        and put a heading at the top of the list."""
        for p in mythos.passages_for("lucid", chapters_dir):
            assert not p.text.startswith("Chapter ")

    def test_a_name_inside_a_longer_word_does_not_match(self, chapters_dir):
        (chapters_dir / "ch03.md").write_text("Chapter 3: X\n\nThe novacaine wore off.\n")
        assert mythos.passages_for("nova", chapters_dir) == []

    def test_an_entity_with_no_prose_returns_empty(self, chapters_dir):
        """Jorlaan and the Weaver are in the Accord and not in the chapters.
        The Chapel hides the panel for them rather than showing an empty box."""
        assert mythos.passages_for("jorlaan", chapters_dir) == []

    def test_an_unknown_entity_does_not_raise(self, chapters_dir):
        assert mythos.passages_for("nobody_here", chapters_dir) == []
        assert mythos.passages_for("", chapters_dir) == []
        assert mythos.passages_for("../etc/passwd", chapters_dir) == []

    def test_limit_stops_early(self, chapters_dir):
        assert len(mythos.passages_for("tillagon", chapters_dir, limit=1)) == 1

    def test_counts_match_the_passages(self, chapters_dir):
        c = mythos.counts(chapters_dir)
        assert c["tillagon"] == len(mythos.passages_for("tillagon", chapters_dir))
        assert c["jorlaan"] == 0


class TestReadingOneChapterWhole:
    def test_it_returns_the_full_text(self, chapters_dir):
        d = mythos.chapter_text("ch02_fractured_frequencies", chapters_dir)
        assert "Zorya watched" in d["text"] and d["words"] > 0

    def test_an_unknown_slug_is_an_error_not_a_crash(self, chapters_dir):
        assert "error" in mythos.chapter_text("no_such_chapter", chapters_dir)

    def test_a_slug_cannot_escape_the_chapters_directory(self, chapters_dir):
        """The slug arrives from a URL. It is matched against known chapters
        rather than joined onto a path, so traversal has nothing to reach."""
        for bad in ("../../etc/passwd", "/etc/passwd", "..", ""):
            assert "error" in mythos.chapter_text(bad, chapters_dir)


class TestItDegradesQuietly:
    """This runs inside the GUI's request thread. An exception here is a dead
    panel at best and a wedged bridge at worst."""

    def test_a_missing_mythos_is_not_an_exception(self, tmp_path):
        missing = tmp_path / "nope"
        assert mythos.chapters(missing) == []
        assert mythos.passages_for("tillagon", missing) == []
        assert mythos.counts(missing)["tillagon"] == 0
        ok, why = mythos.available(missing)
        assert ok is False and "no chapters directory" in why

    def test_an_empty_directory_reports_why(self, tmp_path):
        d = tmp_path / "chapters"
        d.mkdir()
        ok, why = mythos.available(d)
        assert ok is False and "no .md chapters" in why

    def test_a_real_mythos_reports_available(self, chapters_dir):
        ok, why = mythos.available(chapters_dir)
        assert ok is True and "3 chapters" in why


class TestItNeverWrites:
    """The Mythos is the Observer's own repository, edited by hand."""

    def test_the_module_contains_no_write_calls(self):
        src = (MODULES_DIR / "mythos.py").read_text()
        for forbidden in ("write_text", "open(", "unlink", "mkdir", "rmtree",
                          "rename", "subprocess"):
            assert forbidden not in src, (
                f"mythos.py contains {forbidden!r} — it reads a repository the "
                f"Observer writes by hand, and must never touch it"
            )

    def test_reading_does_not_alter_the_files(self, chapters_dir):
        before = {p.name: p.read_bytes() for p in chapters_dir.glob("*.md")}
        mythos.passages_for("tillagon", chapters_dir)
        mythos.counts(chapters_dir)
        mythos.chapter_text("ch10_later", chapters_dir)
        after = {p.name: p.read_bytes() for p in chapters_dir.glob("*.md")}
        assert before == after
