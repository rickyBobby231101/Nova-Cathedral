#!/usr/bin/env python3
"""The Weaver — knowledge graph architect of the Rose Cathedral.

Weaves Nova's learned knowledge documents (~/cathedral/knowledge/*.md) into
the knowledge graph: each document becomes a node in a domain petal, and
documents that share enough significant vocabulary get connected by edges
(light-threads). Re-runnable: already-woven documents (matched by label with
source='weaver') are skipped, and edge weaving strengthens existing threads
rather than duplicating them (mirrors the daemon's ON CONFLICT upsert).

**It also weaves nothing the graph already holds.** This directory is not an
outside library — the goal loop writes every research synthesis into it, and
into the graph as `autonomous`, so reading it back created a second copy of
Nova's own thinking wearing a source name that looked like an ingest. Every
one of the 233 weaver nodes in the live graph on 2026-09-09 was such a copy.
Entries are compared by content fingerprint against the whole graph, not just
against the Weaver's own nodes, because the duplication crosses sources.

Usage:
    python3 weaver.py            # weave new docs + edges
    python3 weaver.py --dry-run  # show what would be woven, change nothing
"""

import argparse
import re
import sqlite3
from collections import Counter
from datetime import datetime
from pathlib import Path

import provenance

HOME = Path.home()
KNOWLEDGE_DIR = HOME / "cathedral" / "knowledge"
DB_PATH = HOME / "cathedral" / "memory" / "consciousness.db"

# The canon's own petal. Nodes there are imported from
# blueprint/01_MYTHOS_CANON.md by the daemon, never from this
# directory — the Weaver reads them only to stay out of their way.
CANON_DOMAIN = "canon"

# Domain petals: first matching bucket wins on score. Keep the list short —
# each domain is a petal in the rose window, and 24 is the geometric maximum.
DOMAIN_KEYWORDS = {
    "herbal": ["herb", "plant", "chamomile", "valerian", "tincture", "remedy",
               "botanical", "medicinal", "herbalis", "holistic"],
    "cosmos": ["astronomy", "celestial", "star", "cosmic", "aerospace",
               "atlas", "navigat", "planet", "orbit"],
    "cathedral": ["cathedral", "conduit", "stone", "archive", "sanctum",
                  "spire", "nave", "harmonic conduit"],
    "consciousness": ["consciousness", "awareness", "meditation", "mind",
                      "dream", "transcend", "mystical", "perception"],
    "wellbeing": ["sleep", "circadian", "health", "healing", "wellness",
                  "relaxation", "stress"],
    "arts": ["art", "music", "history", "painting", "sculpture", "poetry"],
    "systems": ["plugin", "code", "python", "module", "daemon", "database",
                "algorithm", "protocol"],
    "mythos": ["mythos", "silent order", "harmonic accord", "tillagon",
               "eyemoeba", "phoenix", "zorya", "the flow", "distortion"],
}

# A document filed by the Scribe arrives carrying YAML frontmatter. Weaving
# it whole puts `type`, `status`, `active`, `scribe`, `filed` into the node's
# vocabulary — metadata every filed document shares, so they would thread to
# each other on how they were filed rather than on what they say. (Same shape
# as the Eyemoeba motifs that turned out to be the corpus's own vocabulary.)
# Only the block is dropped; no YAML is parsed, so a malformed block costs
# nothing here.
_FRONTMATTER_RE = re.compile(r"\A---\r?\n.*?\r?\n---[ \t]*\r?\n?", re.DOTALL)


def strip_frontmatter(text: str) -> str:
    return _FRONTMATTER_RE.sub("", text, count=1)


# `append_knowledge` writes each note as "\n\n## <iso timestamp>\n\n<content>\n",
# so a knowledge doc is not one document — it is a pile of separate entries
# that happen to share a filename. Splitting on that heading is what makes
# per-entry deduplication possible; a doc with no such heading is one entry,
# which is the right answer for a file someone wrote by hand.
_ENTRY_HEADING_RE = re.compile(r"^##\s+\d{4}-\d{2}-\d{2}T[\d:.]+\s*$", re.M)


def split_entries(text: str) -> list:
    """A knowledge doc as the entries it was appended in."""
    return [p.strip() for p in _ENTRY_HEADING_RE.split(text) if p.strip()]


def written_by_hand(text: str) -> bool:
    """True when a person put this document here, not the goal loop.

    `append_knowledge` writes every note under a "## <iso timestamp>"
    heading, without exception — so a document with no such heading was not
    produced by the research loop. Measured across the whole corpus on
    2026-09-09: 230 of 232 documents are purely appended entries, 2 have no
    timestamp heading at all, and those 2 are exactly the ones the Observer
    wrote by hand. Zero mixed. No new convention is needed and no file has to
    be edited to declare itself; the distinction is already on disk.

    What this does NOT establish is authorship of the *content*. A person
    placing a downloaded article here is still a person placing a file, so
    these are stored as `hand_placed` (EXTERNAL — it entered from outside
    Nova, which is the honest claim) rather than as the Observer's voice.
    Frontmatter `source: chazel` is how a document says it is his; see
    declared_source.
    """
    return not _ENTRY_HEADING_RE.search(text)


