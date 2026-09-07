# Brief for aider

You are working in a **git worktree**, not the live checkout.

    this directory   ~/nova-crew/aider   branch crew/aider
    the live tree    ~/Nova-Cathedral    branch main   ← do not touch

Nova's daemon, her GUI, and a D&D server all run from the live tree, and Nova
rewrites her own source there on a loop. Two writers on one tree is how work
gets silently reverted. Stay here.

Launch with the alias, from this directory:

    aider-llama

which is `aider --model ollama_chat/llama3.2:3b --no-auto-commits
--no-dirty-commits`. Both `--no-*` flags are deliberate — see "Commits" below.

---

## What this model can and cannot do

Measured here on 2026-09-07, not guessed:

- **A two-line function took ~12 minutes.** 782 tokens sent, 31 received, on
  CPU. Budget accordingly; this is not an interactive pace.
- **aider selects `whole` edit format for this model**, because a 3b cannot do
  diff-format edits reliably. Whole format means the model **reprints the
  entire file** on every edit. On `calc.py` that is fine. On the 6,000-line
  daemon it will truncate, mangle, or silently drop half the file.

So: **small, self-contained files only.** One file in the chat at a time.
`/add` the file you mean, `/drop` everything else. If a task needs three files
open at once, it is the wrong task for this model — give it to a bigger seat.

## What not to open

Never `/add` these. They are in `_SELF_EDIT_PROTECTED` because edits to them
have caused unrecoverable or silent failures:

    nova_cathedral_daemon.py   nova_self_builder.py   oracle_module.py
    evolution_engine.py        echo.py                code_sandbox.py
    playground.py

`nova crew diff aider` flags them with ⚠ if one ends up in your diff anyway.

Also do not commit `Cathedral/nova/plugins/sandbox_plugins/*.py` if they show
up dirty. That is Nova's own self-edit output, not your work — it appears on
its own and is reverted by hand.

## Commits

Aider commits its own edits by default, **and** commits a dirty tree before it
starts. Both are off here. A 3b model does not get to decide what enters the
history of this project.

When you have something worth keeping, read the diff first, then commit it
yourself. The Observer merges lanes to `main`; nothing here merges itself.

## Ollama will fight you

One model fits in RAM at a time (`OLLAMA_MAX_LOADED_MODELS=1`, 7.6 GB box).
Loading `llama3.2:3b` for aider **evicts the model Nova and nova-dm are using**,
and they will be slow until it swaps back. `ollama ps` shows who is resident.
If the machine appears to reboot, it did not — that is systemd-oomd.

## When you have something

    nova crew diff aider              what you changed, protected files flagged
    nova crew review aider --seat gemini    one bounded review, written to
                                            ~/nova_council/

`review` spends one of Gemini's 20 daily requests. `--dry-run` prints the
prompt and spends nothing.
