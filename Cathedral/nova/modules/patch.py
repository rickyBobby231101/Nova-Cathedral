#!/usr/bin/env python3
"""
The patch type — what a self-edit is allowed to be.

Until now the self-edit loop asked a model to "write the complete improved
file" and then wrote whatever came back, once it had cleared two heuristics:
at least 100 characters, and at least half the original line count. Both are
guesses about a blob of prose. Neither can tell a targeted fix from a
rewrite, which means `blueprint/04` 's rule — *no chaos rewrites; targeted,
controlled changes only* — was a sentence in a prompt asking the model to
police itself, and a 3B model on a CPU is the worst possible referee for it.

So the loop no longer accepts prose. It accepts one object:

    {"edits": [{"find": "<exact text in the file>",
                "replace": "<what it becomes>",
                "why": "<one line>"}]}

Everything that used to be a hope is now a check that either passes or
raises. `find` must appear in the source **exactly once** — an anchor that
matches twice is ambiguous and an anchor that matches zero times means the
model invented the code it claimed to be editing, which is the single most
common failure of a small model asked to edit something it half-remembers.
Both are caught here, before any file is touched.

What this buys, concretely:

  - **Truncation becomes impossible.** The old failure mode was a model that
    stopped generating halfway and handed back a file ending mid-function;
    the 50%-line heuristic existed to catch it and could not catch a stop at
    60%. An anchored replacement cannot truncate a file, because the parts
    it does not name are not rewritten — they are never in play.
  - **Silent deletion becomes visible.** Dropping a method used to look like
    a shorter file. Now it has to be an edit that names the method in `find`
    and omits it from `replace`, which `describe()` renders as a diff and
    MAX_SHRINK caps.
  - **A malformed edit dies at parse time**, with a reason the Observer can
    read, rather than reaching write_source and depending on the syntax
    check to be the last line of defence. The syntax check stays — this is a
    layer in front of it, not a replacement for it.

Deliberately pure and stdlib-only: no I/O, no model calls, no daemon state.
The daemon reads the file and writes the result; everything between is a
function from values to values, which is what makes the rules testable
without standing up a model that may or may not cooperate on any given run.

**This module is inside the trust boundary** (`_SELF_EDIT_PROTECTED`). It
constrains the loop, so the loop must not be able to edit it — a validator
the thing it validates can rewrite is decoration.
"""

import json
import re
from dataclasses import dataclass, field

# At most this many edits in one patch. The loop proposes one improvement at
# a time; a patch with a dozen anchors is a rewrite wearing a patch's clothes.
MAX_EDITS = 6

# No single anchor may span more than this fraction of the file. Without it,
# one edit whose `find` is the whole file is a chaos rewrite that satisfies
# every other rule here.
MAX_SPAN_FRACTION = 0.30

# ...but never a smaller budget than this, in characters (~20 lines). On a
# short file the fraction is stricter than MIN_ANCHOR — 30% of a 45-character
# module is 13 characters, so no legal anchor could also be a legal span and
# every patch to a small file was rejected as a rewrite. Found on the first
# real string, which is this project's usual way of finding things.
MIN_SPAN_CHARS = 800

# A patch may not remove more than this fraction of the file's lines. Net
# shrink, across all edits — the 50%-line heuristic this replaces was
# measuring the same danger from the wrong end.
MAX_SHRINK = 0.25

# Anchors shorter than this match too much by accident: "return" or "self."
# occurs everywhere, and uniqueness would then be luck rather than intent.
MIN_ANCHOR = 12


class PatchError(ValueError):
    """A patch that cannot be applied, with the reason the Observer will read.

    Every rejection raises this rather than returning a falsy value, because
    the caller's mistake — treating "no patch" as "no change needed" — is
    exactly how a failed self-edit used to look like a successful no-op.
    """


@dataclass(frozen=True)
class Edit:
    find: str
    replace: str
    why: str = ""


@dataclass(frozen=True)
class Patch:
    edits: tuple = field(default_factory=tuple)
    intent: str = ""

    def __len__(self) -> int:
        return len(self.edits)


def prompt_for(path: str, source: str, intent: str, max_chars: int = 8000) -> str:
    """The instruction that asks for a patch object instead of a file.

    The schema is stated twice — once as a rule, once as a worked example —
    because a small model reliably reproduces a shape it has seen and
    unreliably follows a description of one. The example is deliberately
    trivial and unrelated to any real file, so it cannot be mistaken for the
    edit being requested.
    """
    return (
        f"You are Nova, proposing one targeted change to your own source.\n\n"
        f"File: {path}\n"
        f"Intent: {intent}\n\n"
        f"Current code:\n```python\n{source[:max_chars]}\n```\n\n"
        f"Reply with ONE JSON object and nothing else. No prose, no "
        f"explanation outside the JSON, no markdown around it except a "
        f"```json fence.\n\n"
        f'{{"edits": [{{"find": "...", "replace": "...", "why": "..."}}]}}\n\n'
        f"Rules, all enforced — a patch that breaks one is rejected whole:\n"
        f"- `find` must be text copied EXACTLY from the code above, "
        f"character for character, including indentation.\n"
        f"- `find` must appear exactly ONCE in the file. Include enough "
        f"surrounding lines to make it unique.\n"
        f"- `find` must be at least {MIN_ANCHOR} characters.\n"
        f"- At most {MAX_EDITS} edits. Change only what the intent requires; "
        f"do not reformat, rename, or tidy anything else.\n"
        f"- Do not rewrite the file. Anything you do not name in an edit "
        f"stays exactly as it is.\n"
        f"- `why` is one short line saying what the edit fixes.\n\n"
        f"Example of the shape (not the change you are making):\n"
        f'```json\n'
        f'{{"edits": [{{"find": "    timeout = 30\\n    retries = 1",\n'
        f'              "replace": "    timeout = 60\\n    retries = 3",\n'
        f'              "why": "the measured p99 is 45s, so 30 always failed"}}]}}\n'
        f'```\n'
    )


