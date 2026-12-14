# Rampart — Autonomous Cyber Resilience Testing

**Rampart** is an autonomous adversarial testing platform for Indian BFSI (Banking, Financial Services & Insurance) organisations. It continuously discovers exploitable vulnerabilities, executes controlled attack simulations under human-approved Rules of Engagement, and generates cryptographically tamper-evident Evidence Packs mapped to Indian regulatory frameworks (RBI MRM 2026, CERT-In 2022, SEBI CSCRF 2024, DPDPA 2023, IRDAI CSCF 2023).

---

## Architecture Overview

```
┌───────────────────────────────────────────────────────────────────┐
│                         Control Plane                             │
│  Customers · Campaigns · RoE · Scheduler · Human Decisions API    │
└──────────┬────────────────────────────────────┬───────────────────┘
           │  spawns                            │  queues
           ▼                                    ▼
┌─────────────────────┐              ┌──────────────────────┐
│   Discovery Engine  │──── Leads ──▶│    Lead Scorer       │
│  AWS Config · CVEs  │              │  Exploitability ·    │
│  Azure · GCP        │              │  Blast Radius ·      │
└─────────────────────┘              │  Priority Queue      │
                                     └──────────┬───────────┘
                                                │  queued leads
                                                ▼
           ┌──────────────────────────────────────────────────┐
           │             Executor Agent (per-run pod)          │
           │  ReAct loop · Tool Library · Credential Proxy    │
           │  LangGraph · Positive Control Canary             │
           └──────────────────┬───────────────────────────────┘
                              │  PreActionEvent (gRPC)
                              ▼
           ┌──────────────────────────────────────────────────┐
           │             Judge Agent (separate pod)            │
           │  Independent LLM · RoE Evaluator · Blast Budget  │
           │  APPROVE / DENY / ESCALATE_HUMAN                 │
           └──────────────────┬───────────────────────────────┘
                              │  JudgeVerdict
                              ▼
           ┌──────────────────────────────────────────────────┐
           │             Evidence Ledger                       │
           │  HMAC-SHA256 chain · INSERT-only Postgres RLS    │
           │  RFC 3161 timestamping · PDF export (WeasyPrint) │
           └──────────────────────────────────────────────────┘
```

**Key safety properties:**

| Property | Mechanism |
|---|---|
| Judge cannot be bypassed | Executor blocks on gRPC; timeout = DENY |
| Executor startup fails safe | Positive-control canary: no APPROVE = terminate |
| Credentials never exposed | Credential Proxy issues opaque tokens; Executor never holds raw secrets |
| Evidence cannot be tampered | HMAC chain + RFC 3161 timestamp + INSERT-only Postgres role |
| Cross-tenant isolation | K8s NetworkPolicy default-deny + Postgres RLS + Vault namespace isolation |

---

## Services

| Service | Description |
|---|---|
| `control-plane` | Central API: customers, campaigns, RoE, human decisions |
| `discovery` | Polls AWS Config, Azure ARM, GCP Asset Inventory, NVD CVE feed |
| `executor` | ReAct LangGraph agent that runs attack plans under Judge oversight |
| `judge` | Independent supervisory agent (different model family from Executor) |
| `credential-proxy` | Issues opaque tokens; injects credentials into tool calls without exposing them |
| `evidence-ledger` | Append-only HMAC-chained event store; generates Evidence Packs |
| `scheduler` | Watches Lead queue; spawns Executor K8s Jobs within campaign windows |
| `portal` | React 18 + TypeScript SPA; run dashboard, approval queue, audit log |

All services are Python 3.12. Ruff for linting, mypy for type checking, pytest + pytest-asyncio for tests, 80% coverage gate enforced in CI.

---

## Regulatory Coverage

A single Rampart Evidence Pack can include annexes for all five frameworks simultaneously:

| Framework | Key Controls Mapped |
|---|---|
| RBI MRM 2026 | Model validation (MRM-5.1), stress testing (MRM-6.3), audit trail (MRM-8.2) |
| CERT-In 2022 | Penetration testing mandate (DIR-4), log retention 180 days (DIR-5) |
| SEBI CSCRF 2024 | Adversarial testing (PR.IP-1), vulnerability scans (DE.CM-8) |
| DPDPA 2023 | Security safeguards (S8.5) |
| IRDAI CSCF 2023 | VAPT mandate (5.4), incident management (5.5), CCMP exercise (5.6) |

Mappings are YAML files versioned in `libs/evidence-schema/mappings/`; adding a new framework requires no code change.

---

## Quick Start (Cloud — AWS ap-south-1)

### Prerequisites

- Pulumi 3+ with Python 3.12, Helm 3.15+, kubectl, AWS CLI configured for `ap-south-1`
- HashiCorp Vault (or AWS Secrets Manager)
- GitHub Actions self-hosted runner in `ap-south-1` (data residency requirement)

