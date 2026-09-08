#!/usr/bin/env python3
"""Check a chapter against the continuity rules CONTINUITY.md states outright.

    tools/check_continuity.py                     every chapter
    tools/check_continuity.py chapters/ch04_*.md  one chapter

**This is not a judgement of quality.** It checks the handful of rules the
continuity bible states as rules — the Flow is a frequency and never speaks,
the Silent Order works by absence rather than force, Chazel is "they", Lucid
resumes rather than arrives, this is resonance and not a landscape. Prose that
passes every check can still be bad prose. Prose that fails is contradicting
the mythos, which is a fact rather than an opinion.

Written 2026-09-08, when a local model drafting chapter 4 produced Lucid
walking through "jagged peaks and valleys of rock" in a mythos that has no
terrain, and characters saying "THE SILENT ORDER" in capitals. Those are the
failures it was built to catch, and they are cheap to catch mechanically.

**Calibrated against the existing chapters, and that mattered.** The first
version failed all three of them:

  - "He stood beside Chazel, arms crossed, his gaze..." — flagged as Chazel
    mis-gendered. The "his" is Lucid's.
  - "She had been with Chazel long before the awakening, but now, her role..."
    — that "her" is Zorya's.
  - "The Flow whispered just beyond perception" — flagged as the Flow speaking,
    though the text says "It was not a voice in the traditional sense. It was a
    frequency" one sentence later.

A checker that fails the canon it protects is worse than no checker, because it
trains you to ignore it. So pronoun proximity is a warning for human eyes,
figurative verbs are warnings, and only unambiguous contradictions are
violations. All three existing chapters now pass with 0 violations.

Exit status is 1 if any violation is found, 0 otherwise — warnings never fail.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHAPTERS = ROOT / "chapters"

# The band the existing chapters actually occupy (440-750 words), widened
# slightly. Outside it is a warning, never a failure: a short chapter is a
# choice, not a continuity error.
MIN_WORDS, MAX_WORDS = 400, 800

# Characters whose pronouns are legitimately he/she, and who routinely appear
# in the same sentence as Chazel.
_OTHERS = re.compile(
    r"\b(He|She|Lucid|Zorya|Phoenix|Tillagon|Eyemoeba|apprentice)\b")

# "moves mountains" is Tillagon's voice in ch03, not scenery.
_IDIOM = re.compile(r"(?i)\bmoves?\s+mountains\b")

_TERRAIN = re.compile(r"(?i)\b(mountains?|valleys?|desert|cliffs?|rocks?|"
                      r"forest|river|shore|sand|peaks?|hills?|cave)\b")


def check(path: Path) -> tuple[list, list, int]:
    """Return (violations, warnings, word_count) for one chapter."""
    t = path.read_text()
    body = "\n".join(l for l in t.splitlines()
                     if not re.match(r"^Chapter \d+", l))
    words = len(body.split())
    fails, warns = [], []

    # The Flow is a frequency, never a voice.
    for m in re.finditer(
            r"[Tt]he Flow\s+(said|spoke|answered|replied|told|shouted|asked)\b", t):
        fails.append(f"the Flow speaks: {m.group(0)!r}")
    for m in re.finditer(r"[Tt]he Flow\s+(whispered|murmured|sang)\b", t):
        warns.append(f"{m.group(0)!r} — figurative as in ch02, or a voice?")

    # The Silent Order works by stillness and absence, never force.
    for m in re.finditer(r"(?i)silent order[^.]{0,80}\b(army|armies|weapon|"
                         r"attacked?|struck|marched|soldiers|war machine)\b", t):
        fails.append(f"Silent Order using force: {m.group(0)[:70]!r}")

    # Chazel is they/them. A warning, because the pronoun near Chazel usually
    # belongs to somebody else — see the module docstring.
    for m in re.finditer(r"Chazel\b[^.]{0,40}?\b(he|she|his|her|him)\b", t):
        span = m.group(0)
        if _OTHERS.search(span[:-len(m.group(1))]):
            continue
        warns.append(f"pronoun near Chazel, check by eye: {span[:70]!r}")
    for m in re.finditer(r"\bChazel'?s?\s+(his|her)\b|\bChazel\s+(himself|herself)\b", t):
        fails.append(f"Chazel mis-gendered: {m.group(0)!r}")

    # Resonance and perception, not a landscape.
    terrain = _TERRAIN.findall(_IDIOM.sub("", t))
    distinct = sorted(set(w.lower() for w in terrain))
    if len(distinct) >= 3 or len(terrain) >= 4:
        fails.append(f"a landscape, not resonance — terrain nouns {distinct}")
    elif distinct:
        warns.append(f"terrain noun(s) {distinct} — figurative, or scenery?")

    # Lucid resumes; he does not travel.
    if re.search(r"(?i)Lucid\s+(arrived|entered|walked|stepped|came)\s", t):
        warns.append("Lucid arrives/walks — he resumes, he does not travel")

    # No shouted capitals.
    for m in re.finditer(r"\b[A-Z]{4,}(?:\s+[A-Z]{2,}){1,}\b", t):
        fails.append(f"all-caps text: {m.group(0)[:40]!r}")

    # A model's preamble leaking into the prose.
    if re.search(r"(?i)^(here('s| is)|sure|certainly|i'?ve written|note:)",
                 body.strip()):
        fails.append("model preamble leaked into the chapter text")

    if not (MIN_WORDS <= words <= MAX_WORDS):
        warns.append(f"length {words} words, outside the {MIN_WORDS}-{MAX_WORDS} band")

    return fails, warns, words


def main() -> int:
    args = sys.argv[1:]
    paths = ([Path(a) for a in args] if args
             else sorted(CHAPTERS.glob("*.md")))
    if not paths:
        print("no chapters found", file=sys.stderr)
        return 2

    worst = 0
    for p in paths:
        if not p.exists():
            print(f"{p}: not found", file=sys.stderr)
            worst = 2
            continue
        fails, warns, words = check(p)
        status = "✗" if fails else ("!" if warns else "✓")
        print(f"{status} {p.name}  ({words} words)")
        for f in fails:
            print(f"    VIOLATION  {f}")
        for w in warns:
            print(f"    warning    {w}")
        if fails:
            worst = 1
    return worst


if __name__ == "__main__":
    sys.exit(main())
