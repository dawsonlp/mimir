"""Requires MIMIR_HISTORY_TEST_DSN, MIMIR_BASE_URL, pg_dump and pg_restore.

Use a disposable migrated database. The restore drill creates and removes a
separate database on the same instance. Both reads use the public HTTP routes.
"""

import os
import subprocess
from contextlib import contextmanager
from uuid import uuid4

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from mimir.config import get_settings
from mimir.main import app


@contextmanager
def restored_api(dsn, archive, tenant_id, monkeypatch):
    name = f"history_restore_{uuid4().hex}"
    restored_dsn = make_conninfo(dsn, dbname=name)
    # Keep credentials out of process arguments.
    env = dict(os.environ)
    settings = conninfo_to_dict(dsn)
    for key in ("host", "port", "user", "password"):
        if key in settings:
            env[f"PG{key.upper()}"] = settings[key]
    subprocess.run(
        [
            "pg_dump",
            "-Fc",
            "-n",
            "mimirdata",
            "-n",
            "mimir_vectors",
            "-f",
            archive,
            settings["dbname"],
        ],
        env=env,
        check=True,
    )
    with psycopg.connect(dsn, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        try:
            with psycopg.connect(restored_dsn, autocommit=True) as db:
                db.execute("CREATE EXTENSION age")
                db.execute("CREATE EXTENSION vector")
                db.execute(
                    sql.SQL(
                        "ALTER DATABASE {} SET search_path = public, ag_catalog"
                    ).format(sql.Identifier(name))
                )
            subprocess.run(
                ["pg_restore", "--exit-on-error", "-d", name, archive],
                env=env,
                check=True,
            )
            with psycopg.connect(restored_dsn) as db:
                db.execute("SELECT mimirdata.rebuild_tenant_graph(%s)", (tenant_id,))
                # Start a distinct interval for observations made on the restored timeline.
                db.execute(
                    "UPDATE mimirdata.tenant SET graph_revision = graph_revision + 1"
                )
            with monkeypatch.context() as patch:
                patch.setenv("DATABASE_URL", restored_dsn)
                get_settings.cache_clear()
                try:
                    with TestClient(app) as api:
                        yield api
                finally:
                    get_settings.cache_clear()
        finally:
            admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))


