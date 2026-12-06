"""Reconstruct tenant graphs for intervals witnessed on the database clock."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from uuid import UUID

from fastapi import HTTPException
from psycopg import AsyncConnection
from psycopg.errors import QueryCanceled

from mimir.config import get_settings
from mimir.database import get_connection
from mimir.schemas.artifact import ArtifactResponse
from mimir.schemas.graph import PathStep, TraversalResult
from mimir.services.artifact_service import _ARTIFACT_COLUMNS, _row_to_artifact_response


async def observe(tenant_id: int) -> datetime:
    async with get_connection() as conn:
        # Bracket the timestamp with independent statement snapshots. A committed
        # revision change between them requires a new observation.
        await conn.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
        first = await conn.execute(
            "SELECT graph_revision, clock_timestamp() FROM mimirdata.tenant WHERE id = %s",
            (tenant_id,),
        )
        row = await first.fetchone()
        if row is None:
            raise HTTPException(404, "Tenant not found")
        revision, instant = row
        saved = await conn.execute(
            """INSERT INTO mimirdata.graph_observation (tenant_id, revision, first_seen, last_seen)
               SELECT id, graph_revision, %s, %s FROM mimirdata.tenant
               WHERE id = %s AND graph_revision = %s
               ON CONFLICT (tenant_id, revision) DO UPDATE SET
                 first_seen = LEAST(graph_observation.first_seen, excluded.first_seen),
                 last_seen = GREATEST(graph_observation.last_seen, excluded.last_seen)
               RETURNING revision""",
            (instant, instant, tenant_id, revision),
        )
        if await saved.fetchone() is None:
            raise HTTPException(
                409, detail={"code": "GRAPH_CHANGED_DURING_OBSERVATION"}
            )
    return instant


@asynccontextmanager
async def view(
    tenant_id: int, as_of: datetime
) -> AsyncIterator[tuple[AsyncConnection, int]]:
    async with get_connection() as conn:
        # Resolution, traversal and content hydration must see the same removal/repair floor.
        await conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        result = await conn.execute(
            """SELECT o.revision FROM mimirdata.graph_observation o
               JOIN mimirdata.tenant t ON t.id = o.tenant_id
               WHERE o.tenant_id = %s AND o.revision >= t.graph_history_floor
                 AND %s BETWEEN o.first_seen AND o.last_seen""",
            (tenant_id, as_of),
        )
        matches = await result.fetchall()
        if len(matches) != 1:
            raise HTTPException(
                409,
                detail={
                    "code": "HISTORICAL_VIEW_UNAVAILABLE",
                    "as_of": as_of.isoformat(),
                },
            )
        try:
            yield conn, matches[0][0]
        except QueryCanceled as exc:
            raise HTTPException(504, detail={"code": "GRAPH_QUERY_TIMEOUT"}) from exc


async def artifacts(
    conn: AsyncConnection, tenant_id: int, revision: int, ids: list[UUID]
) -> dict[UUID, ArtifactResponse]:
    result = await conn.execute(
        f"""SELECT {_ARTIFACT_COLUMNS} FROM mimirdata.artifact
            WHERE tenant_id = %s AND graph_revision <= %s AND id = ANY(%s::uuid[])""",
        (tenant_id, revision, ids),
    )
    return {row[0]: _row_to_artifact_response(row) for row in await result.fetchall()}


async def traverse(
    conn: AsyncConnection,
    tenant_id: int,
    revision: int,
    root: UUID,
    depth: int,
    relation_types: list[str] | None,
) -> list[TraversalResult]:
    """Breadth-first traversal on eligible edges and vertices; one visit per vertex."""
    settings = get_settings()
    limit = settings.graph_max_result_set
    await conn.execute(
        "SELECT set_config('statement_timeout', %s, true)",
        (f"{settings.graph_query_timeout_seconds}s",),
    )
    paths = {root: []}
    frontier = [root]
    results = []
    for distance in range(1, depth + 1):
        # Each frontier member is already eligible. Check the other endpoint
        # before it can enter the next frontier or count against the budget.
        result = await conn.execute(
            """WITH neighbors AS (
                 SELECT f.id AS parent, r.id AS edge, r.source_id, r.target_id, r.relation_type,
                        CASE WHEN r.source_id = f.id THEN r.target_id ELSE r.source_id END AS child
                 FROM unnest(%s::uuid[]) f(id)
                 JOIN mimirdata.relation r ON (r.source_id = f.id OR r.target_id = f.id)
                 WHERE r.tenant_id = %s AND r.graph_revision <= %s
                   AND (%s::text[] IS NULL OR r.relation_type = ANY(%s::text[]))
               )
               SELECT DISTINCT ON (n.child) n.child, n.parent, n.source_id, n.target_id, n.relation_type
               FROM neighbors n JOIN mimirdata.artifact a ON a.id = n.child
               WHERE a.tenant_id = %s AND a.graph_revision <= %s AND NOT (n.child = ANY(%s::uuid[]))
               ORDER BY n.child, n.parent, n.edge LIMIT %s""",
            (
                frontier,
                tenant_id,
                revision,
                relation_types,
                relation_types,
                tenant_id,
                revision,
                list(paths),
                limit - len(results) + 1,
            ),
        )
        rows = await result.fetchall()
        if len(results) + len(rows) > limit:
            raise HTTPException(
                422, detail={"code": "GRAPH_SCOPE_TOO_LARGE", "limit": limit}
            )
        if not rows:
            break
        frontier = []
        for child, parent, source, target, kind in rows:
            direction = "outgoing" if parent == source else "incoming"
            path = [*paths[parent], PathStep(kind, direction, source, target)]
            paths[child] = path
            frontier.append(child)
            results.append(TraversalResult(child, distance, path))
    return results
