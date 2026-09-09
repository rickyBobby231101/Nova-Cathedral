"""The self-edit reject list — which files the evolution loop may never rewrite.

`_SELF_EDIT_PROTECTED` had no test coverage at all before this file, despite
being the only thing standing between the autonomous `code_evolve` loop and
the daemon entrypoint it runs as.

Two of the three entries are structural (the live entrypoint, the rollback
mechanism). The third, oracle_module.py, is empirical: it is the loop's most
frequent target and its edits have repeatedly broken the `oracle` command in
ways nothing caught, because a broken plugin fails silently inside the
daemon's `except Exception: pass` instead of crashing the process the crash
guard watches.
"""
import nova_cathedral_daemon as mod

import pytest


class TestProtectedSet:
    def test_the_protected_files(self):
        """Three categories, and the third arrived last.

        **Structural** — the live entrypoint and the rollback mechanism.
        **Empirical** — oracle_module.py, the loop's most frequent target,
        whose edits broke the oracle command repeatedly and silently.
        **The trust boundary** (2026-09-07) — the guards that check the loop.
        Until then evolution_engine.py was reachable, which meant Nova could
        delete the check added the day before to stop her applying her own
        declines as edits. patch.py joined it on 2026-09-09: it defines what
        a self-edit may be, so leaving it editable would have let the loop
        raise its own ceilings.

        Pinned as an exact set on purpose: something quietly *leaving* this
        list is the failure worth catching, and a subset assertion would not.
        """
        assert set(mod._SELF_EDIT_PROTECTED) == {
            # structural
            "nova_cathedral_daemon.py",
            "nova_self_builder.py",
            # empirical
            "oracle_module.py",
            # the trust boundary
            "evolution_engine.py",
            "echo.py",
            "code_sandbox.py",
            "playground.py",
            "patch.py",
            "provenance.py",
            "canon.py",
        }

    def test_every_entry_explains_itself(self):
        """The refusal quotes these, so an empty reason would be a bare error."""
        for name, reason in mod._SELF_EDIT_PROTECTED.items():
            assert isinstance(reason, str) and len(reason) > 20, name


