# ADR-002: Kubernetes Isolation Model — Namespace Per Customer Per Environment

**Date:** 2026-11-18
**Status:** Accepted
**Author:** Rampart Engineering Team

## Context

The Rampart platform runs attack simulations against customer infrastructure. Executor and Judge pods must be strongly isolated to prevent cross-customer data leakage, cross-contamination of runs, and lateral movement if a pod is compromised.

## Decision

One namespace per customer per component type:
- `rampart-system` — control plane components (control-plane, scheduler, discovery, credential-proxy, evidence-ledger)
- `rampart-exec-{customer-id}` — Executor pods for each customer
- `rampart-judge-{customer-id}` — Judge pods for each customer

NetworkPolicy default-deny-all with explicit allowlist stubs in Sprint 1; actual rules added in Sprint 6.

## Rationale

1. **Blast radius containment.** If an Executor pod is compromised via prompt injection, it cannot reach another customer's namespace due to NetworkPolicy enforcement at the kernel level (not just application level).

2. **Audit clarity.** Kubernetes audit logs are namespace-scoped. All activity for a customer's execution is in a single namespace, making forensic review tractable.

3. **Resource quotas per customer.** `ResourceQuota` can be applied per namespace, preventing a runaway execution from exhausting cluster resources for other customers.

4. **Pod Security Standards.** The `restricted` pod security profile is enforced at the namespace level via labels. This applies to all pods in the namespace without per-pod configuration.

5. **EKS in ap-south-1.** EKS managed control plane reduces SRE burden. The `ap-south-1` region satisfies data residency requirements for Indian customer data. EKS Anywhere is available for on-premise deployments in Phase 3 without re-platforming.

## Network Policy Design

```
rampart-exec-{cid}  →(port 8443)→  rampart-system   (Executor → Control Plane)
rampart-exec-{cid}  →(port 50051)→ rampart-judge-{cid}  (Executor → Judge gRPC)
rampart-judge-{cid} →(port 8443)→  rampart-system   (Judge → Evidence Ledger)
rampart-system      ←→            rampart-system    (intra-system; restricted)
DENY ALL OTHER      ←→            ANY
```

## Alternatives Considered

**Single namespace with RBAC only:** Rejected. RBAC controls API access but not network traffic. NetworkPolicies require namespace separation to be meaningful.

**Pod-level NetworkPolicy (same namespace):** Rejected. Namespace separation provides defence in depth; if a pod's label is spoofed, namespace-level policies still hold.

**Service mesh (Istio/Linkerd) instead of NetworkPolicy:** Deferred to Phase 3. Service mesh adds operational complexity; NetworkPolicy provides sufficient isolation for Phase 1.

## Consequences

- Namespace proliferation: a 10-customer deployment creates 21 namespaces. Manageable; Kubernetes supports thousands.
- Namespace lifecycle (create/delete per customer onboard/offboard) must be automated in the Control Plane (Sprint 9).
- `kubectl` operations require specifying namespace; developers must use `-n rampart-exec-{cid}` or configure contexts.

## Revisit Trigger

Revisit if the number of concurrent customers exceeds 50 and namespace management overhead becomes material.