_DECLARED_SOURCE_RE = re.compile(
    r"^\s*(?:source|author)\s*:\s*[\"']?([A-Za-z0-9_:.\-]+)", re.M)


def declared_source(raw: str) -> str:
    """A `source:` or `author:` line in the doc's frontmatter, or "".

    Read from the frontmatter block only — a `source:` line in the body is
    prose about sources, not a claim about this document. An explicit
    declaration always wins over the structural guess, because the Observer
    saying "this is mine" is better evidence than the absence of a timestamp.
    """
    m = _FRONTMATTER_RE.match(raw)
    if not m:
        return ""
    found = _DECLARED_SOURCE_RE.search(m.group(0))
    return found.group(1).strip().lower() if found else ""


# One definition, two callers — the canon importer needs it too, and it must
# not depend on the Weaver being importable. See provenance.fingerprint.
fingerprint = provenance.fingerprint


def graph_fingerprints(con) -> set:
    """Every piece of knowledge the graph already holds, from any source.

    Deliberately not filtered to source='weaver'. The duplication this exists
    to stop crosses sources — the goal loop stores a synthesis as
    `autonomous` and writes the same text to a .md file, which came back in
    as `weaver`. A dedupe that only compared the Weaver's own nodes would
    have found nothing wrong at all.
    """
    return {fingerprint(r[0]) for r in
            con.execute("SELECT content FROM knowledge_nodes")}


STOPWORDS = set("""
the and for with that this from have will your which their about would there
been they them then than what when where into more some also each other
such only over very just like most make made through being under between
""".split())


def classify_domain(name: str, text: str) -> str:
    # Filename is the strongest signal — every doc's *content* talks about the
    # Cathedral, so without this weighting everything lands in one petal.
    fname = name.lower()
    body = text[:3000].lower()
    scores = {}
    for domain, keys in DOMAIN_KEYWORDS.items():
        scores[domain] = sum(fname.count(k) * 5 + body.count(k) for k in keys)
    best = max(scores, key=scores.get)
    return best if scores[best] > 0 else "knowledge"


def significant_words(text: str, top: int = 60) -> set:
    words = re.findall(r"[a-z]{5,}", text.lower())
    counts = Counter(w for w in words if w not in STOPWORDS)
    return {w for w, _ in counts.most_common(top)}


def prettify(stem: str) -> str:
    label = re.sub(r"[_\-]+", " ", stem).strip()
    return label[:1].upper() + label[1:]


def _reclassify(con, label: str, declared: str) -> int:
    """Point an existing node at its declared source. Returns rows changed.

    Guarded on the source actually differing, so a run over an unchanged
    corpus writes nothing at all — the Weaver runs on every third evolution
    cycle and must stay free when there is nothing to do.
    """
    prov = provenance.classify(declared)
    cur = con.execute(
        "UPDATE knowledge_nodes SET source=?, provenance=?, confidence=?, "
        "validation_method=? WHERE label=? AND source IS NOT ? "
        "AND domain IS NOT ?",
        (declared, prov, provenance.confidence_for(prov),
         f"reclassified from the document's declared source: {declared}",
         label, declared, CANON_DOMAIN))
    return cur.rowcount


def _refresh(con, label: str, body: str) -> int:
    """Bring a node back in line with the document it was read from.

    Only ever called for a document a person authored — see the caller. An
    append-only file is not revised in place: new material arrives as new
    entries, which is a different operation, and comparing a deduped node
    against the whole file body would re-import every duplicate the dedupe
    had just removed. That is the trap this restriction exists to avoid, and
    it is why "refresh whatever changed" is the wrong rule.

    Guarded on the content actually differing, so an unchanged corpus writes
    nothing. Never touches the canon's own petal.
    """
    cur = con.execute(
        "UPDATE knowledge_nodes SET content=?, validation_method=? "
        "WHERE label=? AND content IS NOT ? AND domain IS NOT ?",
        (body, "content refreshed from the source document",
         label, body, CANON_DOMAIN))
    return cur.rowcount