class TestSelfEvolveRefuses:
    """The enforcement site, which is the only thing that actually matters."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize("name", [
        "nova_cathedral_daemon.py",
        "nova_self_builder.py",
        "oracle_module.py",
    ])
    async def test_protected_file_is_refused(self, nova, name):
        r = await nova._self_evolve_file(f"/any/path/to/{name}", "improve it")
        assert "error" in r
        assert "excluded from self-modification" in r["error"]
        assert name in r["error"]

    @pytest.mark.asyncio
    async def test_refusal_carries_the_specific_reason(self, nova):
        r = await nova._self_evolve_file("/x/oracle_module.py", "improve it")
        # Not the daemon-entrypoint reason — the oracle's own.
        assert "most frequent target" in r["error"]
        assert "crash loop" not in r["error"]

    @pytest.mark.asyncio
    async def test_protection_is_by_basename_not_full_path(self, nova):
        """The loop picks targets by scanning directories, so the same file
        arrives under different paths."""
        for path in ("oracle_module.py",
                     "./Cathedral/nova/plugins/oracle_module.py",
                     "/home/daniel/Nova-Cathedral/Cathedral/nova/plugins/oracle_module.py"):
            r = await nova._self_evolve_file(path, "improve it")
            assert "error" in r, path

    @pytest.mark.asyncio
    async def test_unprotected_file_is_not_refused_by_the_guard(self, nova, monkeypatch):
        """The guard must not become a blanket ban — an ordinary module still
        reaches the builder. Stopped at the read step so no LLM call happens.
        """
        monkeypatch.setattr(mod, "_BUILDER_AVAILABLE", True)
        monkeypatch.setattr(
            mod._builder, "read_source",
            lambda path: {"error": "sentinel: reached the builder"},
        )
        r = await nova._self_evolve_file("/x/some_ordinary_module.py", "improve it")
        assert r["error"] == "sentinel: reached the builder", (
            "an unprotected file was blocked before reaching the builder"
        )

    @pytest.mark.asyncio
    async def test_guard_runs_before_the_builder_availability_check(self, nova, monkeypatch):
        """Protection must not depend on an optional module being importable —
        a self-edit that broke nova_self_builder shouldn't also disable the
        list that protects nova_self_builder."""
        monkeypatch.setattr(mod, "_BUILDER_AVAILABLE", False)
        r = await nova._self_evolve_file("/x/oracle_module.py", "improve it")
        assert "excluded from self-modification" in r["error"], (
            "with the builder unavailable the guard was skipped; a protected "
            "file must be refused as protected, not as 'module not available'"
        )


# ── The trust boundary ──────────────────────────────────────────────────────
# Named by an outside review on 2026-09-07, after four operators had all
# missed it:
#
#   "Nova may propose changes to the machinery that evaluates Nova, but she
#    may not autonomously weaken the guards that authorize, validate,
#    sandbox, or roll back her own edits."
#
# It was not hypothetical. Guards were added to evolution_engine.py on
# 2026-09-06 to stop the self-review applying its own declines as file edits,
# and evolution_engine.py was itself reachable by the loop. Nova could have
# deleted the check that stops her writing "NOTHING" into her own source.

GUARD_FILES = {
    "evolution_engine.py": "rejects the self-review's own non-answers",
    "echo.py":             "refusal, prompt-echo and state-echo detection",
    "code_sandbox.py":     "validates model-written code before execution",
    "playground.py":       "containment for what the Council builds",
    "nova_self_builder.py": "backup and rollback",
    "nova_cathedral_daemon.py": "holds the protection list itself",
}


class TestTheLoopCannotDisarmItsOwnReferee:
    @pytest.mark.parametrize("name,why", sorted(GUARD_FILES.items()))
    def test_every_guard_is_protected(self, name, why):
        assert name in mod._SELF_EDIT_PROTECTED, (
            f"{name} ({why}) is reachable by the self-edit loop — the loop can "
            f"weaken the thing that checks the loop"
        )

    @pytest.mark.asyncio
    @pytest.mark.parametrize("name", sorted(GUARD_FILES))
    async def test_applying_an_edit_to_a_guard_is_refused(self, nova, name):
        r = await nova._self_evolve_file(f"modules/{name}", "make it simpler")
        assert "error" in r and "excluded from self-modification" in r["error"]

    def test_the_refusal_says_which_guard_and_why(self):
        """A refusal that explains itself is reviewable; a bare 'no' is not."""
        for name in GUARD_FILES:
            reason = mod._SELF_EDIT_PROTECTED[name]
            assert len(reason) > 40, f"{name}'s reason is too thin to review"

    @pytest.mark.asyncio
    async def test_a_proposal_about_a_guard_is_still_allowed(self, nova):
        """Proposing is participation; silently disarming your own referee is
        not. The guard sits in _self_evolve_file, which runs *after*
        store_improvement — so a proposal about a protected file is still
        recorded and still reaches the Observer. Only the unattended
        application is refused."""
        import evolution_engine as evo
        rid = evo.store_improvement(nova.db_path, {
            "improvement": "evolution_engine.py could validate goals earlier",
            "file": "modules/evolution_engine.py", "type": "logic",
            "priority": "medium", "rationale": "a real suggestion"})
        assert rid, "a proposal about a guard was not even recorded"
        stored = evo.get_improvements(nova.db_path, limit=1)
        assert stored and "evolution_engine" in stored[0]["improvement"]

    def test_an_ordinary_module_is_still_editable(self):
        """The boundary must not swallow the whole codebase — the loop is kept
        deliberately, and protecting everything would end it by accident."""
        for ordinary in ("weaver.py", "scribe.py", "conduit.py", "dream.py"):
            assert ordinary not in mod._SELF_EDIT_PROTECTED
