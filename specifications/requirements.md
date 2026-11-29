# Knowledge Service Requirements

## Purpose

Define the initial product requirements for a reliable knowledge service whose
primary users are agents and whose knowledge can also be browsed and visualized by
people.

## Scope

The service stores knowledge and supports plain-text, vector, and graph retrieval,
individually and in combination. It exposes the same knowledge to machine consumers,
browsing interfaces, and visualizations.

Agent orchestration, model inference, and specific user-interface designs are outside
this initial scope.

## Inputs Consulted

- CTO direction in the 2026-07-16 request
- `docs/requirements.md`
- `docs/architecture.md`
- `docs/search-architecture.md`
- `larnet_infrastructure_proposed_implementation_for_notifications.md`

## Governing Inputs

- Agents are the prime users.
- Combined vector, plain-text, and graph queries are central to the service.
- Reliability is the highest-priority constraint.
- Append-only history is desirable but subordinate to reliability.
- Browsing interfaces and visualizations are supported consumers.

## Requirements

- **REQ-001 — Knowledge storage:** The service must preserve submitted knowledge,
  its identity, and enough source context to retrieve and interpret it later.
- **REQ-002 — Combined retrieval:** A consumer must be able to make one logical
  query that uses plain-text, vector, and graph evidence together. Each form of
  retrieval must also remain usable independently.
- **REQ-003 — Agent-first use:** Machine-facing operations must be predictable,
  structured, bounded, and safe to retry. Errors and incomplete results must be
  explicit.
- **REQ-004 — Traceable results:** Query results must expose their source records
  and enough explanation to determine why they were returned.
- **REQ-005 — Shared knowledge:** Agents, browsing interfaces, and visualizations
  must operate on the same authoritative knowledge and scope rules.
- **REQ-006 — Current and historical evidence.** Mímir must expose the
  in-scope records and typed relationships available now or at a requested
  recording cutoff. A historical traversal may use only records and relations
  already recorded by that cutoff, including supporting passages and their
  source records. A relation entered later between two older records is absent
  from the earlier view.
- The semantic layer uses this evidence to answer the primary question, “What
  is the best current picture of reality, and what supports it?” It can apply
  the same policy to the earlier view to answer what the evidence supported
  then. It owns the interpretation of a replacement and the assessment of
  supporting evidence.

## Governing Constraints

- **CON-001 — Reliability first:** An acknowledged write must not be silently lost.
  Corruption, cross-scope leakage, and partial success presented as complete success
  are unacceptable.
- **CON-002 — Explicit degradation:** If one retrieval mode is unavailable, the
  service must report either a degraded result or a failed query; it must not silently
  omit that mode.
- **CON-003 — Recoverability:** Stored knowledge and required indexes or projections
  must be restorable to a consistent state after failure.
- **CON-004 — Append-only preference:** Knowledge history should be preserved by
  default, but append-only behavior must not prevent correction, repair, recovery,
  or necessary removal.

## Success Criteria

- The same knowledge base can be queried through text, vector, graph, and combined
  retrieval with traceable results.
- A successfully acknowledged write remains available after restart or is recoverable
  without hidden loss.
- Failure testing demonstrates that partial writes and unavailable retrieval modes
  are visible to consumers.
- An agent and a browsing interface can retrieve the same record under the same scope.

## Decisions Made

- Combined retrieval is a product capability, not merely three unrelated query APIs.
- Human-facing access is first-class but does not displace the agent-first contract.
- Reliability takes precedence over strict immutability.
- An ordinary replacement preserves the prior decision and its recorded support.
  The semantic layer can record a directed `supersedes` relation from the new
  decision to the old one even when the new decision has no supporting passage.
  Each decision retains its own evidence. A passage supporting the new decision
  may be added independently. A relation between the passages is optional.

## Decisions Explicitly Deferred

- Component boundaries and deployment topology
- Storage, indexing, graph, and messaging technologies
- Ranking or result-fusion algorithms
- API transports and endpoint shapes
- User-interface and visualization design
- Exact correction, retention, and removal mechanisms

## Open Questions

- What availability, recovery-time, and recovery-point targets define reliability?
- When combined retrieval is degraded, when is a partial result acceptable?
- Under what circumstances may removal or repair override preserved history?
- What user, agent, and knowledge-scope isolation model is required?

## Questions For CTO

- Is the governing priority order in `README.md` correct?
- Is explicit degraded retrieval acceptable, or must combined queries fail closed?
- Which circumstances require administrative deletion or removal for reliability repair?

## Decisions Requested

- Approve or revise the governing priority order.
- Approve the initial scope and success criteria.
- Resolve the three CTO questions above before componentization.

## Recommended Next Step

After human review, define measurable reliability requirements and then componentize
the service without selecting implementation technologies.

## Approval Status

draft

## Architect Review

Pending.

## CTO Review

Pending.

## Sign-Off

### Author

- Signer: Product Owner Agent
- Signer Type: agent
- Role: Requirements author
- Review Perspective: requirements drafting
- Disposition: submitted-for-review
- Summary Notes: Initial short specification submitted for principle review.
- Date: 2026-07-16

### Review Entries

The owner clarified the evidence boundary and historical cutoff in REQ-006. Full specification
review and sign-off are pending.

### CTO Sign-Off

- Signer: CTO (Human)
- Signer Type: human
- Status: pending

### Workflow Status

- Current Status: draft
