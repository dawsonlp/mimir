# Mímir knowledge store hand-off

Reviewed November 27, 2026 on `dev` at `334f6cb`, one documentation commit after `v5.5.1`. The backend and Python client both declare version 5.5.1.

The November 27 review identified a graph-scoped pagination defect. Commit `858f363` contains the locally verified fix. The live Python client suite now covers a replacement decision without recorded support and a later explicit support relation. Historical traversal across a late relation is still outstanding. The [current development plan](development-plan.md) gives the acceptance cases and release gates.

## Product intent and decisions still open

**Working vision for review.** An agent can store a source passage and a decision based on it, then recover the decision and its supporting passage using words, meaning, and relationships. A person browsing under the same scope can inspect the same records. Both consumers can tell what evidence was used and whether a result is incomplete.

The July specification puts reliability and integrity first, followed by combined retrieval, agent usability, browsing and visualization, and preservation of history. Architect review and human sign-off are pending. The specification files and the larnet notification proposal were already untracked in this checkout. Preserve them when handing work to another checkout. The June roadmap describes the implemented baseline and an earlier priority order. [Draft requirements](specifications/requirements.md) · [Priority order and status](specifications/README.md) · [June roadmap](docs/roadmap.md)

## What is implemented

| Area | What the next maintainer can use |
| --- | --- |
| Knowledge and identity | A tenant owns UUID-addressed artifacts. A document, passage, and decision can each have an identity. Parent and character-offset fields locate a passage within a source. Directed, typed relations express claims such as `derived_from` and `supports`. Source-system IDs, content hashes, and metadata support attribution and import reconciliation. Artifacts are append-only through the API. A correction can be expressed with a new artifact and a `supersedes` relation. Tenant deletion cascades. [Schema migrations](backend/migrations/versions/) |
| Retrieval | FastAPI exposes `POST /search` for weighted English full-text search, vector search, similarity to an existing artifact, and text/vector reciprocal rank fusion. Graph traversal can restrict the eligible artifacts. `POST /context/{artifact_id}` batch-fetches related artifacts and returns relation paths and distances. PostgreSQL stores the records, pgvector stores vectors by embedding type, and triggers project artifacts and explicit relations into per-tenant Apache AGE graphs. A graph rebuild function exists. [Search router](backend/src/mimir/routers/search.py) · [Context service](backend/src/mimir/services/context_service.py) · [Graph projection](backend/migrations/versions/006_age_graph_projection.up.sql) |
| Writes and change delivery | Artifact, relation, and embedding creation write provenance and an outbox event on the same database connection before commit. A separate Kafka publisher retries failed sends and marks publication after acknowledgement. Delivery is at least once. The retained outbox supports operational replay. Local Compose defines PostgreSQL, migration, and API services. Publisher deployment and consumer recovery still need runtime evidence. [Change event contract](docs/change-events.md) · [Compose services](backend/docker-compose.yaml) |
| Clients and applications | Sync and async Python clients resolve tenant shortnames and expose search and context. The separate embedding library supports batching, dimension validation, Ollama, and OpenAI. File and ChatGPT import scripts, a Textual UI, and an LLM chat server exist. The chat server uses its own HTTP client. Treat these as candidates for a current-contract exercise. [Python client](clients/python/) · [Embedding library](semantic/) · [Import scripts](scripts/) · [Chat server](frontends/chatui/servers/chat_echo_server/) |

## Findings from the November 27 baseline

1. **Graph scope can hide a valid match.** The router resolves the graph, requests a page from the ranking service, then filters that page and sets `total` to its remaining length. I exercised the actual router with two ranked records and stubbed retrieval and traversal. Only the second record was in scope. At `limit=1` the router returned zero hits and total zero. At `limit=2` it returned the eligible hit and total one. Relation filtering also uses a limited window, and hybrid fusion reads only twice the requested limit per input regardless of offset. All three affect how an agent interprets an empty page. [Search router](backend/src/mimir/routers/search.py) · [Ranking and fusion](backend/src/mimir/services/search_service.py)
2. **Vector retrieval does work proportional to the candidate set.** The semantic query fetches candidate rows with full artifact content. Python applies the threshold, sorts, counts, and slices. A ten-hit response can therefore move all eligible rows into the API process. Embedding types can declare cosine, L2, or inner product, while unified semantic search always computes cosine similarity. Index definitions alone establish neither ranking correctness nor latency. [Semantic search](backend/src/mimir/services/search_service.py) · [Vector index construction](backend/src/mimir/services/embedding_type_service.py)
3. **Tenant scope and retry behavior need stronger guarantees.** The foreign keys for an artifact's parent, relation endpoints, and an embedding's artifact reference the artifact UUID alone. They do not enforce common tenant ownership. The API accepts a caller-supplied artifact ID and reports duplicate conflicts, but both Python clients omit that ID and the passage offsets from their artifact-create methods. Specify how a caller can reconcile a lost acknowledgement with the stored record. [Migrations 002–004](backend/migrations/versions/) · [Artifact creation](backend/src/mimir/services/artifact_service.py) · [Async client](clients/python/src/mimir_client/client.py) · [Sync client](clients/python/src/mimir_client/sync_client.py)
4. **Agents can receive stronger claims than the service can justify.** Search returns an artifact, score, rank, and overall strategy. The graph path and individual text/vector contributions are lost from the combined result. Context can report that relevance filtering was applied while its implementation is a placeholder. Its token budget assumes 500 tokens per artifact regardless of length. These affect whether an agent can cite a hit or fit it into a context window. [Search response](backend/src/mimir/schemas/search.py) · [Context hints implementation](backend/src/mimir/services/context_service.py)

## Development plan and where to resume

Mímir supplies scoped records, citations, and directed relations. The semantic layer interprets the evidence. Stage 1 verifies that boundary for current and historical reads, then covers integrity, retries, retrieval completeness, and recovery. Stage 2 begins with one collection its owner needs to refresh and query. The current plan distinguishes released behavior, locally verified changes, and work still to do. [Development plan](development-plan.md) · [Draft requirements](specifications/requirements.md)

## Verification on November 27

| Local command, run from the named directory | Result |
| --- | --- |
| `backend` — `.venv/bin/python -m pytest tests/unit -q` | 163 passed, one warning |
| `clients/python` — `.venv/bin/python -m pytest tests/unit -q` | 63 passed |
| `semantic` — `.venv/bin/python -m pytest tests/unit -q` | 48 passed |

The scoped-page check above ran in process with stubbed dependencies. The local Docker socket was unavailable. Full-stack integration, deployed versions, production corpus size, live provider behavior, query plans, Kafka delivery, and restore time remain unverified in this review.
