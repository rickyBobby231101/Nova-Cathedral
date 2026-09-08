"""
crew — lanes for the operators who are not Nova.

By 2026-09-07 there were four things writing code in this project: Claude in
the live tree, Kiro in `~/kiro-work`, aider driving a local Llama, and the
Council seats writing into `~/nova_playground/`. Three of those were invisible
to each other. The playground is sealed by design — nothing there reaches git —
and the worktrees were set up one at a time by hand, so there was no single
place that answered "who is working on what, and what have they changed?"

This module is that place. It does not introduce a new convention: it reads
`git worktree list` and reports the lanes that actually exist, whoever made
them and wherever they live. A lane discovered at `~/kiro-work` is as real as
one this module created.

Three properties, held deliberately:

**Nothing merges itself.** Every function here reads, or creates an isolated
worktree. None of them merge, rebase, push, or write to the primary tree. The
Observer merges. That is the same boundary `nova build` holds for the
playground and `_SELF_EDIT_PROTECTED` holds for the daemon — this is the third
place it shows up, because it is the same rule.

**One request, not an agent loop.** `review_brief` composes a single prompt for
a single seat. The Gemini free tier is 20 requests/day *per model*, so an
agentic loop turned loose on a repo spends the day's budget on one task; that
was measured on 2026-09-06. A reviewer you ask one bounded question is a seat
that still answers tomorrow.

**Protected files are flagged, not blocked.** A lane is a branch; a human reads
it before it lands. But a diff touching the daemon or the trust boundary should
never be reviewed casually, so `protected_touched` surfaces those by name and
`review_brief` puts them at the top of the prompt where they cannot be skimmed
past.
"""
from __future__ import annotations

import ast
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

# Where lanes this module creates are rooted. Lanes made elsewhere are still
# discovered — this is a default, not a requirement.
LANES_ROOT = Path.home() / "nova-crew"

BRANCH_PREFIX = "crew/"

# A diff larger than this is truncated before it reaches a model. Gemini's
# free-tier request is precious (20/day) and a local 3b model's context is
# small enough that an oversized diff silently pushes the actual question out
# of the window — the failure looks like a vague review, not an error.
MAX_DIFF_CHARS = 24_000


@dataclass
class Lane:
    """One worktree: who is working, where, and on what branch."""
    name: str
    path: Path
    branch: str
    is_primary: bool = False
    dirty: bool = False
    ahead: int = 0
    last_commit: str = ""
    detached: bool = False

    @property
    def label(self) -> str:
        return f"{self.name} ({self.branch})" if self.branch else self.name


# ── git plumbing ─────────────────────────────────────────────────────────────

def _git(repo: Path, *args: str, timeout: float = 30.0) -> str:
    """Run one git command and return stdout, or "" on any failure.

    Deliberately quiet. Every caller here is building a status report, and a
    lane whose branch was deleted out from under it should render as a lane
    with a blank field — not abort the listing for the other lanes. That is
    the same "a dead seat costs one seat" rule nova_cli applies to providers.
    """
    return _git_ok(repo, *args, timeout=timeout, ok=(0,))


def _git_ok(repo: Path, *args: str, timeout: float = 30.0,
            ok: tuple = (0,)) -> str:
    """As _git, but for commands whose success is not exit 0.

    `git diff --no-index` exits 1 when the files differ — which is the case we
    always want the output of. Treating that as failure is how untracked files
    became invisible; see untracked_patch().
    """
    try:
        p = subprocess.run(("git", "-C", str(repo)) + args,
                           capture_output=True, text=True, timeout=timeout)
        return p.stdout.strip() if p.returncode in ok else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def parse_worktree_list(porcelain: str) -> list[Lane]:
    """Parse `git worktree list --porcelain` into lanes.

    Pure, so the parsing is testable without a repo. The porcelain format is
    blank-line separated records of "worktree <path>" / "HEAD <sha>" /
    "branch refs/heads/<name>" or "detached".

    The first record is always the primary worktree; it is marked rather than
    dropped, because "which one is the live tree" is exactly the thing a
    multi-operator setup must not get wrong.
    """
    lanes: list[Lane] = []
    cur: dict = {}

    def flush():
        if not cur.get("worktree"):
            return
        path = Path(cur["worktree"])
        branch = cur.get("branch", "")
        if branch.startswith("refs/heads/"):
            branch = branch[len("refs/heads/"):]
        lanes.append(Lane(
            name=path.name,
            path=path,
            branch=branch,
            detached="detached" in cur,
            is_primary=not lanes,          # first record is the primary tree
        ))

    for line in porcelain.splitlines():
        if not line.strip():
            flush()
            cur = {}
            continue
        key, _, val = line.partition(" ")
        cur[key] = val
    flush()
    return lanes


