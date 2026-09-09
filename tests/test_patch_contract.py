"""
Contract tests for the patch type — what a self-edit is allowed to be.

Before 2026-09-09 the self-edit loop asked for "the complete improved file"
and wrote whatever came back once it cleared two heuristics: at least 100
characters, and at least half the original line count. Every failure this
file pins was reachable under that arrangement, and two of them actually
happened — see _SELF_EDIT_PROTECTED's note on oracle_module.py, where the
loop deleted Oracle.divine() and nothing objected because a shorter file is
not a syntax error.

These are the rules, not the model's cooperation. A 3B model on a CPU is the
worst possible referee for "no chaos rewrites", so the rule stopped being a
line in a prompt and became a check that raises.
"""
import sys
from pathlib import Path

import pytest

REPO_ROOT   = Path(__file__).resolve().parent.parent
MODULES_DIR = REPO_ROOT / "Cathedral" / "nova" / "modules"
if str(MODULES_DIR) not in sys.path:
    sys.path.insert(0, str(MODULES_DIR))

import patch


SOURCE = '''"""A small module."""
import time


class Worker:
    def __init__(self):
        self.timeout = 30
        self.retries = 1

    def run(self, job):
        """Do the work."""
        for attempt in range(self.retries):
            try:
                return job()
            except Exception:
                time.sleep(1)
        return None

    def describe(self):
        return f"Worker(timeout={self.timeout})"
'''


def _p(edits_json: str) -> patch.Patch:
    return patch.parse('```json\n{"edits": ' + edits_json + '}\n```')


class TestParse:
    """Structure — what the model sent, before any file is involved."""

    def test_a_fenced_patch_parses(self):
        p = _p('[{"find": "self.timeout = 30", "replace": "self.timeout = 60", "why": "measured"}]')
        assert len(p) == 1 and p.edits[0].why == "measured"

    def test_an_unfenced_patch_still_parses(self):
        # Models that ignore the fence usually still emit valid JSON, and
        # rejecting those would throw away a good patch over punctuation.
        p = patch.parse('Sure! {"edits": [{"find": "self.retries = 1", "replace": "self.retries = 3"}]}')
        assert len(p) == 1

    def test_prose_is_rejected_not_guessed_at(self):
        with pytest.raises(patch.PatchError, match="prose"):
            patch.parse("I would suggest raising the timeout to 60 seconds.")

    def test_a_whole_file_reply_is_rejected(self):
        # The old format, sent to the new parser: this is what every model
        # that has not read the prompt carefully will send.
        with pytest.raises(patch.PatchError):
            patch.parse("```python\n" + SOURCE + "```")

    def test_broken_json_says_so(self):
        with pytest.raises(patch.PatchError, match="did not parse"):
            patch.parse('{"edits": [{"find": "abc",}]}')

    def test_missing_edits_key(self):
        with pytest.raises(patch.PatchError, match="no 'edits' key"):
            patch.parse('{"changes": []}')

    def test_empty_edit_list(self):
        with pytest.raises(patch.PatchError, match="non-empty"):
            patch.parse('{"edits": []}')

    def test_too_many_edits_is_a_rewrite(self):
        many = ",".join(
            f'{{"find": "anchor number {i} here", "replace": "x{i} replacement text"}}'
            for i in range(patch.MAX_EDITS + 1))
        with pytest.raises(patch.PatchError, match="rewrite"):
            _p(f"[{many}]")

    def test_a_short_anchor_is_refused(self):
        with pytest.raises(patch.PatchError, match="minimum"):
            _p('[{"find": "return", "replace": "return 1"}]')

    def test_a_noop_edit_is_refused(self):
        with pytest.raises(patch.PatchError, match="no-op"):
            _p('[{"find": "self.timeout = 30", "replace": "self.timeout = 30"}]')

    def test_non_string_fields_are_refused(self):
        with pytest.raises(patch.PatchError, match="strings"):
            _p('[{"find": "self.timeout = 30", "replace": 60}]')


