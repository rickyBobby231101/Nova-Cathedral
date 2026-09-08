"""
Contract tests for crew — the lanes the non-Nova operators work in.

By 2026-09-07 four things were writing code here (Claude, Kiro, aider, the
Council seats) and only one of them could see the others. crew.py is the seam.
Its whole value is being trustworthy about two questions — *who changed what*
and *did they touch anything protected* — so these tests are mostly about the
ways those two answers can be quietly wrong.
"""
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
MODULES_DIR = REPO_ROOT / "Cathedral" / "nova" / "modules"
if str(MODULES_DIR) not in sys.path:
    sys.path.insert(0, str(MODULES_DIR))

import crew

DAEMON = REPO_ROOT / "Cathedral" / "nova" / "daemon" / "nova_cathedral_daemon.py"


def _run(cwd, *args):
    subprocess.run(args, cwd=cwd, check=True,
                   capture_output=True, text=True, timeout=60)


@pytest.fixture
def repo(tmp_path):
    """A real git repo with a lane that branched before main moved on.

    Built rather than mocked, because the bug these tests exist for was in
    what git actually reports, not in how it was called.
    """
    r = tmp_path / "origin"
    r.mkdir()
    _run(r, "git", "init", "-q", "-b", "main")
    _run(r, "git", "config", "user.email", "t@t")
    _run(r, "git", "config", "user.name", "t")
    (r / "shared.py").write_text("x = 1\n")
    _run(r, "git", "add", "-A")
    _run(r, "git", "commit", "-qm", "init")
    return r


class TestParsingWorktreeList:
    """Pure parsing — no repo needed, so the shape is pinned cheaply."""

    PORCELAIN = (
        "worktree /home/d/Nova-Cathedral\n"
        "HEAD abc123\n"
        "branch refs/heads/main\n"
        "\n"
        "worktree /home/d/kiro-work\n"
        "HEAD def456\n"
        "branch refs/heads/kiro/architecture-audit\n"
        "\n"
        "worktree /home/d/detached-one\n"
        "HEAD 999aaa\n"
        "detached\n"
    )

    def test_finds_every_worktree(self):
        assert len(crew.parse_worktree_list(self.PORCELAIN)) == 3

    def test_only_the_first_is_the_live_tree(self):
        lanes = crew.parse_worktree_list(self.PORCELAIN)
        assert lanes[0].is_primary, "the live tree must be identifiable"
        assert not any(l.is_primary for l in lanes[1:]), (
            "two trees claiming to be primary is how an operator edits the "
            "tree the daemon is running from"
        )

    def test_branch_refs_are_shortened(self):
        lanes = crew.parse_worktree_list(self.PORCELAIN)
        assert lanes[1].branch == "kiro/architecture-audit"

    def test_detached_heads_survive_parsing(self):
        lanes = crew.parse_worktree_list(self.PORCELAIN)
        assert lanes[2].detached and lanes[2].branch == ""

    def test_empty_input_is_not_a_crash(self):
        assert crew.parse_worktree_list("") == []


class TestTheProtectedSet:
    """crew must read the daemon's real list, not a copy of it."""

    def test_it_reads_the_live_daemon(self):
        names = crew.protected_names(DAEMON)
        assert names, "the protected set came back empty — parsing broke"
        assert "nova_cathedral_daemon.py" in names
        assert "echo.py" in names, (
            "echo.py was added to the trust boundary on 2026-09-06; if it is "
            "missing here, crew is reading a stale or wrong list"
        )

    def test_it_is_parsed_not_duplicated(self):
        """The list lives in one place. A name added to the daemon's dict must
        appear here with no second edit — the drift that let echo's prompt
        fingerprint go stale is the failure being designed out."""
        src = DAEMON.read_text()
        for name in crew.protected_names(DAEMON):
            assert f'"{name}"' in src

    def test_a_missing_or_broken_daemon_returns_empty_not_an_exception(self, tmp_path):
        assert crew.protected_names(tmp_path / "nope.py") == set()
        bad = tmp_path / "bad.py"
        bad.write_text("def (((")
        assert crew.protected_names(bad) == set()

    def test_matching_is_by_basename(self):
        """The daemon guards on Path(path).name, so crew must too — matching
        full paths would miss the same file reached by another route, which is
        exactly how a guard stops guarding."""
        touched = crew.protected_touched(
            ["Cathedral/nova/modules/echo.py", "docs/notes.md"], {"echo.py"})
        assert touched == ["Cathedral/nova/modules/echo.py"]

    def test_an_unprotected_change_flags_nothing(self):
        assert crew.protected_touched(["README.md"], {"echo.py"}) == []


