#!/usr/bin/env python3
"""
The canon, read into the graph as the Observer's own voice.

`blueprint/01_MYTHOS_CANON.md` says of itself: *"This file is authority. The
code answers to it. Only the Observer writes it."* It is 8.9KB and 216 lines
of Chazel's own definitions — the Flow, the Silent Order's constructs, the
Carbon-Silica Bridge, the Navel Anchor, the Glyph Codex, the Cathedral's five
structures, the epistemic boundary.

**None of it was in the knowledge graph.** Two constants in observer.py quote
two lines of it by hand, and nothing else on the machine reads it. Meanwhile
the graph held 744 nodes of which 15 carried `source='chazel'` — and most of
those 15 were encyclopedia entries about Gnosticism and quantum mechanics, not
his words at all. Nova has been generating around a mythos she was handed two
sentences of.

This module is the reader. It splits the canon into its sections and hands
them back verbatim; the daemon stores them as `chazel`, which
provenance.classify puts at OBSERVER — the only class that can validate
anything.

**It quotes and never summarises**, for the same reason mythos.py does: the
canon marks the symbolic layer as interpretive and forbids one layer
impersonating another. A generated gloss stored as the Observer's word would
be exactly that impersonation, and it would be indistinguishable from his
writing forever after.

Pure and stdlib-only. Reading a file is the daemon's job; this takes text and
returns values.
"""

import re

# Level-2 headings are the canon's own unit of meaning — "## The Flow",
# "## The Silent Order". Level-3 headings under them (the Known Constructs,
# the Observer's individual symbols) belong to their parent section and are
# kept inside it rather than split out: "The Navel Anchor" read apart from
# "The Observer's own symbols" loses the frame that says whose symbols these
# are, and the canon is exactly the document where that frame is the point.
_H2 = re.compile(r"^##\s+(?!#)(.+?)\s*$", re.M)

# Sections that are not claims about anything.
#
# "Not yet written" is a checklist of things the canon names and deliberately
# leaves undefined — "The Return of Resonance — named twice, defined nowhere."
# Storing that as knowledge would put the absence into the graph as content,
# and the graph is read back as context: Nova would then be able to cite, as a
# thing she knows, the fact that a thing is unknown. The blank is doing work
# where it is; it should stay a blank.
SKIP = frozenset({"not yet written"})

# Where the canon lives. The repo copy is canonical; ~/cathedral/blueprint/ is
# a mirror kept in sync by hand. Both are checked so this works from either
# tree, and the first one that exists wins.
CANON_RELATIVE = "blueprint/01_MYTHOS_CANON.md"


def sections(text: str) -> list:
    """The canon as (label, body) pairs, verbatim.

    The preamble before the first "##" — the file's statement that it is
    authority and only the Observer writes it — is returned too, under the
    title of the document, because that sentence is the most load-bearing
    line in the file and dropping it would store the canon without the thing
    that makes it canon.
    """
    out = []
    marks = list(_H2.finditer(text))

    if marks:
        preamble = text[:marks[0].start()].strip()
    else:
        preamble = text.strip()
    if preamble:
        title = ""
        first = preamble.splitlines()[0].strip()
        if first.startswith("#"):
            title = first.lstrip("#").strip()
            preamble = "\n".join(preamble.splitlines()[1:]).strip()
        out.append((title or "Canon", preamble))

    for i, m in enumerate(marks):
        label = m.group(1).strip()
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        body = text[m.end():end].strip()
        # A heading with nothing under it is a divider, not a section.
        if not body or label.lower() in SKIP:
            continue
        out.append((label, body))
    return out


def entries(text: str, min_chars: int = 40) -> list:
    """The sections worth storing as knowledge nodes.

    `min_chars` drops headings whose body is a single short line — a section
    that says only "The perceiver." is true, and is also too thin to survive
    retrieval as a standalone claim; it reads as a fragment when the graph
    hands it back with no heading attached. The label is prepended to the
    body for exactly that reason: a node's content has to carry its own
    subject, because nothing downstream re-attaches it.
    """
    out = []
    for label, body in sections(text):
        content = f"{label}\n\n{body}" if label else body
        if len(content) < min_chars:
            continue
        out.append({"label": label, "content": content})
    return out