def lanes(repo: Path) -> list[Lane]:
    """Every worktree of `repo`, with live state filled in."""
    out = _git(repo, "worktree", "list", "--porcelain")
    found = parse_worktree_list(out)
    for lane in found:
        if not lane.path.exists():
            continue
        lane.dirty = bool(_git(lane.path, "status", "--porcelain"))
        lane.last_commit = _git(lane.path, "log", "-1", "--format=%h %s")
        if lane.branch and not lane.is_primary:
            counts = _git(lane.path, "rev-list", "--count", f"main..{lane.branch}")
            lane.ahead = int(counts) if counts.isdigit() else 0
    return found


def primary(repo: Path) -> Lane | None:
    for lane in lanes(repo):
        if lane.is_primary:
            return lane
    return None


# ── the protected set ────────────────────────────────────────────────────────

def protected_names(daemon_file: Path) -> set[str]:
    """The filenames `_SELF_EDIT_PROTECTED` covers, read from the daemon.

    Parsed with ast rather than imported: importing the daemon to read one
    constant pulls in the whole 6,000-line module and its asyncio setup, and a
    CLI should not pay that (or risk its import side effects) to print a
    warning. Parsed rather than duplicated, so the list cannot drift — a name
    added to the daemon's dict is covered here on the next run with no second
    edit, which is the failure mode that let echo's fingerprint go stale.
    """
    try:
        tree = ast.parse(daemon_file.read_text())
    except (OSError, SyntaxError):
        return set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign):
            continue
        targets = [t.id for t in node.targets if isinstance(t, ast.Name)]
        if "_SELF_EDIT_PROTECTED" not in targets:
            continue
        if isinstance(node.value, ast.Dict):
            return {k.value for k in node.value.keys
                    if isinstance(k, ast.Constant) and isinstance(k.value, str)}
    return set()


def protected_touched(changed: list[str], protected: set[str]) -> list[str]:
    """Which changed paths are protected files, by basename.

    Basename, because `_SELF_EDIT_PROTECTED` is keyed that way — the daemon
    checks `Path(path).name`. Matching on the full path here would silently
    miss the same file reached by a different route, which is precisely how a
    guard stops guarding.
    """
    return sorted({p for p in changed if Path(p).name in protected})


# ── diffs ────────────────────────────────────────────────────────────────────

@dataclass
class LaneDiff:
    lane: str
    base: str
    files: list[str] = field(default_factory=list)
    patch: str = ""
    truncated: bool = False
    protected: list[str] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not self.files


def merge_base(lane: Lane, base: str = "main") -> str:
    """Where this lane diverged from `base`.

    Diffing straight against `base` is wrong the moment base moves, and it
    fails in the most misleading possible direction: work committed to main
    *after* the lane branched shows up as though the lane had deleted it.
    Caught on 2026-09-07 the first time this ran against Kiro's real lane,
    which reported the prompt-split commits as its own changes, reversed.

    Falls back to the base name so a lane with no common ancestor still
    produces a diff rather than an exception.
    """
    return _git(lane.path, "merge-base", base, "HEAD") or base


def untracked(lane: Lane) -> list[str]:
    """New files the lane has written but not staged.

    `--exclude-standard` so .gitignore is respected: a lane's .venv or
    __pycache__ is not a change anyone wants reviewed.
    """
    out = _git(lane.path, "ls-files", "--others", "--exclude-standard")
    return [f for f in out.splitlines() if f.strip()]


def untracked_patch(lane: Lane, files: list[str]) -> str:
    """A diff for files git does not track yet, one at a time.

    --no-index against /dev/null renders a new file as an addition, which is
    what a reviewer needs to see. It exits 1 when the files differ, hence
    _git_ok — the whole reason that helper exists.
    """
    parts = []
    for f in files:
        d = _git_ok(lane.path, "diff", "--no-index", "--", "/dev/null", f,
                    timeout=30.0, ok=(0, 1))
        if d:
            parts.append(d)
    return "\n".join(parts)


