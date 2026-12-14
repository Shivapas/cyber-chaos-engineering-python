# ADR-001: Monorepo over Polyrepo

**Date:** 2026-11-18
**Status:** Accepted
**Author:** Rampart Engineering Team

## Context

The Rampart system comprises six services (executor, judge, control-plane, discovery, credential-proxy, evidence-ledger) and three shared libraries (shared-types, roe-engine, evidence-schema). The team must choose between a monorepo and a polyrepo structure for Phase 1.

## Decision

Adopt a monorepo layout under `rampart/` with clearly bounded service directories.

## Rationale

1. **Shared library single source of truth.** The `shared-types`, `roe-engine`, and `evidence-schema` libraries define Pydantic models and schemas used by multiple services. A monorepo eliminates version skew — all services always import from the same library version at HEAD.

2. **Team scale.** The Phase 1 team is 2 engineers. Polyrepo overhead (cross-repo PRs, library versioning, independent CI pipelines) is not justified at this scale.

3. **Atomic cross-service changes.** A single PR can update a shared schema and all consumers simultaneously, with one CI run validating the entire change.

4. **Future optionality preserved.** Services can be extracted into polyrepos at Phase 3 if they diverge significantly. The `services/` layout mirrors what a polyrepo would look like.

## Alternatives Considered

**Polyrepo:** Each service in its own repository. Rejected because: library versioning requires coordination overhead; cross-service changes require multiple PRs; CI coverage of integration points is harder.

## Consequences

- All CI runs against the full monorepo; build times may increase as the codebase grows.
- Developers must be careful not to create implicit coupling between services beyond the shared libraries.
- Repository permissions are coarser-grained; all engineers have access to all services.

## Revisit Trigger

Revisit at Phase 3 if services require different release cadences, different security perimeters, or if the team grows beyond 6 engineers with distinct service ownership.
