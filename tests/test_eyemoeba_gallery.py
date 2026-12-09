"""
The motif gallery reads what Eyemoeba already stored.

A card is a word, the domains it crossed, how many nodes carry it, the
resonance written into motif_*.json, and when it was seen. pattern_*.json
traces are a timestamp, a hash, and a number — they are counted and never
opened. Clicking a motif returns the knowledge nodes it bridges. None of
this writes to the database or the trace directory.
"""
import json

import pytest


def _motif(nova, term, domains, node_ids, first_seen, last_seen, node_count=None):
    with nova._db() as con:
        con.execute(
            "INSERT INTO eyemoeba_motifs "
            "(term, domains, node_ids, node_count, first_seen, last_seen) "
            "VALUES (?,?,?,?,?,?)",
            (term, json.dumps(domains), json.dumps(node_ids),
             node_count if node_count is not None else len(node_ids),
             first_seen, last_seen),
        )


def _trace(directory, name, payload):
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_text(json.dumps(payload))
    return path


def _snapshot(nova, traces):
    with nova._db() as con:
        rows = con.execute(
            "SELECT term, domains, node_ids, node_count, first_seen, last_seen "
            "FROM eyemoeba_motifs ORDER BY term"
        ).fetchall()
    files = sorted((p.name, p.read_bytes()) for p in traces.iterdir()) if traces.exists() else []
    return rows, files


class TestGallery:

    def _seed(self, nova, tmp_path):
        nova.cathedral_path = tmp_path
        traces = tmp_path / "eyemoeba_traces"
        light = nova._knowledge_add("herbal", "Yarrow light", "Light through the leaf.")
        glass = nova._knowledge_add("cosmos", "Star light", "Light from a collapsing cloud.")
        stone_a = nova._knowledge_add("cathedral", "Stone", "Stone holds the nave.")
        stone_b = nova._knowledge_add("mythos", "Threshold stone", "Stone marks the door.")
        _motif(nova, "light", ["herbal", "cosmos"], [light, glass],
               "2026-12-01T00:00:00", "2026-12-01T00:00:00")
        _motif(nova, "stone", ["cathedral", "mythos"], [stone_a, stone_b],
               "2026-12-02T00:00:00", "2026-12-08T00:00:00")
        _motif(nova, "quiet", ["herbal", "mythos"], [light, stone_b],
               "2026-11-01T00:00:00", "2026-11-20T00:00:00")
        _trace(traces, "motif_light.json", {
            "timestamp": "2026-12-01T00:00:00",
            "motif": {"term": "light"},
            "resonance": 8.2,
        })
        _trace(traces, "motif_stone.json", {
            "timestamp": "2026-12-08T00:00:00",
            "motif": {"term": "stone"},
            "resonance": 7.1,
        })
        _trace(traces, "pattern_abcd1234.json", {
            "timestamp": "2026-01-01T00:00:00",
            "hash": "secret-hash-should-not-appear",
            "n": 3,
        })
        return traces, light, glass

    def test_resonance_sort_uses_traces_and_counts_patterns_unread(self, nova, tmp_path):
        self._seed(nova, tmp_path)
        page = nova.eyemoeba_gallery(sort="resonance")
        assert [m["term"] for m in page["motifs"]] == ["light", "stone", "quiet"]
        assert page["motifs"][0]["resonance"] == 8.2
        assert page["motifs"][0]["domains"] == ["herbal", "cosmos"]
        assert page["motifs"][0]["node_count"] == 2
        assert page["motifs"][2]["resonance"] is None
        assert page["motifs"][0]["current"] is False
        assert page["motifs"][1]["current"] is True
        assert page["pattern_traces"] == {"count": 1}
        assert "secret-hash-should-not-appear" not in json.dumps(page)

    def test_recency_sort_follows_last_seen(self, nova, tmp_path):
        self._seed(nova, tmp_path)
        page = nova.eyemoeba_gallery(sort="recency")
        assert [m["term"] for m in page["motifs"]] == ["stone", "light", "quiet"]
        assert [m["last_seen"] for m in page["motifs"]] == [
            "2026-12-08T00:00:00", "2026-12-01T00:00:00", "2026-11-20T00:00:00",
        ]

    def test_paging_does_not_repeat(self, nova, tmp_path):
        self._seed(nova, tmp_path)
        first = nova.eyemoeba_gallery(sort="recency", limit=2, offset=0)
        second = nova.eyemoeba_gallery(sort="recency", limit=2, offset=2)
        assert [m["term"] for m in first["motifs"]] == ["stone", "light"]
        assert [m["term"] for m in second["motifs"]] == ["quiet"]
        assert first["total"] == 3
        assert second["total"] == 3

    def test_a_motif_opens_onto_its_nodes(self, nova, tmp_path):
        _, light, glass = self._seed(nova, tmp_path)
        detail = nova.eyemoeba_motif_nodes("Light")
        assert detail["term"] == "light"
        assert detail["domains"] == ["herbal", "cosmos"]
        assert [n["id"] for n in detail["nodes"]] == [light, glass]
        assert detail["nodes"][0]["label"] == "Yarrow light"
        assert detail["nodes"][0]["domain"] == "herbal"
        assert "leaf" in detail["nodes"][0]["snippet"]
        assert detail["omitted"] == 0
        assert nova.eyemoeba_motif_nodes("missing")["error"]

    def test_reading_does_not_touch_the_table_or_the_traces(self, nova, tmp_path):
        traces, _, _ = self._seed(nova, tmp_path)
        before = _snapshot(nova, traces)
        nova.eyemoeba_gallery()
        nova.eyemoeba_gallery(sort="recency", limit=1, offset=1)
        nova.eyemoeba_motif_nodes("stone")
        nova.eyemoeba_motif_nodes("nope")
        assert _snapshot(nova, traces) == before

    def test_a_missing_trace_directory_is_an_empty_count(self, nova, tmp_path):
        nova.cathedral_path = tmp_path / "no-cathedral-yet"
        _motif(nova, "light", ["a", "b"], [1, 2],
               "2026-12-01T00:00:00", "2026-12-01T00:00:00")
        page = nova.eyemoeba_gallery()
        assert page["motifs"][0]["resonance"] is None
        assert page["pattern_traces"]["count"] == 0
        assert not (tmp_path / "no-cathedral-yet").exists()

    @pytest.mark.asyncio
    async def test_socket_commands_match_the_methods(self, nova, tmp_path):
        self._seed(nova, tmp_path)
        raw = await nova.process_command(json.dumps({
            "command": "eyemoeba_gallery", "sort": "resonance", "limit": 10,
        }))
        assert raw["motifs"][0]["term"] == "light"
        assert raw["pattern_traces"]["count"] == 1
        detail = await nova.process_command(json.dumps({
            "command": "eyemoeba_motif", "term": "stone",
        }))
        assert [n["label"] for n in detail["nodes"]] == ["Stone", "Threshold stone"]
        bad = await nova.process_command('{"command":"eyemoeba_gallery","sort":"nope","limit":"x"}')
        assert bad["sort"] == "resonance"
        assert bad["total"] == 3
