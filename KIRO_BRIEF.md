# Brief for Kiro

You are working in a **git worktree**, not the live checkout.

    this directory   ~/kiro-work        branch kiro/architecture-audit
    the live tree    ~/Nova-Cathedral   branch main   ← do not touch

Nova's daemon, her GUI, and a D&D server are all running from the live tree
right now, and Nova rewrites her own source there on a ten-minute loop. Editing
that tree while she is running it is how changes stop being attributable. Work
here; the Observer merges.

## Who else is working on this

Three operators, one rule: **one writer on the live tree, everyone else on a
branch.** It has held all week.

- **Claude** (terminal) holds the live tree.
- **Codex** contributed through a pull request. It found a real bug: a DM
  provider could apply damage and then fail before narrating, and the fallback
  replayed the turn — applying the same damage twice. Verified by reverting one
  file and watching the test fail, then merged.
- **The Council** — seven models (four local, three cloud) that review but never
  write. `nova council "question"` fans one question to all of them and keeps
  every answer attributed. They are voices, not operators.

## The task

**Check the code against `blueprint/02_SYSTEM_ARCHITECTURE.md`.**

That document was rewritten on 2026-09-04 to describe the system as built, after
years of describing one that did not exist — it named three components,
Observer, Oracle and Echo, when only Oracle had ever been written. That specific
gap is now closed. What has not been checked is everything else in it.

Read the document, read the source, and report where they disagree. Two prior
findings show the shape worth looking for: the document said the Web UI was on
port 8889 (it is 8892, and always was), and listed OpenAI as an integration that
has never appeared anywhere in the source.

**Report first. Do not change code before the Observer has read the report.**

## What is authority here

`blueprint/01_MYTHOS_CANON.md` is ratified canon and the code answers to it.
Two rules from it bear on engineering work:

- **The Silent Order** means opaque control. In practice: no hidden execution,
  no silent privilege escalation, no concealed provenance, no involuntary
  consensus, and **no unattended paid or cloud actions**. That last one is
  enforced by `tests/test_providers_contract.py`, which asserts the daemon and
  every module outside `cli/` do not import the provider registry — a cloud
  seat reachable from the ten-minute evolution loop would spend money
  unattended.
- **The Observer initiates.** Daniel approves consequential changes. Not you,
  not Claude, not the Council.

Do not rewrite the canon. Do not "tidy" the mythos into something more
conventional; it is symbolic architecture that guides the design, and it is
his.

## Things that will look like bugs and are not

- `Cathedral/nova/plugins/sandbox_plugins/*.py` show as modified. That is
  **Nova's own self-edit output**, left uncommitted deliberately. Do not commit,
  revert or clean them.
- `plugins/oracle_module.py` is a symbolic divination plugin, **not** the Oracle
  stage of the pipeline. The name collision is deliberate and documented; the
  reasoning stage is the Ollama call. It is also in `_SELF_EDIT_PROTECTED`
  because Nova's own loop broke it repeatedly.
- `~/cathedral/knowledge/.md` is invisible to the Weaver because its glob is
  `*.md`. **That accident is protective** — the file is Nova's own generated
  output, including refusals. Leave it unread.

## Ground truth

    tests      670 passing, ~33 seconds
    daemon     Cathedral/nova/daemon/nova_cathedral_daemon.py, ~6000 lines
    interface  unix socket /tmp/nova_socket   (NOT http, NOT port 8000)
    memory     ~/cathedral/memory/consciousness.db
    hardware   7.6 GB RAM, CPU-only. Anything needing a GPU or a large model
               is not usable here, and both cloud accounts are out of credit.

Run the tests before and after anything you propose:

    .venv/bin/python -m pytest -q
