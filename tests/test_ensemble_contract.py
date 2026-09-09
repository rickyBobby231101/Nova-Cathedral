"""
Contract tests for ensemble — the seats as one instrument.

`nova council` polls: four small models answer the same question and the
Observer does the synthesis himself. This composes them instead, so what
matters is the arrows — that a drafter actually sees the frame, that the
synthesiser actually sees the drafts, and that one dead seat costs one seat
rather than the run.

Every test drives a fake provider. The real pipeline is minutes long because
only one model fits in RAM at a time; a suite that waited on it would never be
run, and the wiring is what breaks anyway.
"""
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
MODULES_DIR = REPO_ROOT / "Cathedral" / "nova" / "modules"
if str(MODULES_DIR) not in sys.path:
    sys.path.insert(0, str(MODULES_DIR))

import ensemble


class FakeProviders:
    """Records what each seat was asked, and replies as told."""

    def __init__(self, replies=None, errors=(), raises=()):
        self.replies = replies or {}
        self.errors = set(errors)
        self.raises = set(raises)
        self.seen = []                    # (seat, prompt)
        self.models = []                  # (seat, pinned model)

    def ask(self, seat, prompt, timeout=None, model=None, **kw):
        self.seen.append((seat, prompt))
        self.models.append((seat, model))
        if seat in self.raises:
            raise RuntimeError("seat exploded")
        if seat in self.errors:
            return {"error": f"{seat} is down"}
        return {"response": self.replies.get(seat, f"answer from {seat}"),
                "model": f"model-of-{seat}", "latency": 1.0}

    def prompt_to(self, seat):
        for s, p in self.seen:
            if s == seat:
                return p
        return ""


def test_every_stage_runs_in_order():
    p = FakeProviders()
    r = ensemble.run("build a thing", p)
    assert [s.stage for s in r.stages] == [
        "frame", "draft", "draft", "draft", "synthesize"]
    assert r.answer


def test_every_drafter_is_asked():
    p = FakeProviders()
    ensemble.run("t", p)
    drafted = {s for s, _ in p.seen}
    for seat, _ in ensemble.DRAFTERS:
        assert seat in drafted


class TestTheSeatRoster:
    """Who drafts, and who does not, is set by measurement on this box."""

    def test_gemini_drafts(self):
        """Three small local models produce three variations on one answer.
        The useful disagreement needs a voice that is not a 3-4b on a CPU."""
        assert "gemini" in [s for s, _ in ensemble.DRAFTERS]

    def test_gemini_is_pinned_to_flash_lite(self):
        """The default `gemini-flash-latest` alias now resolves to a thinking
        model: 108s where flash-lite took 2.9s, and two blown timeouts."""
        pins = dict(ensemble.DRAFTERS)
        assert pins["gemini"] == "gemini-flash-lite-latest"
        p = FakeProviders()
        ensemble.run("t", p)
        assert ("gemini", "gemini-flash-lite-latest") in p.models

    def test_qwen_does_not_draft_or_synthesise(self):
        """Measured: timed out at 900s as a drafter AND at 900s as the
        synthesiser in one run, costing 1800 of 2603 seconds and leaving two
        good drafts with nothing to combine them. gemma took 421s and llama
        180s in the same run, so this is qwen, not 4b models generally."""
        assert "ollama" not in [s for s, _ in ensemble.DRAFTERS]
        assert "ollama" not in [s for s, _ in ensemble.SYNTHESISERS]

    def test_local_only_drops_every_cloud_seat(self):
        p = FakeProviders()
        ensemble.run("t", p, local_only=True)
        for seat, _ in p.seen:
            assert seat not in ensemble.CLOUD_SEATS

    def test_local_only_still_produces_an_answer(self):
        r = ensemble.run("t", FakeProviders(), local_only=True)
        assert r.answer and len(r.drafts) >= 1

    def test_local_only_never_reviews_even_when_asked(self):
        """--review names a cloud seat. Local-only must mean local-only."""
        p = FakeProviders()
        r = ensemble.run("t", p, review=True, local_only=True)
        assert r.of("review") is None
        assert "gemini" not in [s for s, _ in p.seen]


class TestTheArrows:
    """Composition is the whole point — without these it is still a poll."""

    def test_a_drafter_sees_the_frame(self):
        p = FakeProviders({ensemble.FRAMER: "THE-FRAMING-TEXT"})
        ensemble.run("t", p)
        assert "THE-FRAMING-TEXT" in p.prompt_to("ollama:gemma"), (
            "the drafter never saw the framing — the pipeline is a poll again"
        )

    def test_the_synthesiser_sees_every_draft(self):
        p = FakeProviders({"ollama:gemma": "GEMMA-DRAFT",
                           "ollama:llama": "LLAMA-DRAFT",
                           "ollama": "QWEN-DRAFT"})
        ensemble.run("t", p)
        first_syn = ensemble.SYNTHESISERS[0][0]
        syn = [pr for s, pr in p.seen if s == first_syn][-1]
        assert "GEMMA-DRAFT" in syn and "LLAMA-DRAFT" in syn

    def test_the_reviewer_sees_the_synthesis(self):
        p = FakeProviders({ensemble.SYNTHESISERS[0][0]: "THE-SYNTHESIS"})
        r = ensemble.run("t", p, review=True)
        rev = [pr for s, pr in p.seen if s == ensemble.REVIEWER][-1]
        assert "THE-SYNTHESIS" in rev

    def test_the_framer_is_told_not_to_answer_yet(self):
        p = FakeProviders()
        ensemble.run("t", p)
        assert "Do not answer this yet" in p.prompt_to(ensemble.FRAMER)