def test_historical_graph_commit_rollback_and_restore(tmp_path, monkeypatch):
    dsn = os.getenv("MIMIR_HISTORY_TEST_DSN")
    if not dsn:
        pytest.skip(
            "Set MIMIR_HISTORY_TEST_DSN for the disposable database and restore drill"
        )
    with httpx.Client(base_url=os.environ["MIMIR_BASE_URL"], timeout=15) as api:
        tenant = api.post(
            "/tenants",
            json={
                "shortname": f"hist-{uuid4().hex[:12]}",
                "name": "Historical graph",
                "tenant_type": "experiment",
            },
        )
        tenant.raise_for_status()
        tenant_id = tenant.json()["id"]
        headers = {"X-Tenant-ID": str(tenant_id)}

        def post(path, **kwargs):
            response = api.post(path, headers=headers, **kwargs)
            response.raise_for_status()
            return response.json()

        def artifact(kind, text, **fields):
            return post(
                "/artifacts", json={"artifact_type": kind, "content": text, **fields}
            )["id"]

        def edge(source, target, kind):
            post(
                "/relations",
                json={"source_id": source, "target_id": target, "relation_type": kind},
            )

        def observe():
            return post("/context/history/observations")["as_of"]

        def context(client, instant=None, root=None, policy="full_graph"):
            params = {"policy": policy, "depth": 2}
            if instant:
                params["as_of"] = instant
            return client.post(
                f"/context/{root or original}", headers=headers, params=params
            )

        def source(client, instant=None):
            response = client.get(
                f"/artifacts/{notice}",
                headers=headers,
                params={"as_of": instant} if instant else {},
            )
            response.raise_for_status()
            return response.json()

        try:
            notice = artifact("document", "Notice: Monday.")
            passage = artifact(
                "chunk",
                "Monday",
                parent_artifact_id=notice,
                start_offset=8,
                end_offset=14,
            )
            original = artifact("decision", "Monday")
            replacement = artifact("decision", "Tuesday")
            edge(passage, original, "supports")
            edge(passage, notice, "references")
            assert (
                context(api, "2000-01-01T00:00:00Z").json()["detail"]["code"]
                == "HISTORICAL_VIEW_UNAVAILABLE"
            )

            def insert_supersedes(writer):
                writer.execute(
                    "INSERT INTO mimirdata.relation (tenant_id,source_id,target_id,relation_type) VALUES (%s,%s,%s,'supersedes')",
                    (tenant_id, replacement, original),
                )

            before = context(api).raise_for_status().json()
            with psycopg.connect(dsn) as writer:
                insert_supersedes(writer)
                observe()
                cutoff = (
                    writer.execute("SELECT clock_timestamp()").fetchone()[0].isoformat()
                )
                # Read the live relational evidence on an independent connection.
                incoming = api.get(
                    "/relations", headers=headers, params={"target_id": original}
                )
                assert [
                    r["source_id"] for r in incoming.raise_for_status().json()["items"]
                ] == [passage]
                cited = source(api)
                observe()
                assert context(api, cutoff).raise_for_status().json() == before
                writer.commit()
                writer.execute(
                    "INSERT INTO mimirdata.relation (tenant_id,source_id,target_id,relation_type) VALUES (%s,%s,%s,'references')",
                    (tenant_id, replacement, notice),
                )
                rolled_back_at = observe()
                writer.rollback()
                assert (
                    context(api, rolled_back_at).raise_for_status().json()
                    == context(api).raise_for_status().json()
                )

            expected = {r["artifact"]["id"]: r for r in before["context"]}
            assert set(expected) == {passage, notice}
            assert expected[notice]["distance"] == 2
            span = expected[passage]["artifact"]
            assert (
                cited["content"][span["start_offset"] : span["end_offset"]] == "Monday"
            )
            edge(
                original, notice, "references"
            )  # later shortcut between existing endpoints
            late = artifact("chunk", "Tuesday")
            edge(late, replacement, "supports")
            with psycopg.connect(dsn) as db:
                gap = db.execute("SELECT clock_timestamp()").fetchone()[0].isoformat()
            current_at = observe()
            current = context(api).raise_for_status().json()
            distances = {r["artifact"]["id"]: r["distance"] for r in current["context"]}
            assert distances == {passage: 1, notice: 1, replacement: 1, late: 2}

            def verify(client):
                for instant, supporting_ids in [
                    (rolled_back_at, []),
                    (current_at, [late]),
                ]:
                    evidence = context(client, instant, replacement, "evidence_chain")
                    assert [
                        row["artifact"]["id"]
                        for row in evidence.raise_for_status().json()["context"]
                    ] == supporting_ids
                assert context(client, cutoff).raise_for_status().json() == before
                assert source(client, cutoff) == cited
                assert context(client, current_at).raise_for_status().json() == current
                assert context(client, cutoff, root=late).status_code == 404
                assert (
                    client.get(
                        f"/artifacts/{late}", headers=headers, params={"as_of": cutoff}
                    ).status_code
                    == 404
                )
                unavailable = context(client, gap)
                assert unavailable.status_code == 409
                assert (
                    unavailable.json()["detail"]["code"]
                    == "HISTORICAL_VIEW_UNAVAILABLE"
                )

            verify(api)
            with restored_api(
                dsn, tmp_path / "graph.dump", tenant_id, monkeypatch
            ) as restored:
                verify(restored)
                assert context(restored).raise_for_status().json() == current
                # A recovered database can establish new coverage without
                # certifying timestamps between the backup and restore.
                restored_observation = (
                    restored.post("/context/history/observations", headers=headers)
                    .raise_for_status()
                    .json()["as_of"]
                )
                assert (
                    context(restored, restored_observation).raise_for_status().json()
                    == current
                )
                with psycopg.connect(dsn) as db:
                    between = (
                        db.execute(
                            "SELECT %s::timestamptz + (%s::timestamptz - %s::timestamptz) / 2",
                            (current_at, restored_observation, current_at),
                        )
                        .fetchone()[0]
                        .isoformat()
                    )
                assert context(restored, between).status_code == 409
            with psycopg.connect(dsn) as db:
                db.execute(
                    "UPDATE mimirdata.artifact SET content = %s WHERE tenant_id = %s AND id = %s",
                    ("Repaired notice", tenant_id, notice),
                )
            assert context(api, cutoff).status_code == 409
            assert source(api, observe())["content"] == "Repaired notice"
        finally:
            api.delete(f"/tenants/{tenant_id}").raise_for_status()