class TestApply:
    """The rules that need a file to be checked against."""

    def test_a_targeted_edit_changes_only_what_it_names(self):
        out = patch.apply(SOURCE, _p(
            '[{"find": "self.timeout = 30", "replace": "self.timeout = 60"}]'))
        assert "self.timeout = 60" in out
        assert "self.retries = 1" in out
        assert out.count("def ") == SOURCE.count("def ")

    def test_an_invented_anchor_is_the_failure_this_exists_to_catch(self):
        # The most common failure of a small model asked to edit something it
        # half-remembers: it edits code that was never in the file.
        with pytest.raises(patch.PatchError, match="not in the file"):
            patch.apply(SOURCE, _p(
                '[{"find": "self.max_workers = 4", "replace": "self.max_workers = 8"}]'))

    def test_an_ambiguous_anchor_is_refused(self):
        src = "x = compute()\ny = 1\nx = compute()\n"
        with pytest.raises(patch.PatchError, match="appears 2 times"):
            patch.apply(src, _p('[{"find": "x = compute()", "replace": "x = cached()"}]'))

    def test_overlapping_edits_are_refused(self):
        with pytest.raises(patch.PatchError, match="overlap"):
            patch.apply(SOURCE, _p(
                '[{"find": "self.timeout = 30\\n        self.retries = 1",'
                '  "replace": "self.timeout = 60\\n        self.retries = 3"},'
                ' {"find": "self.retries = 1", "replace": "self.retries = 9"}]'))

    def test_edits_apply_against_the_original_not_each_other(self):
        # Applied by offset against the original source, so edit 2 cannot
        # match text edit 1 created. Sequential replacement would make the
        # result depend on an order the model did not choose meaningfully.
        out = patch.apply(SOURCE, _p(
            '[{"find": "self.timeout = 30", "replace": "self.retries = 1"},'
            ' {"find": "self.retries = 1", "replace": "self.timeout = 30"}]'))
        assert out.count("self.retries = 1") == 1
        assert out.count("self.timeout = 30") == 1

    def test_nothing_is_written_when_one_edit_fails(self):
        # All-or-nothing: a half-applied patch leaves the file in a state
        # nobody proposed and nobody reviewed.
        with pytest.raises(patch.PatchError):
            patch.apply(SOURCE, _p(
                '[{"find": "self.timeout = 30", "replace": "self.timeout = 60"},'
                ' {"find": "def nonexistent(self):", "replace": "pass"}]'))

    def test_deleting_most_of_the_file_is_refused(self):
        big = "\n".join(f"line_{i} = {i}" for i in range(100))
        anchor = "\n".join(f"line_{i} = {i}" for i in range(1, 40))
        with pytest.raises(patch.PatchError, match="deletion"):
            patch.apply(big, patch.Patch(edits=(patch.Edit(find=anchor, replace=""),)))

    def test_a_whole_file_anchor_is_a_rewrite(self):
        big = "\n".join(f"line_{i} = {i}" for i in range(400))
        with pytest.raises(patch.PatchError, match="rewrite"):
            patch.apply(big, patch.Patch(edits=(patch.Edit(find=big, replace=big + "\nx = 1"),)))

    def test_a_small_file_can_still_be_patched(self):
        # The span cap is a fraction, and on a short file a fraction is
        # stricter than MIN_ANCHOR — every patch to a small module was
        # rejected as a rewrite until the cap got a floor.
        tiny = "def f():\n    timeout = 30\n    return timeout\n"
        out = patch.apply(tiny, _p(
            '[{"find": "    timeout = 30", "replace": "    timeout = 60"}]'))
        assert "timeout = 60" in out

    def test_truncation_cannot_happen(self):
        # The failure the old 50%-line heuristic existed to catch, and could
        # not catch at 60%. An anchored edit does not put the rest of the
        # file in play at all.
        out = patch.apply(SOURCE, _p(
            '[{"find": "self.timeout = 30", "replace": "self.timeout = 60"}]'))
        assert out.endswith(SOURCE[-60:])


class TestPromptAndDescribe:
    """The two ends a person or a model actually sees."""

    def test_the_prompt_states_every_enforced_limit(self):
        text = patch.prompt_for("x.py", SOURCE, "raise the timeout")
        assert str(patch.MAX_EDITS) in text
        assert str(patch.MIN_ANCHOR) in text
        assert "exactly ONCE" in text, (
            "uniqueness is the rule models break most; asking for it is "
            "cheaper than a rejection round-trip"
        )

    def test_the_prompt_carries_the_file_and_the_intent(self):
        text = patch.prompt_for("x.py", SOURCE, "raise the timeout")
        assert "raise the timeout" in text and "class Worker" in text

    def test_the_prompt_truncates_a_large_file(self):
        text = patch.prompt_for("x.py", "z" * 20000, "something", max_chars=100)
        assert "z" * 100 in text and "z" * 101 not in text

    def test_describe_renders_a_reviewable_diff(self):
        # The Observer rules on proposals in the GUI; escaped JSON is not
        # something a person can rule on.
        out = patch.describe(_p(
            '[{"find": "self.timeout = 30", "replace": "self.timeout = 60", "why": "45s p99"}]'))
        assert "45s p99" in out
        assert "  - self.timeout = 30" in out
        assert "  + self.timeout = 60" in out
