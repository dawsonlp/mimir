# Mímir development plan

**Vision.** An agent can ask “What is the best current picture of reality, and why?” and “What evidence would I have had if I had asked earlier?” Mímir makes the recorded evidence available to that agent and to a person inspecting its answer. The semantic layer draws the conclusion and explains how far the evidence supports it.

This is the current plan for the `dev` checkout, including the scoped-search fix in `858f363` and the Stage 1 historical graph candidate. The owner has confirmed the boundary below. The broader requirements, operating targets, and implementation choices still need review. [Requirements](specifications/requirements.md) · [Architecture](docs/architecture.md)

## The boundary the implementation must preserve

Mímir owns artifact identity, passage locations, directed typed relations, provenance, and retrieval under a stated scope. A passage's parent and offsets locate its words. A `supports` relation records an assertion of support. A `supersedes` relation runs from the replacement to its predecessor and records the author's assertion that one replaces the other. The two decisions keep distinct IDs. Support belongs to the decision it was recorded against.

The semantic layer decides which assertions to rely on, what conflicts remain, and what would justify an answer. It may record a replacement with no justification, add a supporting passage later, or record why an earlier supporting statement was superseded. Each is an independent assertion. Mímir must let the caller distinguish “no support recorded in this view” from “the requested view could not be retrieved completely.” [Data model](docs/data-model.md) · [Relation writes](backend/src/mimir/services/relation_service.py)

## Starting point

| Status | Evidence and consequence for development |
| --- | --- |
| Present in v5.5.1 | PostgreSQL stores artifacts, relations, embeddings, and provenance. AGE projects the per-tenant graph. Search supports text, vectors, similar artifacts, and text/vector fusion with graph scoping. Context returns relation paths. Writes to artifacts, relations, and embeddings create outbox entries in the same transaction. Retain these mechanisms and exercise them through their public interfaces. [Migrations](backend/migrations/versions/) · [Change stream](docs/change-events.md) |
| Verified locally at the scoped-search milestone | Unified search now applies graph and relation eligibility before paging. In the two-passage regression, the only supporting passage appears at limits one and two. The next page is empty and total remains one. A separate client test followed both decisions' citations when both had support. Local runs recorded 163 backend unit tests, 48 search integration tests, and 64 Python client tests passing. The CI workflow includes the live cases. Hosted CI and upgrade verification remain pending. [Scoped search regression](backend/tests/integration/test_graph_scoped_search.py) · [Correction test](clients/python/tests/integration/test_ordinary_correction.py) · [CI](.github/workflows/ci.yaml) |
| Historical graph candidate, verified locally | Migration 009 records per-tenant graph revisions. Context and individual artifact reads accept a timezone-aware `as_of`. Search, relation lists, and vector rankings still describe the current store. [Historical graph service](backend/src/mimir/services/graph_history.py) · [Restore regression](backend/tests/integration/test_historical_graph.py) |

## Stage 1 — Establish a correct, recoverable foundation

### 1. Prove what the caller can observe now and at an earlier date

The live client fixture now exercises the three successive current views below. It keeps the original notice text, the Monday passage at `[0, 28)`, and the Friday proposal at `[29, 72)`. Both passages belong to the notice. Only Monday's passage supports the original decision. The test checks passage IDs, relation IDs, counts, and the cited source spans. The separate historical regression below checks the unsupported replacement and its later support through the context API.

| When recorded | Change to the graph | Expected evidence at that point |
| --- | --- | --- |
| April 1 | The Monday decision and its supporting passage are recorded. | The caller can follow the support relation and resolve the exact words in the notice. |
| April 3 | The Tuesday decision supersedes Monday. The writer supplies no justification. | The caller sees both decisions and the replacement relation. Monday retains its support. A complete lookup of Tuesday's supporting relations returns none. |
| April 5 | A passage supporting Tuesday and its relation are added. | A current lookup resolves Tuesday's citation. An April 4 lookup still exposes the replacement with no recorded support. The new passage needs no link to the old one. |

**Cutoff contract.** At time T, an artifact and each relation in a returned path must have been visible to a fresh database reader at T. A held write demonstrated why sorting by transaction-start `created_at` gives a wrong answer. The candidate orders graph changes with a counter on the tenant row. Each artifact and relation carries its revision. `POST /context/history/observations` records the committed revision on the database clock. Two observations of the same revision establish the graph throughout the closed interval between them. A single observation covers its own instant. Existing data can be read starting at the first observation. This assumes the database clock moves forward and writes go through the installed triggers.

**Caller behavior.** Use the same `as_of` on `POST /context/{id}` and `GET /artifacts/{id}` to follow a citation. Both Python clients expose `observe_graph()`, `get_context(..., as_of=t)`, and `get_artifact(..., as_of=t)`. A proven view with an absent artifact returns 404. A date with insufficient evidence returns 409 with `HISTORICAL_VIEW_UNAVAILABLE`. If a writer commits during an observation and the two revision checks differ, the caller can retry `GRAPH_CHANGED_DURING_OBSERVATION`. A physical update or deletion conservatively invalidates prior views for the affected tenant.

**Observed on December 5.** With a relation write held open, an independent reader saw only the original supporting passage. The historical context and citation reproduced that evidence after commit. A later shortcut changed the current distance from two hops to one. The earlier context kept the two-hop path. A rolled-back relation stayed absent. An artifact stored before migration 009 was readable at its first observation. After a logical restore into a fresh database and an AGE rebuild, the fixture returned the same current context, historical contexts and source citation. [Regression and restore procedure](backend/tests/integration/test_historical_graph.py)