def lane_diff(lane: Lane, base: str = "main",
              protected: set[str] | None = None,
              max_chars: int = MAX_DIFF_CHARS) -> LaneDiff:
    """What this lane changed, relative to where it left `base`.

    Includes uncommitted work: an operator mid-task has the interesting
    changes in the working tree, and a review that silently ignored them would
    be reviewing the wrong thing. Diffing from the merge-base to the working
    tree (not `base..HEAD`) covers committed and uncommitted state, and covers
    only what this lane did — see merge_base().
    """
    point = merge_base(lane, base)
    names = _git(lane.path, "diff", "--name-only", point)
    files = [f for f in names.splitlines() if f.strip()]
    patch = _git(lane.path, "diff", point, timeout=60.0)

    # Untracked files are invisible to `git diff`, and a new file is the most
    # likely thing an operator produces — aider writing a module, a seat
    # dropping a script. Without this, `nova crew diff` reported "no changes"
    # for a lane that had just written its entire deliverable. Found by the
    # contract tests on 2026-09-07, before it reached a real lane.
    #
    # Read-only on purpose: `git add -N` would make these visible to diff in
    # one step, but it writes to another operator's index while they are
    # working. Nothing here touches a lane's state.
    extra = untracked(lane)
    if extra:
        files = sorted(set(files) | set(extra))
        patch = (patch + "\n" + untracked_patch(lane, extra)).strip()
    truncated = len(patch) > max_chars
    if truncated:
        patch = patch[:max_chars] + "\n\n[... diff truncated ...]"
    return LaneDiff(
        lane=lane.name, base=base, files=files, patch=patch,
        truncated=truncated,
        protected=protected_touched(files, protected or set()),
    )


# ── the review prompt ────────────────────────────────────────────────────────

def review_brief(d: LaneDiff, task: str = "") -> str:
    """One bounded question for one seat.

    Structured the way observer.compose() is, and for the same reason: the
    model must be able to tell which part is context and which part is the
    instruction. Protected files go first — a reviewer that skims has still
    seen the thing that most needs a human.
    """
    head = [f"Review a change from the '{d.lane}' lane of the Nova Cathedral "
            f"repository, diffed against {d.base}."]

    if d.protected:
        head.append(
            "\n⚠ THIS DIFF TOUCHES PROTECTED FILES: "
            + ", ".join(d.protected)
            + "\nThese are excluded from Nova's own self-modification because "
              "edits to them have caused unrecoverable or silent failures. "
              "Say plainly whether the change to each one is justified, and "
              "what it would break if it is wrong.")

    if task:
        head.append(f"\nThe lane was working on: {task}")

    if d.truncated:
        head.append("\nNote: the diff below is truncated. Review what is "
                    "shown and say so rather than guessing at the rest.")

    head.append(
        "\nAnswer these, briefly and concretely:\n"
        "1. What does this change actually do?\n"
        "2. What could it break that a passing test suite would not catch?\n"
        "3. Is anything here wrong, unsafe, or not worth keeping?\n"
        "\nDo not rewrite the code. Do not approve it. The Observer decides "
        "what merges; you are telling him what he is looking at.\n")

    if d.empty:
        head.append("\nThe lane has no changes against " + d.base + ".")
        return "\n".join(head)

    head.append(f"\nFiles changed ({len(d.files)}): " + ", ".join(d.files))
    head.append("\n```diff\n" + d.patch + "\n```")
    return "\n".join(head)


# ── creating a lane ──────────────────────────────────────────────────────────

def open_lane(repo: Path, name: str, base: str = "main",
              root: Path | None = None) -> dict:
    """Create a worktree for `name` on branch crew/<name>.

    Creates; never switches the primary tree, never merges, never deletes.
    Reuses the worktree if it already exists, so this is safe to run twice —
    an operator re-running setup should land back in their lane, not get an
    error or a second copy of their work.
    """
    safe = "".join(c for c in name if c.isalnum() or c in "-_").strip("-_")
    if not safe:
        return {"error": f"unusable lane name: {name!r}"}

    root = root or LANES_ROOT
    path = root / safe
    branch = f"{BRANCH_PREFIX}{safe}"

    for lane in lanes(repo):
        if lane.path == path:
            return {"lane": safe, "path": str(path), "branch": lane.branch,
                    "created": False, "note": "lane already exists"}

    root.mkdir(parents=True, exist_ok=True)

    exists = _git(repo, "rev-parse", "--verify", branch)
    args = (["worktree", "add", str(path), branch] if exists
            else ["worktree", "add", "-b", branch, str(path), base])
    try:
        p = subprocess.run(("git", "-C", str(repo)) + tuple(args),
                           capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.SubprocessError) as e:
        return {"error": str(e)}
    if p.returncode != 0:
        return {"error": (p.stderr or p.stdout).strip()}

    return {"lane": safe, "path": str(path), "branch": branch,
            "created": True, "reused_branch": bool(exists)}