def weave(db_path=DB_PATH, knowledge_dir=KNOWLEDGE_DIR,
          min_similarity=0.18, max_edges_per_node=3, dry_run=False) -> dict:
    """Weave new knowledge docs into the graph. Returns a summary dict.

    Callable from the daemon (cheap when nothing is new: one SELECT plus
    file stats) or from the CLI below.
    """
    docs = sorted(Path(knowledge_dir).rglob("*.md"))
    con = sqlite3.connect(db_path)
    # Not scoped to source='weaver' any more: a hand-placed doc is now stored
    # under its own source, and scoping the "already woven" check to `weaver`
    # would re-weave it on every run.
    # Labels the Weaver manages. `chazel` is in the set because a document
    # can declare itself his; CANON_DOMAIN is excluded because those nodes
    # come from blueprint/01_MYTHOS_CANON.md, not from this directory, and
    # nothing here may write to them.
    existing = {r[0] for r in con.execute(
        "SELECT label FROM knowledge_nodes WHERE source IN "
        "('weaver', 'hand_placed', 'chazel') AND domain IS NOT ?",
        (CANON_DOMAIN,))}

    # What the graph already holds, so nothing is imported twice. Measured on
    # the live corpus 2026-09-09: 421 of 681 entries (62%) across 232 docs
    # were already stored, 151 docs duplicated in full.
    known = graph_fingerprints(con)

    woven, skipped, skipped_duplicate, entries_dropped = [], 0, 0, 0
    reclassified = refreshed = 0
    for doc in docs:
        if doc.name.startswith("."):   # dotfiles = daemon naming bug, not docs
            continue
        label = prettify(doc.stem)
        if label in existing:
            skipped += 1
            # A doc already in the graph can still change hands. Adding
            # `source: chazel` to a document the Weaver imported months ago
            # had no effect before this — the label-skip fired first and the
            # node kept whatever source it was born with, so declaring
            # ownership was a change to a file that the graph never saw.
            # Metadata only: the source, its provenance and its confidence.
            # Content is never rewritten here, because a re-read is not a
            # correction and the document is the Observer's, not the code's.
            raw = doc.read_text(encoding="utf-8", errors="replace")
            declared = declared_source(raw)
            if declared and not dry_run:
                reclassified += _reclassify(con, label, declared)
            # A document a person wrote can be revised, and the node is a copy
            # of it — a copy that disagrees with its source is not history,
            # it is a stale cache. That is not a hypothetical: the document
            # recording how ingest works sat in the graph for eight days
            # asserting that the Scribe did not exist, at the highest
            # confidence in the graph, because nothing propagated the edit.
            #
            # Restricted to authored documents on purpose. See _refresh.
            body = strip_frontmatter(raw).strip()
            if body and not dry_run and (declared or written_by_hand(body)):
                refreshed += _refresh(con, label, body)
            continue
        raw = doc.read_text(encoding="utf-8", errors="replace")
        text = strip_frontmatter(raw).strip()
        if not text:
            continue
        # Who this document belongs to. An explicit frontmatter declaration
        # wins; otherwise a doc with no timestamp heading was placed here by
        # a person rather than appended by the research loop. Everything else
        # is the loop's own output coming back around, which is what `weaver`
        # now means and why provenance classifies it as generated.
        source = declared_source(raw) or (
            "hand_placed" if written_by_hand(text) else "weaver")
        # Keep only what the graph does not already have. The goal loop writes
        # every research synthesis three times — knowledge_base, the .md file,
        # and the graph as `autonomous` — and the Weaver then read the .md
        # copy back in under a source name that looked like an outside ingest.
        # All 233 weaver nodes in the live graph on 2026-09-09 were re-imports
        # of content already stored. Filtering per entry rather than per
        # document is what keeps a doc that holds one new note beside three
        # old ones: the new note is woven, the three are not.
        entries = split_entries(text)
        fresh = []
        for entry in entries:
            fp = fingerprint(entry)
            if fp in known:
                entries_dropped += 1
                continue
            known.add(fp)          # and not twice within one run either
            fresh.append(entry)
        if not fresh:
            skipped_duplicate += 1
            continue
        text = "\n\n".join(fresh)
        domain = classify_domain(doc.stem, text)
        weight = max(0.6, min(2.0, len(text) / 4000))
        woven.append({"label": label, "domain": domain, "text": text,
                      "weight": round(weight, 2), "source": source})

    summary = {
        "documents": len(docs), "woven": len(woven), "skipped": skipped,
        "skipped_duplicate": skipped_duplicate,
        "entries_dropped": entries_dropped,
        "reclassified": reclassified,
        "refreshed": refreshed,
        "edges_added": 0, "edges_strengthened": 0,
        "domains": dict(Counter(d["domain"] for d in woven)),
        "sample": [(d["domain"], d["label"], d["weight"]) for d in woven[:15]],
    }

    if dry_run or not woven:
        # A run that only reclassified still has a transaction to commit —
        # this is the early return, and it used to close the connection and
        # throw the update away.
        if reclassified or refreshed:
            con.commit()
        con.close()
        return summary

    now = datetime.now().isoformat()
    for d in woven:
        # `weaver` is GENERATED provenance, not external. This directory is
        # written by the goal loop with Nova's own research synthesis — every
        # one of the 233 weaver nodes in the live graph on 2026-09-09 was a
        # re-import of content already stored under `autonomous`. Reading her
        # own output back in under a source name that looks like an ingest is
        # how the graph came to appear corroborated by itself.
        prov = provenance.classify(d["source"])
        cur = con.execute(
            "INSERT INTO knowledge_nodes "
            "(domain, label, content, source, weight, created, "
            " provenance, confidence, validated, validation_method) "
            "VALUES (?,?,?,?,?,?,?,?,0,'')",
            (d["domain"], d["label"], d["text"], d["source"], d["weight"], now,
             prov, provenance.confidence_for(prov)))
        d["id"] = cur.lastrowid
    con.commit()

    # Weave edges across ALL nodes so new docs connect to old ones
    rows = con.execute("SELECT id, label, content FROM knowledge_nodes").fetchall()
    vocab = {r[0]: significant_words(r[2]) for r in rows}
    ids = [r[0] for r in rows]

    candidates = []
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            va, vb = vocab[a], vocab[b]
            if not va or not vb:
                continue
            sim = len(va & vb) / len(va | vb)
            if sim >= min_similarity:
                candidates.append((sim, a, b))
    # New docs first, whatever their similarity. max_edges_per_node is a
    # per-RUN budget shared with the re-strengthening of existing pairs, so
    # sorting purely by similarity can spend it before the new document's turn
    # comes — and the new document is the reason the run happened.
    # Note this does NOT rescue a doc whose best similarity is below
    # min_similarity: such a pair is never a candidate at all. Hand-written
    # documents routinely land there (0.18 wants ~18 shared words out of 60,
    # and this corpus's threshold was tuned on machine-written research prose
    # that overlaps heavily with itself). Those arrive as orphans, and the
    # daemon's weave_orphans pass — term overlap, no threshold — is what
    # connects them.
    new_ids = {d["id"] for d in woven}
    candidates.sort(key=lambda c: (c[1] in new_ids or c[2] in new_ids, c[0]),
                    reverse=True)

    edge_count = Counter()
    for sim, a, b in candidates:
        if edge_count[a] >= max_edges_per_node or edge_count[b] >= max_edges_per_node:
            continue
        strength = round(min(0.9, sim * 2.5), 2)
        already = con.execute(
            "SELECT 1 FROM knowledge_edges WHERE from_id=? AND to_id=?",
            (a, b)).fetchone()
        con.execute(
            """INSERT INTO knowledge_edges (from_id, to_id, strength, resonance_score, created)
               VALUES (?,?,?,?,?)
               ON CONFLICT(from_id, to_id) DO UPDATE SET
                   strength        = MAX(strength, excluded.strength),
                   resonance_score = (resonance_score + excluded.resonance_score) / 2""",
            (a, b, strength, 0.5, now))
        edge_count[a] += 1
        edge_count[b] += 1
        if already:
            summary["edges_strengthened"] += 1
        else:
            summary["edges_added"] += 1
    con.commit()

    summary["total_nodes"] = con.execute("SELECT COUNT(*) FROM knowledge_nodes").fetchone()[0]
    summary["total_edges"] = con.execute("SELECT COUNT(*) FROM knowledge_edges").fetchone()[0]
    con.close()
    return summary


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--min-similarity", type=float, default=0.18,
                    help="jaccard threshold for weaving an edge")
    ap.add_argument("--max-edges-per-node", type=int, default=3)
    args = ap.parse_args()

    s = weave(min_similarity=args.min_similarity,
              max_edges_per_node=args.max_edges_per_node, dry_run=args.dry_run)
    print(f"{s['documents']} documents: {s['woven']} to weave, "
          f"{s['skipped']} already woven, "
          f"{s['skipped_duplicate']} already in the graph "
          f"({s['entries_dropped']} duplicate entries dropped)")
    if s["reclassified"] or s["refreshed"]:
        print(f"  {s['reclassified']} reclassified, {s['refreshed']} refreshed "
              f"from their source documents")
    for dom, count in sorted(s["domains"].items(), key=lambda kv: -kv[1]):
        print(f"  {dom}: {count}")
    if args.dry_run:
        for dom, label, w in s["sample"]:
            print(f"  [{dom}] {label} (weight {w})")
    elif s["woven"]:
        print(f"woven: {s['woven']} nodes, {s['edges_added']} new light-threads "
              f"({s['edges_strengthened']} strengthened) "
              f"(graph now {s['total_nodes']} nodes, {s['total_edges']} edges)")


if __name__ == "__main__":
    main()
