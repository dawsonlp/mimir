"""Verify that an ordinary correction preserves both decisions and their citations."""

import os
from uuid import uuid4

import httpx
import pytest

from mimir_client import MimirSyncClient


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

    def record_decision(day, notice_text):
        sentence = f"The archive opens on {day}."
        notice = agent.create_artifact("document", content=notice_text)
        start = notice_text.index(sentence)
        # The current client reads offsets but only the HTTP API accepts them on create.
        response = reader.post(
            "/artifacts",
            json={
                "artifact_type": "chunk",
                "parent_artifact_id": str(notice.id),
                "content": sentence,
                "start_offset": start,
                "end_offset": start + len(sentence),
            },
        )
        response.raise_for_status()
        passage = agent.get_artifact(response.json()["id"])
        decision = agent.create_artifact("decision", content=f"Open on {day}.")
        agent.create_relation(passage.id, decision.id, "supports")
        return decision, passage, notice

    original = record_decision(
        "Monday",
        "The archive opens on Monday.\nThe archive opening on Friday was proposed.",
    )
    corrected = record_decision("Tuesday", "Correction: The archive opens on Tuesday.")
    old_decision, new_decision = original[0], corrected[0]
    agent.create_relation(new_decision.id, old_decision.id, "supersedes")

    successors = agent.list_relations(
        relation_type="supersedes", target_id=old_decision.id
    )
    assert [r.source_id for r in successors.items] == [new_decision.id]
    for decision, passage, notice in [original, corrected]:
        assert agent.get_artifact(decision.id).content == decision.content
        result = agent.search(
            query="archive",
            artifact_types=["chunk"],
            related_to=decision.id,
            relation_type="supports",
            relation_direction="incoming",
        )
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
