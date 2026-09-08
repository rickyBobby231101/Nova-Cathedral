"""
ensemble — the seats as one instrument instead of four opinions.

`nova council` asks every seat the same question and prints what came back.
That is a poll, and a poll of four small local models is mostly four versions
of the same answer with different wording. Nothing composes. Nothing builds on
anything. The Observer reads four columns and does the synthesis himself.

This runs them as a pipeline, where each seat is a piece of the whole:

    FRAME       deepseek-r1     reasoning-tuned. States the problem, the
                                constraints, and what would make an answer
                                wrong — before anyone proposes anything.
    DRAFT       qwen · gemma    three lineages, each answering the *framed*
                · llama         problem rather than the raw question.
    SYNTHESIZE  qwen            one answer out of three, disagreement kept
                                rather than averaged away.
    REVIEW      gemini          optional, off by default: one outside pass.

The point is the arrows. A drafter sees the frame; the synthesiser sees every
draft; the reviewer sees the synthesis. Nothing here votes, and nothing is
averaged — where the drafters disagree, the synthesis is told to say so rather
than pick a side, because three small models agreeing is weak evidence and
their disagreement is the most useful thing they produce.

**Serial on purpose.** OLLAMA_MAX_LOADED_MODELS=1 on a 7.6 GB box, so two
models cannot be resident at once; asking them "in parallel" would thrash the
loader and make everything slower. Each stage pays a model load. A full run is
minutes, not seconds, and the stage callbacks exist so a caller can show that
rather than appear hung.

**A dead seat costs one seat.** Every stage tolerates failure: a drafter that
errors is dropped and the others go on, and the pipeline only fails outright
when no draft survives. That is the same rule nova_cli holds for `council`.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

# Seat names as providers.get() knows them.
FRAMER = "ollama:deepseek"
DRAFTERS = ("ollama", "ollama:gemma", "ollama:llama")
SYNTHESISER = "ollama"
REVIEWER = "gemini"

# A timeout that fires mid-generation wastes the entire model load, so this is
# set from measurement rather than taste. First live run, 2026-09-08, at 420s:
#
#   frame      deepseek-r1:1.5b   183.9s  ✓
#   draft      qwen3:4b           421.3s  ✗ timed out
#   draft      gemma3:4b          424.0s  ✗ timed out
#   draft      llama3.2:3b        141.6s  ✓
#
# Both 4b models died within four seconds of the limit — almost certainly
# seconds from finishing — and took 845 of the run's 1172 seconds with them.
# The 4b lineages need roughly seven minutes each on this CPU once the load is
# paid, so the ceiling has to sit well clear of that, not just above it.
#
# The cost of a too-generous timeout is waiting on a seat that was never going
# to answer. The cost of a too-tight one is losing a seat that would have. On a
# box where each stage costs a model load, the second is much worse.
STAGE_TIMEOUT = 900.0


@dataclass
class StageResult:
    stage: str
    seat: str
    ok: bool
    text: str = ""
    error: str = ""
    model: str = ""
    latency: float = 0.0


@dataclass
class Run:
    task: str
    stages: list[StageResult] = field(default_factory=list)
    answer: str = ""
    started: float = field(default_factory=time.time)

    @property
    def elapsed(self) -> float:
        return time.time() - self.started

    @property
    def drafts(self) -> list[StageResult]:
        return [s for s in self.stages if s.stage == "draft" and s.ok]

    def of(self, stage: str) -> StageResult | None:
        for s in self.stages:
            if s.stage == stage and s.ok:
                return s
        return None


# ── prompts, kept pure so they can be tested without a model ────────────────

def frame_prompt(task: str) -> str:
    return (
        f"{task}\n\n"
        "Do not answer this yet. Frame it, in under 200 words:\n"
        "1. What is actually being asked?\n"
        "2. What constraints must any answer respect?\n"
        "3. What would make an answer wrong — the specific failure to avoid?\n"
        "Be concrete. No preamble."
    )


def draft_prompt(task: str, frame: str) -> str:
    return (
        f"TASK: {task}\n\n"
        f"HOW THE PROBLEM WAS FRAMED:\n{frame}\n\n"
        "Now answer the task, respecting that framing. Be specific and brief — "
        "under 300 words. If you think the framing is wrong, say so first, in "
        "one sentence, then answer anyway. No preamble."
    )


def synthesis_prompt(task: str, frame: str, drafts: list[StageResult]) -> str:
    body = "\n\n".join(
        f"--- {d.seat} ({d.model}) ---\n{d.text}" for d in drafts)
    return (
        f"TASK: {task}\n\n"
        f"FRAMING:\n{frame}\n\n"
        f"{len(drafts)} independent answers follow.\n\n{body}\n\n"
        "Write the single best answer to the task, using these.\n\n"
        "Rules:\n"
        "- Where they agree, state it once, plainly.\n"
        "- Where they DISAGREE, say so explicitly and say what the "
        "disagreement is about. Do not average them and do not silently pick "
        "one — the disagreement is the most useful thing here.\n"
        "- Drop anything none of them can support.\n"
        "- Do not mention that you were given multiple answers, and do not "
        "name the models. Write the answer, not a report about answers.\n"
        "No preamble."
    )


def review_prompt(task: str, answer: str) -> str:
    return (
        f"TASK: {task}\n\nPROPOSED ANSWER:\n{answer}\n\n"
        "Review it briefly:\n"
        "1. Is anything in it wrong or unsupported?\n"
        "2. What did it miss?\n"
        "3. Would you act on this?\n"
        "Do not rewrite it. Be short and concrete."
    )


# ── the pipeline ────────────────────────────────────────────────────────────

def run(task: str, providers, review: bool = False,
        on_stage=None, timeout: float = STAGE_TIMEOUT) -> Run:
    """Run the pipeline. `providers` is the providers package, injected so the
    whole thing can be tested against a fake without a model on the machine.

    on_stage(stage, seat, state) is called with state "start" then "ok"/"fail",
    so a caller can render progress across what is genuinely a slow operation.
    """
    r = Run(task=task)

    def call(stage: str, seat: str, prompt: str) -> StageResult:
        if on_stage:
            on_stage(stage, seat, "start")
        t0 = time.time()
        try:
            got = providers.ask(seat, prompt, timeout=timeout)
        except Exception as e:                              # noqa: BLE001
            got = {"error": f"{seat} raised: {e}"}
        if "error" in got:
            res = StageResult(stage, seat, False, error=str(got["error"])[:300],
                              latency=time.time() - t0)
        else:
            res = StageResult(stage, seat, True, text=(got.get("response") or "").strip(),
                              model=got.get("model", ""),
                              latency=got.get("latency") or (time.time() - t0))
            if not res.text:
                res.ok, res.error = False, "empty response"
        r.stages.append(res)
        if on_stage:
            on_stage(stage, seat, "ok" if res.ok else "fail")
        return res

    # FRAME. If the framer is down the pipeline continues unframed rather than
    # aborting — a draft against the raw task is worth more than no answer.
    framed = call("frame", FRAMER, frame_prompt(task))
    frame_text = framed.text if framed.ok else "(no framing available)"

    # DRAFT
    for seat in DRAFTERS:
        call("draft", seat, draft_prompt(task, frame_text))

    good = r.drafts
    if not good:
        r.answer = ""
        return r

    # SYNTHESIZE. With one surviving draft there is nothing to synthesise, and
    # paying another model load to reword it would only add a chance to lose
    # something — so it stands as the answer.
    if len(good) == 1:
        r.answer = good[0].text
        r.stages.append(StageResult("synthesize", good[0].seat, True,
                                    text=good[0].text, model=good[0].model))
    else:
        syn = call("synthesize", SYNTHESISER,
                   synthesis_prompt(task, frame_text, good))
        r.answer = syn.text if syn.ok else good[0].text

    if review and r.answer:
        call("review", REVIEWER, review_prompt(task, r.answer))
    return r


def summary(r: Run) -> str:
    """One line per stage — what ran, on what, how long."""
    lines = []
    for s in r.stages:
        mark = "✓" if s.ok else "✗"
        detail = f"{s.model}" if s.ok else s.error[:60]
        lines.append(f"  {mark} {s.stage:<10} {s.seat:<16} {s.latency:6.1f}s  {detail}")
    lines.append(f"  {'':<12} {'':<16} {r.elapsed:6.1f}s  total")
    return "\n".join(lines)