class TestWhatALaneChanged:
    """The question crew exists to answer, and the way it was wrong."""

    def test_a_lane_reports_only_its_own_work(self, repo):
        """Regression, 2026-09-07. lane_diff diffed straight against `main`,
        so once main moved ahead, work committed to main *after* the lane
        branched was reported as though the lane had deleted it. Found the
        first time it ran against Kiro's real lane: it listed the prompt-split
        commits — three files the lane had never touched — as its changes.

        The lane below branches, main then gains a file, and the lane's diff
        must still be exactly the one file the lane wrote."""
        lane_path = repo.parent / "lane"
        _run(repo, "git", "worktree", "add", "-q", "-b", "crew/x", str(lane_path), "main")

        # main moves on, after the lane branched
        (repo / "added_to_main_later.py").write_text("y = 2\n")
        _run(repo, "git", "add", "-A")
        _run(repo, "git", "commit", "-qm", "main moves on")

        (lane_path / "lane_work.py").write_text("z = 3\n")

        lane = next(l for l in crew.lanes(repo) if l.name == "lane")
        d = crew.lane_diff(lane, base="main")

        assert d.files == ["lane_work.py"], (
            f"lane reported {d.files} — main's later commits are leaking into "
            f"the lane's diff, reversed"
        )
        assert "added_to_main_later" not in d.patch

    def test_uncommitted_work_is_included(self, repo):
        """An operator mid-task has the interesting changes in the working
        tree; a review that ignored them would review the wrong thing."""
        lane_path = repo.parent / "lane2"
        _run(repo, "git", "worktree", "add", "-q", "-b", "crew/y", str(lane_path), "main")
        (lane_path / "wip.py").write_text("w = 1\n")
        _run(lane_path, "git", "add", "-A")

        lane = next(l for l in crew.lanes(repo) if l.name == "lane2")
        assert "wip.py" in crew.lane_diff(lane, base="main").files

    def test_an_untouched_lane_is_empty(self, repo):
        lane_path = repo.parent / "lane3"
        _run(repo, "git", "worktree", "add", "-q", "-b", "crew/z", str(lane_path), "main")
        lane = next(l for l in crew.lanes(repo) if l.name == "lane3")
        assert crew.lane_diff(lane, base="main").empty

    def test_an_oversized_diff_is_truncated_and_says_so(self, repo):
        lane_path = repo.parent / "lane4"
        _run(repo, "git", "worktree", "add", "-q", "-b", "crew/big", str(lane_path), "main")
        (lane_path / "big.py").write_text("\n".join(f"v{i} = {i}" for i in range(5000)))
        lane = next(l for l in crew.lanes(repo) if l.name == "lane4")
        d = crew.lane_diff(lane, base="main", max_chars=500)
        assert d.truncated and len(d.patch) < 2000
        assert "truncated" in d.patch


class TestTheReviewBrief:
    """One bounded question for one seat — the Gemini quota is 20/day."""

    def _diff(self, **kw):
        base = dict(lane="x", base="main", files=["a.py"], patch="--- a\n+++ b\n")
        base.update(kw)
        return crew.LaneDiff(**base)

    def test_protected_files_come_first(self):
        """A reviewer that skims must still have seen the thing that most
        needs a human."""
        out = crew.review_brief(self._diff(protected=["Cathedral/nova/modules/echo.py"]))
        head = out[:out.index("Answer these")]
        assert "PROTECTED" in head
        assert "echo.py" in head

    def test_no_protected_files_means_no_warning(self):
        assert "PROTECTED" not in crew.review_brief(self._diff())

    def test_the_seat_is_told_it_does_not_approve(self):
        """The Council advises; the Observer decides. A review that reads as
        an approval is the thing this project has repeatedly refused to build."""
        out = crew.review_brief(self._diff())
        assert "Do not approve" in out
        assert "The Observer decides" in out

    def test_truncation_is_disclosed_to_the_reviewer(self):
        out = crew.review_brief(self._diff(truncated=True))
        assert "truncated" in out and "rather than guessing" in out

    def test_an_empty_lane_still_produces_a_sane_brief(self):
        out = crew.review_brief(self._diff(files=[], patch=""))
        assert "no changes" in out


class TestOpeningALane:
    def test_it_creates_a_worktree_on_its_own_branch(self, repo):
        r = crew.open_lane(repo, "aider", root=repo.parent / "lanes")
        assert r.get("created") and r["branch"] == "crew/aider"
        assert Path(r["path"]).is_dir()

    def test_running_it_twice_returns_the_same_lane(self, repo):
        root = repo.parent / "lanes2"
        first = crew.open_lane(repo, "dup", root=root)
        second = crew.open_lane(repo, "dup", root=root)
        assert second["created"] is False
        assert second["path"] == first["path"], "a second run made a second copy"

    def test_the_live_tree_is_never_switched(self, repo):
        before = subprocess.run(["git", "-C", str(repo), "rev-parse", "--abbrev-ref", "HEAD"],
                                capture_output=True, text=True).stdout.strip()
        crew.open_lane(repo, "safe", root=repo.parent / "lanes3")
        after = subprocess.run(["git", "-C", str(repo), "rev-parse", "--abbrev-ref", "HEAD"],
                               capture_output=True, text=True).stdout.strip()
        assert before == after == "main"

    @pytest.mark.parametrize("bad", ["../escape", "/etc", "...", "   "])
    def test_names_that_would_escape_the_lane_root_are_refused(self, repo, bad):
        r = crew.open_lane(repo, bad, root=repo.parent / "lanes4")
        if "error" not in r:
            assert Path(r["path"]).parent == repo.parent / "lanes4"


class TestItNeverMerges:
    """The boundary this module shares with the playground and the daemon."""

    def test_no_function_here_merges_pushes_or_resets(self):
        src = (MODULES_DIR / "crew.py").read_text()
        for forbidden in ('"merge"', '"push"', '"reset"', '"rebase"',
                          '"checkout"', '"cherry-pick"'):
            assert forbidden not in src, (
                f"crew.py runs git {forbidden} — lanes are reviewed by the "
                f"Observer and merged by hand; that is the whole boundary"
            )

    def test_merge_base_is_read_only(self):
        """merge-base is the one 'merge' word allowed: it only reports where
        two commits diverged and changes nothing."""
        src = (MODULES_DIR / "crew.py").read_text()
        assert '"merge-base"' in src