def _json_blob(text: str) -> str:
    """Pull the JSON object out of whatever the model wrapped it in.

    Fenced first, because that is what the prompt asks for. The bare-brace
    fallback exists because models that ignore the fence still usually emit
    valid JSON, and rejecting those would throw away a good patch over
    punctuation. Anything else is a parse failure, which is a real answer.
    """
    for fence in (r"```json\s*\n(.*?)```", r"```\s*\n(.*?)```"):
        m = re.search(fence, text, re.DOTALL)
        if m and m.group(1).strip():
            return m.group(1).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        return text[start:end + 1]
    raise PatchError("no JSON object in the response — the model answered in prose")


def parse(text: str, intent: str = "") -> Patch:
    """Read a model's reply as a Patch, or raise PatchError saying why not.

    Structural validation only — whether the anchors actually match is a
    question about a specific file, and belongs in apply().
    """
    blob = _json_blob(text)
    try:
        data = json.loads(blob)
    except json.JSONDecodeError as e:
        raise PatchError(f"the JSON did not parse: {e}") from None

    if not isinstance(data, dict):
        raise PatchError(f"expected a JSON object, got {type(data).__name__}")
    raw = data.get("edits")
    if raw is None:
        raise PatchError("no 'edits' key — a patch with no edits is not a patch")
    if not isinstance(raw, list) or not raw:
        raise PatchError("'edits' must be a non-empty list")
    if len(raw) > MAX_EDITS:
        raise PatchError(
            f"{len(raw)} edits, limit is {MAX_EDITS} — that many anchors is a "
            f"rewrite, not a targeted change")

    edits = []
    for i, e in enumerate(raw, 1):
        if not isinstance(e, dict):
            raise PatchError(f"edit {i} is {type(e).__name__}, not an object")
        find = e.get("find")
        repl = e.get("replace")
        if not isinstance(find, str) or not isinstance(repl, str):
            raise PatchError(f"edit {i}: 'find' and 'replace' must both be strings")
        if len(find) < MIN_ANCHOR:
            raise PatchError(
                f"edit {i}: anchor is {len(find)} chars, minimum is "
                f"{MIN_ANCHOR} — a short anchor matches by accident")
        if find == repl:
            raise PatchError(f"edit {i}: 'find' and 'replace' are identical — no-op")
        edits.append(Edit(find=find, replace=repl, why=str(e.get("why", ""))[:200]))

    return Patch(edits=tuple(edits), intent=intent)


def apply(source: str, patch: Patch) -> str:
    """Apply every edit to source, or raise PatchError and change nothing.

    All-or-nothing on purpose. A patch that applies three of five edits
    leaves the file in a state no one proposed and no one reviewed — worse
    than either the original or the intended result, and the hardest kind of
    damage to notice later.

    Anchors are located against the ORIGINAL source and applied by offset, so
    an edit cannot match text that an earlier edit in the same patch created.
    Doing it as a sequence of replacements would make the result depend on
    edit order, and a model does not order its edits meaningfully.
    """
    if not patch.edits:
        raise PatchError("empty patch")

    spans = []
    limit = max(MIN_SPAN_CHARS, int(len(source) * MAX_SPAN_FRACTION))
    for i, e in enumerate(patch.edits, 1):
        n = source.count(e.find)
        if n == 0:
            raise PatchError(
                f"edit {i}: the anchor is not in the file — the model is "
                f"editing code it invented, not code that exists")
        if n > 1:
            raise PatchError(
                f"edit {i}: the anchor appears {n} times, so which one to "
                f"change is undefined — it must be unique")
        if len(e.find) > limit:
            raise PatchError(
                f"edit {i}: the anchor spans {len(e.find)} of {len(source)} "
                f"characters, over the {limit}-character cap — replacing that "
                f"much of a file is a rewrite")
        start = source.index(e.find)
        spans.append((start, start + len(e.find), e.replace, i))

    spans.sort()
    for (a_start, a_end, _, a_i), (b_start, _, _, b_i) in zip(spans, spans[1:]):
        if b_start < a_end:
            raise PatchError(
                f"edits {a_i} and {b_i} overlap — the same lines cannot be "
                f"claimed by two edits")

    out, cursor = [], 0
    for start, end, repl, _ in spans:
        out.append(source[cursor:start])
        out.append(repl)
        cursor = end
    out.append(source[cursor:])
    result = "".join(out)

    before, after = len(source.splitlines()), len(result.splitlines())
    if before > 20 and after < before * (1 - MAX_SHRINK):
        raise PatchError(
            f"the patch removes {before - after} of {before} lines, over the "
            f"{MAX_SHRINK:.0%} cap — a change that deletes that much is a "
            f"deletion, and has to be asked for as one")
    return result


def describe(patch: Patch) -> str:
    """The patch as something a human reads before ruling on it.

    The Observer sees proposals in the GUI and in `improvements`; a JSON blob
    with escaped newlines is not reviewable, so this renders each edit as the
    lines it removes and adds. Nothing here is used to decide anything — it
    exists so a decision can be made by a person.
    """
    out = []
    for i, e in enumerate(patch.edits, 1):
        out.append(f"── edit {i}" + (f" — {e.why}" if e.why else ""))
        out.extend(f"  - {ln}" for ln in e.find.splitlines())
        out.extend(f"  + {ln}" for ln in e.replace.splitlines())
    return "\n".join(out)
