"""
The self-edit loop accepts a patch object, not a file.

`_self_evolve_file` used to ask a model to "write the complete improved
file", then write whatever came back once it cleared two heuristics about a
blob of prose. These pin the enforcement site: what the model has to send,
what happens when it sends something else, and — the part that matters —
that a rejected patch leaves the file untouched instead of quietly writing
something nobody proposed.

The daemon's own record is why this is a test file and not a code comment.
oracle_module.py was self-edited 25+ times; one of those edits deleted
Oracle.divine() outright, and nothing objected, because a file that is
missing a method is not a file with a syntax error.
"""
import sys
from pathlib import Path

import pytest

REPO_ROOT   = Path(__file__).resolve().parent.parent
MODULES_DIR = REPO_ROOT / "Cathedral" / "nova" / "modules"
if str(MODULES_DIR) not in sys.path:
    sys.path.insert(0, str(MODULES_DIR))

import nova_cathedral_daemon as mod
import patch


SOURCE = '''"""A module Nova is allowed to edit."""


class Worker:
    def __init__(self):
        self.timeout = 30

    def run(self):
        return self.timeout
'''

GOOD = ('```json\n{"edits": [{"find": "self.timeout = 30", '
        '"replace": "self.timeout = 60", "why": "30 always timed out"}]}\n```')


@pytest.fixture
def evolvable(nova, monkeypatch):
    """A daemon whose reads and writes are captured instead of hitting disk."""
    written = {}
    monkeypatch.setattr(mod, "_BUILDER_AVAILABLE", True)
    monkeypatch.setattr(mod._builder, "read_source",
                        lambda path: {"content": SOURCE, "path": path})

    def _write(path, content):
        written["path"] = path
        written["content"] = content
        return {"ok": True, "path": path, "backup": "/tmp/backup.py"}

    monkeypatch.setattr(mod._builder, "write_source", _write)
    monkeypatch.setattr(mod, "_mark_pending_verify", lambda *a, **k: None)
    nova._written = written
    return nova


def _replies(*responses):
    """An _ollama_chat that returns each response in turn."""
    queue = list(responses)
    calls = []

    async def _chat(messages, **kw):
        calls.append(messages)
        return {"response": queue.pop(0)}

    _chat.calls = calls
    return _chat


class TestAcceptedPatch:

    @pytest.mark.asyncio
    async def test_a_valid_patch_is_applied_and_written(self, evolvable, monkeypatch):
        monkeypatch.setattr(evolvable, "_ollama_chat", _replies(GOOD))
        r = await evolvable._self_evolve_file("/x/worker.py", "raise the timeout")
        assert r["ok"] is True
        assert "self.timeout = 60" in evolvable._written["content"]

    @pytest.mark.asyncio
    async def test_everything_it_did_not_name_survives(self, evolvable, monkeypatch):
        monkeypatch.setattr(evolvable, "_ollama_chat", _replies(GOOD))
        await evolvable._self_evolve_file("/x/worker.py", "raise the timeout")
        out = evolvable._written["content"]
        assert "def run(self):" in out and out.startswith('"""A module')

    @pytest.mark.asyncio
    async def test_the_result_carries_a_reviewable_diff(self, evolvable, monkeypatch):
        monkeypatch.setattr(evolvable, "_ollama_chat", _replies(GOOD))
        r = await evolvable._self_evolve_file("/x/worker.py", "raise the timeout")
        assert r["edits"] == 1
        assert "30 always timed out" in r["diff"], (
            "the Observer rules on these in the GUI — a proposal she cannot "
            "read is a proposal she cannot rule on"
        )


class TestRejectedPatch:

    @pytest.mark.asyncio
    async def test_prose_is_refused_and_nothing_is_written(self, evolvable, monkeypatch):
        prose = "I'd suggest raising the timeout to 60 seconds for reliability."
        monkeypatch.setattr(evolvable, "_ollama_chat", _replies(prose, prose))
        r = await evolvable._self_evolve_file("/x/worker.py", "raise the timeout")
        assert r["rejected"] is True and r["ok"] is False
        assert not evolvable._written, "a rejected patch must not reach the file"

    @pytest.mark.asyncio
    async def test_a_whole_file_reply_is_refused(self, evolvable, monkeypatch):
        # The old format. This is what a model that skimmed the prompt sends,
        # and under the old code it was the happy path.
        whole = "```python\n" + SOURCE.replace("30", "60") + "```"
        monkeypatch.setattr(evolvable, "_ollama_chat", _replies(whole, whole))
        r = await evolvable._self_evolve_file("/x/worker.py", "raise the timeout")
        assert r["rejected"] is True
        assert not evolvable._written

    @pytest.mark.asyncio
    async def test_an_invented_anchor_is_refused(self, evolvable, monkeypatch):
        invented = ('{"edits": [{"find": "self.max_workers = 4", '
                    '"replace": "self.max_workers = 8"}]}')
        monkeypatch.setattr(evolvable, "_ollama_chat", _replies(invented, invented))
        r = await evolvable._self_evolve_file("/x/worker.py", "improve it")
        assert "not in the file" in r["error"]
        assert not evolvable._written

    @pytest.mark.asyncio
    async def test_the_rejection_reason_reaches_the_observer(self, evolvable, monkeypatch):
        prose = "no thanks"
        monkeypatch.setattr(evolvable, "_ollama_chat", _replies(prose, prose))
        await evolvable._self_evolve_file("/x/worker.py", "improve it")
        assert any("self_evolve" in e for e in evolvable._recent_errors), (
            "a failed self-edit that leaves no trace is indistinguishable "
            "from a cycle where nothing needed changing"
        )


class TestRetry:

    @pytest.mark.asyncio
    async def test_one_retry_feeds_the_rejection_reason_back(self, evolvable, monkeypatch):
        chat = _replies("here is my suggestion in prose", GOOD)
        monkeypatch.setattr(evolvable, "_ollama_chat", chat)
        r = await evolvable._self_evolve_file("/x/worker.py", "raise the timeout")
        assert r["ok"] is True, "a fixable formatting miss should be fixable"
        second = chat.calls[1]
        assert any("rejected" in m["content"] for m in second), (
            "the retry must say what was wrong — re-asking the same question "
            "gets the same answer"
        )

    @pytest.mark.asyncio
    async def test_it_stops_after_the_second_attempt(self, evolvable, monkeypatch):
        chat = _replies("prose", "still prose")
        monkeypatch.setattr(evolvable, "_ollama_chat", chat)
        r = await evolvable._self_evolve_file("/x/worker.py", "improve it")
        assert r["rejected"] is True
        assert len(chat.calls) == 2, (
            "two attempts, not a loop begging a 3B model to do something it "
            "cannot do"
        )


class TestTheValidatorIsNotOptional:

    def test_patch_is_imported_hard(self):
        """Not try/except like the optional modules.

        A self-edit loop that silently reverts to accepting free prose when
        its validator fails to import is worse than one that stops.
        """
        assert mod._patch is patch
        src = Path(mod.__file__).read_text()
        assert "import patch as _patch" in src
        assert "_PATCH_AVAILABLE" not in src, (
            "an availability flag would be a fallback path, and the fallback "
            "is the thing this replaced"
        )

    def test_the_validator_is_inside_the_trust_boundary(self):
        assert "patch.py" in mod._SELF_EDIT_PROTECTED, (
            "a validator the loop can rewrite is decoration"
        )