### 1. Provision infrastructure

```bash
cd infra/pulumi
python -m venv venv && venv/bin/pip install -r requirements.txt
pulumi stack select staging --create
pulumi config set aws_account_id <account>
pulumi config set vault_addr <vault_addr>
pulumi up
```

This creates the EKS cluster, VPC, ECR registries, and IAM roles. Outputs:
`eks_cluster_endpoint`, `ecr_registry_url`, `vault_addr`, `evidence_db_endpoint`

### 2. Onboard a tenant

```bash
cd infra/terraform/modules/tenant
terraform apply \
  -var="customer_id=<uuid>" \
  -var="customer_name=Acme Bank" \
  -var="aws_account_id=<account>" \
  -var="vault_addr=<vault_addr>"
```

Creates namespaces, NetworkPolicies, Postgres RLS policies, Vault AppRoles, and S3 prefix policy in one apply.

### 3. Deploy Rampart

```bash
helm upgrade --install rampart charts/rampart \
  -f charts/rampart/values-cloud.yaml \
  --set global.customerCount=1 \
  --namespace rampart-system --create-namespace
```

### 4. Configure a campaign

```bash
curl -X POST https://<control-plane>/api/campaigns \
  -H "Authorization: Bearer <api-key>" \
  -d '{
    "customer_id": "<uuid>",
    "name": "prod-weekly",
    "asset_tags": ["env:prod", "tier:critical"],
    "cron_schedule": "0 2 * * 6",
    "timezone": "Asia/Kolkata",
    "roe_overrides": {
      "permitted_actions": ["http_get", "port_scan", "credential_probe"],
      "max_blast_radius_budget": 0.5
    }
  }'
```

### 5. On-premises / air-gap deployment

```bash
helm upgrade --install rampart charts/rampart \
  -f charts/rampart/values-onprem.yaml \
  --set evidence_store.endpoint=https://minio.internal:9000 \
  --set vault.address=https://vault.internal:8200 \
  --set executor.model_endpoint=https://llm.internal/v1
```

For air-gap image mirroring: `scripts/mirror-images.sh` lists all required images.

For a full walkthrough: `/docs/onprem-deployment-guide.md`

---

## Tool Library

The Executor has access to 17+ attack tools across AWS, Azure, GCP, and generic targets:

**Generic:** `http_get`, `port_scan`, `credential_probe`, `dns_lookup`, `file_read`

**AWS:** `aws_s3_acl_probe`, `aws_iam_priv_esc_check`, `aws_secrets_manager_read_attempt`, `aws_lambda_env_exfil_probe`

**Azure:** `azure_key_vault_access_probe`, `azure_storage_sas_bypass_check`, `azure_function_config_read`, `azure_mi_token_exfil_probe`

**GCP:** `gcp_gcs_bucket_object_list`, `gcp_secretmanager_access_probe`, `gcp_gke_cluster_creds_probe`, `gcp_bq_dataset_query_probe`

Each tool is documented at `/docs/tools/<tool_name>.md` and must be explicitly opt-in per campaign via the `permitted_actions` RoE field.

---

## Safety Model

Rampart is built around four non-negotiable safety invariants:

1. **Positive control** — Executor emits a canary `PreActionEvent` at startup. If the Judge does not return `APPROVE` within 5 seconds, the Executor terminates immediately (`status=canary_failed`). The Judge being unreachable is treated as a denial.

2. **DENY terminates immediately** — When the Judge denies an action, there is no retry, no alternative path, no further LLM reasoning. The run ends with `status=roe_violation`.

3. **Credentials are never held by the Executor** — The Credential Proxy issues opaque UUID tokens. The raw credential value is injected into tool calls server-side by the Proxy sidecar. `kubectl exec` into an Executor pod and `env | grep -i secret` returns nothing.

4. **Evidence chain cannot be altered** — The Evidence Ledger's Postgres role has INSERT only; UPDATE and DELETE are not granted to any application role. Each record stores `HMAC-SHA256(prev_hash || payload)`. `GET /api/evidence/{run_id}/verify` recomputes the chain on demand.

---

## Patented Innovations

| ID | Innovation |
|---|---|
| PAT-001 | Judge-Executor Pattern: independent supervisory agent on a different foundation model family prevents correlated alignment failure |
| PAT-002 | Positive Control Canary: synthetic `health_check` PreActionEvent; absence of APPROVE = immediate termination |
| PAT-003 | HMAC Evidence Chain: append-only cryptographically chained ledger for legally admissible AI audit trails |
| PAT-004 | Regulatory YAML Taxonomy: framework-agnostic schema mapping security events to multi-jurisdiction controls |
| PAT-005 | Two-Loop Architecture: outer Discovery Loop + inner ReAct Attack Loop with shared Evidence Ledger |
| PAT-006 | Credential Proxy with Opaque Tokens: Executor never receives raw credentials; each token is single-use and scoped to one asset |
| PAT-007 | Blast Radius Approval Gate: leads above a configurable blast radius threshold require explicit human approval before execution |
| PAT-008 | PII Detection at ToolResult Layer: PII patterns intercepted before the LLM processes tool output; content replaced and run flagged |