class TestDisagreementSurvives:
    """Three small models agreeing is weak evidence; where they differ is the
    useful part, so the synthesis must never be told to average them."""

    def test_the_synthesis_prompt_forbids_averaging(self):
        prompt = ensemble.synthesis_prompt(
            "t", "f", [ensemble.StageResult("draft", "a", True, text="x"),
                       ensemble.StageResult("draft", "b", True, text="y")])
        assert "DISAGREE" in prompt
        assert "Do not average" in prompt

    def test_the_synthesis_is_not_asked_to_name_the_models(self):
        prompt = ensemble.synthesis_prompt(
            "t", "f", [ensemble.StageResult("draft", "a", True, text="x")])
        assert "do not name the models" in prompt.lower()


class TestADeadSeatCostsOneSeat:
    def test_a_failed_drafter_does_not_stop_the_others(self):
        p = FakeProviders(errors=["ollama:gemma"])
        r = ensemble.run("t", p)
        assert len(r.drafts) == 2
        assert r.answer

    def test_a_raising_seat_is_caught(self):
        p = FakeProviders(raises=["ollama:llama"])
        r = ensemble.run("t", p)
        assert len(r.drafts) == 2 and r.answer

    def test_a_dead_framer_still_produces_an_answer(self):
        """A draft against the raw task beats no answer at all."""
        p = FakeProviders(errors=[ensemble.FRAMER])
        r = ensemble.run("t", p)
        assert r.answer
        assert "no framing available" in p.prompt_to("ollama:gemma")

    def test_no_drafts_means_no_answer_rather_than_a_fake_one(self):
        p = FakeProviders(errors=[x[0] for x in ensemble.DRAFTERS])
        r = ensemble.run("t", p)
        assert r.answer == ""

    def test_an_empty_response_counts_as_a_failure(self):
        """A model that returns "" is a failed seat, not a silent draft."""
        p = FakeProviders({"ollama:llama": "   "})
        r = ensemble.run("t", p)
        assert len(r.drafts) == 2

    def test_every_synthesiser_is_tried_before_giving_up(self):
        """A failed synthesis throws away every draft but one. Measured
        2026-09-08: qwen timed out here and a run holding two good drafts
        returned a single unsynthesised answer."""
        p = FakeProviders({ensemble.SYNTHESISERS[1][0]: "SECOND-CHOICE-WORKED"},
                          errors=[ensemble.SYNTHESISERS[0][0]])
        r = ensemble.run("t", p)
        assert r.answer == "SECOND-CHOICE-WORKED"

    def test_all_synthesisers_failing_falls_back_to_a_real_draft(self):
        p = FakeProviders({"ollama:gemma": "GOOD"},
                          errors=[x[0] for x in ensemble.SYNTHESISERS])
        r = ensemble.run("t", p)
        assert r.answer != ""


class TestItDoesNotWasteAModelLoad:
    def test_one_surviving_draft_is_not_re_synthesised(self):
        """Each stage costs a model load on a box where one model fits.
        Rewording a lone draft buys nothing and can only lose something."""
        others = [x[0] for x in ensemble.DRAFTERS if x[0] != "ollama:llama"]
        p = FakeProviders({"ollama:llama": "THE-ONLY-DRAFT"}, errors=others)
        r = ensemble.run("t", p)
        assert r.answer == "THE-ONLY-DRAFT"
        assert not any(s == "synthesize" for s in [x.stage for x in r.stages
                                                   if x.stage == "synthesize" and not x.ok])

    def test_review_is_off_unless_asked(self):
        """It spends an extra request. gemini now drafts, so the check is that
        no review *stage* ran — not that the seat was never called."""
        r = ensemble.run("t", FakeProviders())
        assert r.of("review") is None
        assert not [x for x in r.stages if x.stage == "review"]


class TestProgressAndReporting:
    def test_stage_callbacks_bracket_every_call(self):
        seen = []
        ensemble.run("t", FakeProviders(),
                     on_stage=lambda st, seat, state: seen.append((st, state)))
        assert ("frame", "start") in seen and ("frame", "ok") in seen
        starts = sum(1 for _, st in seen if st == "start")
        ends = sum(1 for _, st in seen if st in ("ok", "fail"))
        assert starts == ends, "a stage started and never reported a result"

    def test_a_failing_stage_reports_fail(self):
        seen = []
        ensemble.run("t", FakeProviders(errors=["ollama:gemma"]),
                     on_stage=lambda st, seat, state: seen.append((seat, state)))
        assert ("ollama:gemma", "fail") in seen

    def test_summary_names_every_stage(self):
        r = ensemble.run("t", FakeProviders(errors=["ollama:gemma"]))
        out = ensemble.summary(r)
        assert "frame" in out and "gemma" in out and "total" in out
