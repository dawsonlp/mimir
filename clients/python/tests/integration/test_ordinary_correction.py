"""Verify that an ordinary correction preserves both decisions and their citations."""

import os
from uuid import uuid4

import httpx
import pytest

from mimir_client import MimirClient, MimirConflictError, MimirSyncClient


@pytest.fixture
def correction_tenant():
    url = os.environ.get("MIMIR_BASE_URL")
    if not url:
        pytest.skip("Set MIMIR_BASE_URL to run against a migrated test API")
    shortname = f"correction-{uuid4().hex[:12]}"
    with MimirSyncClient(url) as admin:
        tenant = admin.create_tenant(shortname, "Ordinary correction fixture")
        try:
            with (
                MimirSyncClient(url, tenant=shortname) as agent,
                httpx.Client(
                    base_url=url, headers={"X-Tenant-ID": str(tenant.id)}
                ) as reader,
            ):
                yield agent, reader
        finally:
            admin.delete_tenant(tenant.id)


def test_each_decision_keeps_its_own_supporting_passage(correction_tenant):
    agent, reader = correction_tenant

    def record_passage(notice, sentence):
        start = notice.content.index(sentence)
        passage_id = uuid4()
        passage = agent.create_artifact(
            "chunk",
            artifact_id=passage_id,
            parent_artifact_id=notice.id,
            content=sentence,
            start_offset=start,
            end_offset=start + len(sentence),
            position_metadata={},
        )
        assert passage.id == passage_id
        assert passage.position_metadata == {}
        return passage

    def support(decision):
        return agent.list_relations(target_id=decision.id, relation_type="supports")

    monday = "The archive opens on Monday."
    friday = "The archive opening on Friday was proposed."
    original_notice = agent.create_artifact("document", content=f"{monday}\n{friday}")
    original_passage = record_passage(original_notice, monday)
    record_passage(original_notice, friday)
    original = agent.create_artifact("decision", content="Open on Monday.")
    original_support = agent.create_relation(
        original_passage.id, original.id, "supports"
    )

    replacement = agent.create_artifact("decision", content="Open on Tuesday.")
    supersedes = agent.create_relation(replacement.id, original.id, "supersedes")
    successors = agent.list_relations(relation_type="supersedes", target_id=original.id)
    assert [(r.id, r.source_id) for r in successors.items] == [
        (supersedes.id, replacement.id)
    ]
    assert [r.id for r in support(original).items] == [original_support.id]
    absent = support(replacement)
    assert absent.items == [] and absent.total == 0

    tuesday = "The archive opens on Tuesday."
    later_notice = agent.create_artifact("document", content=f"Correction: {tuesday}")
    later_passage = record_passage(later_notice, tuesday)
    # Having the passage and decision in the store still supplies no support edge.
    assert support(replacement).total == 0
    later_support = agent.create_relation(later_passage.id, replacement.id, "supports")
    assert [r.id for r in support(replacement).items] == [later_support.id]
    for decision, passage, notice in [
        (original, original_passage, original_notice),
        (replacement, later_passage, later_notice),
    ]:
        assert agent.get_artifact(decision.id).content == decision.content
        result = agent.search(
            query="archive",
            artifact_types=["chunk"],
            related_to=decision.id,
            relation_type="supports",
            relation_direction="incoming",
        )
        assert result.total == 1
        assert [hit.artifact.id for hit in result.results] == [passage.id]
        citation = result.results[0].artifact
        response = reader.get(f"/artifacts/{citation.parent_artifact_id}")
        response.raise_for_status()
        source = response.json()
        assert source["id"] == str(notice.id)
        assert (
            source["content"][citation.start_offset : citation.end_offset]
            == passage.content
        )


@pytest.mark.asyncio
async def test_reconcile_passage_after_retry(correction_tenant):
    writer, reader = correction_tenant
    notice = writer.create_artifact("document", content="Open on Monday.")
    passage_id = uuid4()
    fields = dict(
        artifact_id=str(passage_id),
        parent_artifact_id=notice.id,
        start_offset=0,
        end_offset=4,
        position_metadata={"page": 1},
    )
    async with MimirClient(str(reader.base_url), tenant=writer.tenant) as client:
        # Ignore the creation response, as a caller that lost its acknowledgement would.
        await client.create_artifact("chunk", content="Open", **fields)
        with pytest.raises(MimirConflictError):
            await client.create_artifact("chunk", content="Open", **fields)
        with pytest.raises(MimirConflictError):
            await client.create_artifact("chunk", content="Shut", **fields)
        stored = await client.get_artifact(passage_id)
        assert (stored.id, stored.parent_artifact_id, stored.content) == (
            passage_id,
            notice.id,
            "Open",
        )
        assert (stored.start_offset, stored.end_offset, stored.position_metadata) == (
            0,
            4,
            {"page": 1},
        )
        events = await client.list_provenance(
            entity_type="artifact", entity_id=passage_id
        )
        assert [(e.entity_id, e.action) for e in events.items] == [
            (passage_id, "create")
        ]


@pytest.mark.asyncio
async def test_clients_read_same_historical_decision(correction_tenant):
    agent, reader = correction_tenant
    original = agent.create_artifact("decision", content="Open on Monday.")
    before = agent.observe_graph()
    replacement = agent.create_artifact("decision", content="Open on Tuesday.")
    agent.create_relation(replacement.id, original.id, "supersedes")
    async with MimirClient(str(reader.base_url), tenant=agent.tenant) as client:
        after = await client.observe_graph()
        for instant, ids in [(before, []), (after, [replacement.id])]:
            context = agent.get_context(
                original.id, policy="direct_relations", as_of=instant
            )
            assert [item.artifact.id for item in context.context] == ids
            assert (
                await client.get_context(
                    original.id, policy="direct_relations", as_of=instant
                )
                == context
            )
            assert await client.get_artifact(
                original.id, as_of=instant
            ) == agent.get_artifact(original.id, as_of=instant)
