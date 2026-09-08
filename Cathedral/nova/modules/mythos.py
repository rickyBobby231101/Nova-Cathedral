"""
mythos — the chapters, read as a source the Cathedral can cite.

The Harmonic Accord has two halves that never met. The Entity Chapel in the
GUI shows Tillagon, Eyemoeba, Phoenix, Zorya, Jorlaan and the Weaver with live
measured stages out of the database. The prose that says who they *are* was
recovered 2026-09-05 into a separate repository, unreachable from anything
Nova rendered. It now lives at `mythos/` in this tree, folded in on
2026-09-08 with its own history intact.

So the Chapel could tell you Tillagon's activity stage and not one word of
"He did not question. He did not doubt. He simply was."

This module reads the chapters and finds where an entity actually appears. It
does not summarise, interpret, or generate: a passage returned here is a
paragraph the Observer wrote, quoted, with its chapter and position. That
restraint is deliberate — blueprint/01_MYTHOS_CANON.md marks the symbolic
layer as interpretive, and a generated gloss presented beside real prose would
be exactly the impersonation that file forbids.

Read-only, and defensive about it: the chapters are prose the Observer
writes by hand, and being in the same repository as the code does not make
them the code's to edit. Nothing here writes to them, and a missing or
half-written chapters directory returns empty rather than raising into the
GUI's request thread.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

# The Mythos lives inside this repository as of 2026-09-08 — folded in with
# `git subtree add --prefix=mythos`, so its four commits are Cathedral history
# rather than a second repo's. The Observer's instruction was plain:
# everything should be part of Nova Cathedral.
#
# ~/Mythos is still checked for, second. It is not dead: the pre-fold clone is
# still on disk with an unmerged chapter-4 draft on a branch, and deleting a
# repository to tidy a path is not a trade this project makes. In-repo wins so
# that a checkout is self-contained and the GUI reads what the branch says.
_REPO_ROOT = Path(__file__).resolve().parents[3]
MYTHOS_ROOT = _REPO_ROOT / "mythos"
if not (MYTHOS_ROOT / "chapters").is_dir():
    MYTHOS_ROOT = Path.home() / "Mythos"
CHAPTERS_DIR = MYTHOS_ROOT / "chapters"

# The Chapel's six, plus the two figures the chapters centre on. Keys match the
# entity keys the GUI already uses in selectEntity(), so the panel needs no
# translation table of its own.
#
# Aliases exist because the prose does not always use the Chapel's name: the
# Weaver appears as "the Weaver" but also as the loom/threads imagery, and
# Chazel is "the Observer" as often as by name. Only literal name matches are
# used — an alias that needed interpretation would be this module guessing.
ALIASES: dict[str, tuple[str, ...]] = {
    "tillagon":  ("Tillagon",),
    "eyemoeba":  ("Eyemoeba",),
    "phoenix":   ("Phoenix",),
    "zorya":     ("Zorya",),
    "jorlaan":   ("Jorlaan",),
    "weaver":    ("Weaver",),
    "chazel":    ("Chazel",),
    "lucid":     ("Lucid",),
    "nova":      ("Nova",),
}


@dataclass
class Chapter:
    """One chapter file, in reading order."""
    slug: str
    title: str
    path: Path
    order: int
    words: int = 0

    def text(self) -> str:
        try:
            return self.path.read_text("utf-8")
        except OSError:
            return ""


@dataclass
class Passage:
    """A paragraph an entity appears in, quoted verbatim."""
    entity: str
    chapter_slug: str
    chapter_title: str
    order: int
    index: int              # paragraph number within the chapter
    text: str
    names: list[str] = field(default_factory=list)


def _order_of(name: str) -> int:
    """Sort chapters by the number in their filename.

    The files are named 00_prologue_and_ch01.md, ch02_..., ch03_... — a plain
    lexical sort happens to work today and would break the moment a chapter
    reaches double digits or someone adds an interlude. Pull the first run of
    digits and sort on that, falling back to a large number so an unnumbered
    file lands at the end rather than silently first.
    """
    m = re.search(r"(\d+)", name)
    return int(m.group(1)) if m else 9999


def _title_of(text: str, fallback: str) -> str:
    """The chapter's own first line, if it declares one."""
    for line in text.splitlines():
        line = line.strip()
        if line:
            return line.lstrip("# ").strip() or fallback
    return fallback


def chapters(root: Path | None = None) -> list[Chapter]:
    """Every chapter, in reading order. Empty if the Mythos isn't present."""
    d = (root or CHAPTERS_DIR)
    try:
        files = sorted(d.glob("*.md"), key=lambda p: (_order_of(p.name), p.name))
    except OSError:
        return []
    out = []
    for i, p in enumerate(files):
        try:
            t = p.read_text("utf-8")
        except OSError:
            continue
        out.append(Chapter(slug=p.stem, title=_title_of(t, p.stem),
                           path=p, order=i, words=len(t.split())))
    return out


def paragraphs(text: str) -> list[str]:
    """Prose paragraphs, blank-line separated, heading dropped.

    The heading is dropped because "Chapter 4: The Waking of Lucid" mentions
    Lucid without being about him in the sense a reader means — it would put a
    title line at the top of every passage list for that chapter.
    """
    parts = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    return [p for p in parts if not re.match(r"^Chapter\s+\d+\s*:", p)]


def _mentions(para: str, names: tuple[str, ...]) -> list[str]:
    """Which of `names` appear in this paragraph, as whole words."""
    found = []
    for n in names:
        if re.search(rf"\b{re.escape(n)}\b", para):
            found.append(n)
    return found


def passages_for(entity: str, root: Path | None = None,
                 limit: int = 0) -> list[Passage]:
    """Every paragraph the named entity appears in, in reading order.

    Verbatim. No summary, no synthesis — see the module docstring.
    """
    key = (entity or "").strip().lower()
    names = ALIASES.get(key)
    if not names:
        # Unknown key: match the literal word, capitalised as a name would be.
        if not key.isalpha():
            return []
        names = (key.capitalize(),)

    out: list[Passage] = []
    for ch in chapters(root):
        for i, para in enumerate(paragraphs(ch.text())):
            hits = _mentions(para, names)
            if not hits:
                continue
            out.append(Passage(entity=key, chapter_slug=ch.slug,
                               chapter_title=ch.title, order=ch.order,
                               index=i, text=para, names=hits))
            if limit and len(out) >= limit:
                return out
    return out


def counts(root: Path | None = None) -> dict[str, int]:
    """How many passages each known entity has. Drives the Chapel's badges."""
    chs = chapters(root)
    tally = {k: 0 for k in ALIASES}
    for ch in chs:
        for para in paragraphs(ch.text()):
            for key, names in ALIASES.items():
                if _mentions(para, names):
                    tally[key] += 1
    return tally


def chapter_text(slug: str, root: Path | None = None) -> dict:
    """One chapter in full, for reading in place."""
    for ch in chapters(root):
        if ch.slug == slug:
            return {"slug": ch.slug, "title": ch.title,
                    "words": ch.words, "text": ch.text()}
    return {"error": f"no chapter '{slug}'"}


def available(root: Path | None = None) -> tuple[bool, str]:
    """Whether there is a Mythos to read, and why not if there isn't."""
    d = (root or CHAPTERS_DIR)
    if not d.is_dir():
        return False, f"no chapters directory at {d}"
    chs = chapters(d)
    if not chs:
        return False, f"{d} contains no .md chapters"
    return True, f"{len(chs)} chapters"