**Repeat the drill.** Use a disposable migrated Compose installation, matching PostgreSQL client utilities on PATH, and a role allowed to create databases. Set `MIMIR_BASE_URL` and `MIMIR_HISTORY_TEST_DSN` to that installation and run `backend/.venv/bin/python -m pytest -q backend/tests/integration/test_historical_graph.py` from the repository root. The drill dumps the authoritative schemas, restores them with AGE and vector installed, rebuilds the fixture tenant's projection, and advances every tenant's revision once before opening the restored API. That last step prevents a new observation from certifying the time between backup and recovery. A multi-tenant restore must rebuild each tenant's projection.

**Next decision.** Observations are explicit. An arbitrary date between different observed revisions can remain unavailable. Measure the fraction of the owner's past-date questions that this answers and the cost of serializing same-tenant writes before adopting the candidate for broader use. The existing AGE current traversal also timed out in a three-hop trial, so examine that case alongside graphs with multiple shortest paths. Historical search, ranking, pagination, and eligibility for embeddings added after the cutoff still require implementation and acceptance tests.

### 2. Protect the integrity of the evidence

Audit existing data for cross-tenant parent, endpoint, and embedding references before tightening constraints. Exercise writes and reads with two tenants. Both Python clients now accept caller-supplied artifact IDs, passage offsets, and position metadata. A live test discards a creation response, retries the ID with the same and conflicting contents, and verifies the original passage and a single creation provenance event. Extend this coverage to simultaneous submissions and interrupted multi-record imports. Compare artifacts, vectors, provenance, and outbox entries after each case. The caller must be able to recover a committed identity or identify the unfinished work. [Python clients](clients/python/src/mimir_client/) · [Artifact writes](backend/src/mimir/services/artifact_service.py)

Agree with the owner on permitted access across scopes, circumstances requiring removal or repair, and what a historical reader can see after such removal. Agree on availability, recovery time, and allowable data loss for the intended installation. Keep those decisions explicit before migrations or release commitments.

### 3. Make retrieval results explainable and repeatable

Use a small corpus with fixed vectors, expected IDs and spans, and a higher-ranking distractor outside the requested graph. Carry the scoped-page regression forward. Compare text, vector, graph, and combined retrieval against known eligible records. Cover ties, offsets beyond the first page, selective scopes, and totals for bounded fusion and similar-artifact searches. Check declared vector metrics against exact reference rankings. Specify what a caller sees when graph or vector retrieval is unavailable, including whether any partial answer is permitted. An unavailable scope must never silently widen a query. [Ranking service](backend/src/mimir/services/search_service.py) · [Search contract](backend/src/mimir/schemas/search.py)

Expose enough retrieval evidence for the caller to inspect a passage, its path, and the contributions that explain its inclusion. Make context hints accurately report relevance filtering and estimated token use. Move the validation tool from its private client and deprecated search call onto the supported client. Run deterministic cases on a fresh installation and an upgrade from the supported baseline. Record corpus size, exact rankings, rows transferred, and latency for comparison in Stage 2. [Context service](backend/src/mimir/services/context_service.py) · [Validation scenarios](tools/validation-scenarios/)

### 4. Demonstrate recovery before releasing the foundation

Restart after acknowledged writes, restore a backup into a fresh instance, and rebuild the graph. Compare IDs, hashes, relation endpoints, vectors, provenance, citations, and current and historical retrieval with the pre-failure record. Measure elapsed time and account for acknowledged writes against the agreed targets.

Exercise the Kafka publisher through an outage, retry, and duplicate delivery. For retained-outbox replay, hold an early transaction open, commit a later sequence, let the consumer checkpoint, then commit the earlier transaction and resume consumption. Compare its rebuilt projection with all committed fixture IDs. Record the versions, configuration, recovery procedure, and observed results. [Graph rebuild](backend/migrations/versions/006_age_graph_projection.up.sql) · [Delivery and replay contract](docs/change-events.md)

**Stage 1 exit.** A maintainer can repeat installation, upgrade, restore, and replay within the agreed operating limits. An agent can retry a write, retrieve the scoped evidence now and at a cutoff, and identify incomplete retrieval. A person can resolve the same citation under the same scope. Publish the evidence, supported range, and limitations with the foundation release.

## Stage 2 — Extend usefulness and reduce cost on a real collection

| Increment | Work and acceptance evidence |
| --- | --- |
| 1. Refresh one collection | Choose a collection its owner needs to query. Bring one existing importer through the supported client. Both scripts currently default to `/api/v1` while the API mounts routes at the root. Verify one source first. Then import twice, interrupt and resume, and change one source. Check identities, offsets, counts, provenance, citations, time to searchable content, and embedding calls for changed and unchanged passages. [File importer](scripts/ingest_file.py) · [ChatGPT importer](scripts/ingest_chatgpt.py) |
| 2. Measure evidence retrieval | Have the owner select representative questions, supporting passages, and plausible distractors. On held-back questions, compare how often each retrieval mode finds the support in the first results and whether each citation resolves. Inspect misses by question type. The semantic consumer assesses the answer drawn from that evidence. |
| 3. Improve efficiency | Profile before changing ranking, paging, or import batching. Semantic search currently fetches full candidate records for sorting in Python. Evaluate database-side ranking and fetching full content for selected hits. Compare query plans, rows and bytes transferred, p50/p95 latency, throughput, and retrieval quality at recorded sizes, concurrency, and graph selectivity. |
| 4. Extend browsing where it helps | Observe a reader following an agent's citation through the passage, parent, and relation. Use task completion and time to decide whether deeper graph navigation, visualization, or ChatUI work earns its place. |

**First Stage 2 milestone.** After refreshing the collection, an agent can answer a real question with evidence a person can still inspect. Compare each increment with the foundation baseline and rerun the Stage 1 suite before shipping it.
