"""
The memory timeline is a read-only page of what was actually stored.

Conversations, reflections, and entity memories share a day, newest day
first. Asking for the next page uses the oldest day already shown as a
cursor, so a day is never repeated and never skipped. A crypt summary is a
header on the days it covers — the original rows stay, because the crypt
does not delete them and this view must not either.
"""
import json

import pytest


def _conv(nova, ts, question, answer, crypted=0):
    with nova._db() as con:
        cur = con.execute(
            "INSERT INTO conversations "
            "(timestamp, user_message, nova_response, crypted) VALUES (?,?,?,?)",
            (ts, question, answer, crypted),
        )
        return cur.lastrowid


def _refl(nova, ts, content, trigger="auto", superseded_by=None):
    with nova._db() as con:
        cur = con.execute(
            "INSERT INTO reflections (timestamp, trigger, content, superseded_by) "
            "VALUES (?,?,?,?)",
            (ts, trigger, content, superseded_by),
        )
        return cur.lastrowid


def _entity(nova, ts, entity, question, answer):
    with nova._db() as con:
        cur = con.execute(
            "INSERT INTO entity_memories (entity, question, answer, timestamp) "
            "VALUES (?,?,?,?)",
            (entity, question, answer, ts),
        )
        return cur.lastrowid


def _crypt(nova, start, end, summary, count=None):
    with nova._db() as con:
        con.execute(
            "INSERT INTO crypt_entries "
            "(timestamp, range_start, range_end, count, summary) VALUES (?,?,?,?,?)",
            ("2026-11-02T00:00:00", start, end, count if count is not None else (end - start + 1),
             summary),
        )


def _counts(nova):
    with nova._db() as con:
        return {
            "conversations": con.execute("SELECT COUNT(*) FROM conversations").fetchone()[0],
            "reflections": con.execute("SELECT COUNT(*) FROM reflections").fetchone()[0],
            "entities": con.execute("SELECT COUNT(*) FROM entity_memories").fetchone()[0],
            "crypt": con.execute("SELECT COUNT(*) FROM crypt_entries").fetchone()[0],
            "crypted": con.execute(
                "SELECT COUNT(*) FROM conversations WHERE crypted = 1"
            ).fetchone()[0],
        }


class TestTimeline:

    def test_days_are_newest_first_and_mix_the_three_kinds(self, nova):
        _conv(nova, "2026-12-01T09:00:00", "older question", "older answer")
        _conv(nova, "2026-12-03T15:00:00", "newer question", "newer answer")
        _refl(nova, "2026-12-03T16:00:00", "a reflection on the third")
        _entity(nova, "2026-12-03T11:00:00", "tillagon", "is this true?", "yes")
        _refl(nova, "2026-12-02T08:00:00", "the middle day")

        page = nova.memory_timeline(days=7)
        assert [d["date"] for d in page["days"]] == [
            "2026-12-03", "2026-12-02", "2026-12-01",
        ]
        assert page["next_before"] is None

        third = page["days"][0]
        kinds = [e["kind"] for e in third["events"]]
        assert kinds == ["reflection", "conversation", "entity"]
        assert third["events"][1]["q"] == "newer question"
        assert third["events"][2]["entity"] == "tillagon"
        assert page["days"][1]["events"][0]["content"] == "the middle day"
        assert page["days"][2]["events"][0]["kind"] == "conversation"

    def test_a_corrected_reflection_is_not_what_she_currently_holds(self, nova):
        live = _refl(nova, "2026-12-04T10:00:00", "the correction")
        _refl(nova, "2026-12-04T09:00:00", "the original, now superseded",
              superseded_by=live)
        events = nova.memory_timeline()["days"][0]["events"]
        texts = [e.get("content") for e in events]
        assert texts == ["the correction"]

    def test_paging_does_not_repeat_or_skip_a_day(self, nova):
        for n in range(1, 11):
            _conv(nova, f"2026-12-{n:02d}T12:00:00", f"q{n}", f"a{n}")
        first = nova.memory_timeline(days=3)
        assert [d["date"] for d in first["days"]] == [
            "2026-12-10", "2026-12-09", "2026-12-08",
        ]
        assert first["next_before"] == "2026-12-08"

        second = nova.memory_timeline(before=first["next_before"], days=3)
        assert [d["date"] for d in second["days"]] == [
            "2026-12-07", "2026-12-06", "2026-12-05",
        ]
        third = nova.memory_timeline(before=second["next_before"], days=3)
        assert [d["date"] for d in third["days"]] == [
            "2026-12-04", "2026-12-03", "2026-12-02",
        ]
        last = nova.memory_timeline(before=third["next_before"], days=3)
        assert [d["date"] for d in last["days"]] == ["2026-12-01"]
        assert last["next_before"] is None
        assert nova.memory_timeline(before="2026-12-01")["days"] == []

    def test_a_crypt_summary_heads_the_stretch_it_folded(self, nova):
        first = _conv(nova, "2026-11-01T09:00:00", "old one", "answer one", crypted=1)
        second = _conv(nova, "2026-11-01T18:00:00", "old two", "answer two", crypted=1)
        _conv(nova, "2026-11-03T12:00:00", "still active", "answer three")
        _crypt(nova, first, second, "They talked about the window and then the road.")

        page = nova.memory_timeline()
        by_date = {d["date"]: d for d in page["days"]}
        old = by_date["2026-11-01"]
        assert old["crypt"][0]["summary"] == "They talked about the window and then the road."
        assert old["crypt"][0]["range_start"] == first
        assert [e["q"] for e in old["events"]] == ["old two", "old one"]
        assert all(e["crypted"] for e in old["events"])
        assert by_date["2026-11-03"]["crypt"] == []
        assert by_date["2026-11-03"]["events"][0]["crypted"] is False

    def test_reading_the_timeline_changes_nothing(self, nova):
        _conv(nova, "2026-12-01T09:00:00", "q", "a", crypted=1)
        _refl(nova, "2026-12-01T10:00:00", "r")
        _entity(nova, "2026-12-01T11:00:00", "phoenix", "q", "a")
        _crypt(nova, 1, 1, "folded")
        before = _counts(nova)
        nova.memory_timeline()
        nova.memory_timeline(before="2026-12-02", days=1)
        assert _counts(nova) == before

    def test_a_long_day_is_capped_and_says_how_many_were_left_out(self, nova):
        for i in range(nova._TIMELINE_PER_DAY + 5):
            _conv(nova, f"2026-12-06T12:{i % 60:02d}:{i // 60:02d}", f"q{i}", f"a{i}")
        day = nova.memory_timeline()["days"][0]
        assert day["truncated"] is True
        assert day["omitted"] == 5
        assert len(day["events"]) == nova._TIMELINE_PER_DAY

    @pytest.mark.asyncio
    async def test_the_socket_command_returns_the_same_page(self, nova):
        _conv(nova, "2026-12-08T09:00:00", "hello", "nova")
        raw = await nova.process_command(json.dumps({
            "command": "memory_timeline", "days": 7,
        }))
        assert raw["days"][0]["date"] == "2026-12-08"
        assert raw["days"][0]["events"][0]["q"] == "hello"
        assert raw["next_before"] is None

        empty = await nova.process_command(json.dumps({
            "command": "memory_timeline", "before": "2026-12-08", "days": "nope",
        }))
        assert empty["days"] == []
