"""
The rose window can say who wrote a note.

knowledge_nodes has always stored `source`. The picture asked for
id, domain, label, a short content preview and a weight, and dropped the
source on the floor — so the glass could not be colored or filtered by
writer, and a click could not name one. These pin the payload the window
actually draws from, and the single-node read that shows the note in full.
"""
import json

import pytest

import provenance as pv


class TestSourceBuckets:

    @pytest.mark.parametrize("source,bucket", [
        ("chazel",            pv.BUCKET_OWNER),
        ("Chazel",            pv.BUCKET_OWNER),
        ("chazel_taught",     pv.BUCKET_OWNER),
        ("chazel_answered",   pv.BUCKET_OWNER),
        ("chazel:notebook",   pv.BUCKET_OWNER),
        ("herbal_corpus",     pv.BUCKET_OWNER),
        ("hand_placed",       pv.BUCKET_OWNER),
        ("web_search",        pv.BUCKET_OWNER),
        ("feed:yarrow.md",    pv.BUCKET_OWNER),
        ("gemini:session",    pv.BUCKET_OWNER),
        ("claude:transcript", pv.BUCKET_OWNER),
        ("gpt:chat",          pv.BUCKET_OWNER),
        ("autonomous",        pv.BUCKET_NOVA),
        ("weaver",            pv.BUCKET_NOVA),
        ("reflect",           pv.BUCKET_NOVA),
        ("eyemoeba",          pv.BUCKET_NOVA),
        ("insight",           pv.BUCKET_NOVA),
        ("council",           pv.BUCKET_NOVA),
        ("code_study",        pv.BUCKET_NOVA),
        ("nova",              pv.BUCKET_NOVA),
        ("neuronode",         pv.BUCKET_DREAM),
        ("dream",             pv.BUCKET_DREAM),
        ("dream:night",       pv.BUCKET_DREAM),
        ("file_read",         pv.BUCKET_OTHER),
        ("self_read",         pv.BUCKET_OTHER),
        ("code_library",      pv.BUCKET_OTHER),
        ("a_new_writer",      pv.BUCKET_OTHER),
        ("",                  pv.BUCKET_OTHER),
        (None,                pv.BUCKET_OTHER),
    ])
    def test_sources_land_in_the_bucket_a_person_would_expect(self, source, bucket):
        assert pv.source_bucket(source) == bucket

    def test_an_unknown_writer_is_not_painted_as_nova(self):
        assert pv.source_bucket("mystery_ingest") == pv.BUCKET_OTHER

    def test_every_bucket_has_a_label(self):
        assert set(pv.BUCKET_LABEL) == set(pv.BUCKETS)
        assert all(pv.BUCKET_LABEL[b] for b in pv.BUCKETS)


def _note(nova, domain, label, content, source):
    return nova._knowledge_add(domain, label, content, source)


class TestGraphCarriesSource:

    @pytest.mark.asyncio
    async def test_the_picture_receives_source_and_bucket(self, nova):
        long_note = "Yarrow stops bleeding. " * 20
        _note(nova, "herbal", "Yarrow", long_note, "chazel")
        _note(nova, "cosmos", "Stars", "A synthesis.", "autonomous")
        _note(nova, "dream", "Night", "The sentence continued.", "neuronode")
        _note(nova, "code", "Reader", "A file on disk.", "file_read")

        raw = await nova.process_command('{"command":"knowledge_graph"}')
        by_label = {n["label"]: n for n in raw["nodes"]}

        assert by_label["Yarrow"]["source"] == "chazel"
        assert by_label["Yarrow"]["bucket"] == "owner"
        assert by_label["Yarrow"]["content_truncated"] is True
        assert by_label["Yarrow"]["content"] == long_note[:200]
        assert by_label["Yarrow"]["content"] != long_note

        assert by_label["Stars"]["bucket"] == "nova"
        assert by_label["Stars"]["source"] == "autonomous"
        assert by_label["Night"]["bucket"] == "dream"
        assert by_label["Reader"]["bucket"] == "other"

        counts = {b["id"]: b for b in raw["buckets"]}
        assert list(counts) == list(pv.BUCKETS)
        assert counts["owner"]["label"] == "Your notes & imports"
        assert counts["owner"]["count"] == 1
        assert counts["nova"]["count"] == 1
        assert counts["dream"]["count"] == 1
        assert counts["other"]["count"] == 1

    @pytest.mark.asyncio
    async def test_a_click_reads_the_whole_note_and_names_the_source(self, nova):
        text = "The whole note, longer than the glass preview. " * 12
        nid = _note(nova, "herbal", "Yarrow", text, "feed:yarrow.md")
        raw = await nova.process_command(json.dumps({
            "command": "knowledge_node", "id": nid,
        }))
        assert raw["content"] == text
        assert raw["source"] == "feed:yarrow.md"
        assert raw["bucket"] == "owner"
        assert raw["bucket_label"] == "Your notes & imports"

    @pytest.mark.asyncio
    async def test_a_domain_filter_still_names_who_wrote_the_remaining_notes(self, nova):
        _note(nova, "herbal", "Yarrow", "Mine.", "chazel")
        _note(nova, "cosmos", "Stars", "Hers.", "autonomous")
        raw = await nova.process_command(json.dumps({
            "command": "knowledge_graph", "domain": "herbal",
        }))
        assert [n["label"] for n in raw["nodes"]] == ["Yarrow"]
        assert raw["nodes"][0]["bucket"] == "owner"
        assert {b["id"]: b["count"] for b in raw["buckets"]}["nova"] == 0