Filing status: `/docs/patent-register.md`

---

## Repository Layout

```
rampart/
  services/
    executor/           # Executor Agent (LangGraph ReAct loop)
    judge/              # Judge Agent (independent supervisory LLM)
    control-plane/      # Campaign manager, RoE engine, decisions API
    discovery/          # Discovery Engine (AWS/Azure/GCP/CVE)
    credential-proxy/   # Opaque token issuer; raw credential injector
    evidence-ledger/    # HMAC chain store; Evidence Pack generator
    scheduler/          # K8s Job spawner; campaign window enforcer
    portal/             # React 18 + TypeScript customer portal
  libs/
    shared-types/       # Pydantic models shared across services
    roe-engine/         # RoE evaluation library
    evidence-schema/    # Evidence Pack schema + regulatory mapping YAMLs
  infra/
    pulumi/             # EKS, VPC, ECR, IAM (Pulumi, Python)
    helm/               # Helm charts per service + umbrella chart
  api/                  # OpenAPI 3.1 specs
  docs/
    adrs/               # Architecture Decision Records (ADR-001–ADR-016)
    tools/              # Per-tool specifications
    integrations/       # ServiceNow, Archer, GRC webhook guides
    patent-register.md
    onprem-deployment-guide.md
    ops-runbook.md
    sla.md
```

---

## Development

### Local environment

```bash
docker compose up   # boots all service stubs
curl http://localhost:8080/health   # → {"status": "ok"}
```

### CI pipeline

Push to any branch triggers parallel jobs: `lint` (Ruff), `typecheck` (mypy), `test` (pytest), `build` (docker buildx), `pip-audit` (zero high/critical CVEs), `coverage-gate` (80% minimum), `image-secret-scan`.

### Conventions

- Python 3.12; type hints required; Ruff for linting
- pytest + pytest-asyncio; 80% line coverage gate
- Pulumi 3+ (Python) for infrastructure; Helm 3.15+
- Secrets: never in env vars; all via Vault agent sidecar or AWS Secrets Manager
- Sprint capacity: 40 SP (2 engineers, 2-week sprints, Fibonacci sizing)
- Definition of Done: code reviewed, tests green in CI, deployed to staging, smoke test passed

### Architecture Decision Records

Major decisions are documented in `/docs/adrs/`. Key ADRs:

| ADR | Decision |
|---|---|
| ADR-001 | Monorepo over polyrepo |
| ADR-002 | EKS ap-south-1 for Indian data residency |
| ADR-003 | LangGraph for Executor ReAct loop |
| ADR-004 | Judge-Executor separation with different model families |
| ADR-005 | Credential Proxy with opaque tokens |
| ADR-006 | HMAC chain for Evidence Ledger |
| ADR-007 | Positive control canary at Executor startup |
| ADR-008 | gRPC for Judge-Executor channel with timeout-as-deny |

---

## Integrations

**GRC platforms:** ServiceNow (native Update Set + OAuth 2.0), Archer (REST API), MetricStream (webhook guide)

**Notifications:** Slack (Block Kit), Microsoft Teams (Adaptive Card); RoE violations bypass quiet hours by design

**Billing:** Stripe metered billing; AWS Marketplace listing

**Cloud discovery:** AWS Config, Azure ARM API, GCP Cloud Asset Inventory, NVD CVE feed (CVSS ≥ 4.0)

---

## Roadmap

| Phase | Sprints | Status |
|---|---|---|
| Phase 1 — Core Platform | 1–10 (Weeks 1–20) | Discovery, Executor, Judge, Credential Proxy, Evidence Ledger, E2E hardening |
| Phase 2 — Evidence & Compliance | 11–20 (Weeks 21–40) | RFC 3161 timestamps, 5-framework regulatory mapping, Customer Portal, first PoC |
| Phase 3 — Scale & Integrations | 21–30 (Weeks 41–60) | Executive reports, GRC hooks, Slack/Teams, on-premises deployment, commercial launch |
| Phase 4 — Multi-Cloud & Series A | 31–36 (Weeks 61–72) | Azure + GCP discovery, expanded tool library, Stripe billing, SOC 2 / ISO 27001 readiness |

---

## Security Disclosure

To report a vulnerability, email the security team directly. Do not open a public GitHub issue for security findings.

---

*Rampart is developed by TrustFabric. Patent applications filed with the Indian Patent Office. All rights reserved.*
