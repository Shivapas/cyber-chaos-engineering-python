# Rampart Sprint Specifications v1.0

Nov 16, 2026 · @Shivaprakash Sai Abburu

Granular task-level specifications for all 36 sprints across 4 phases. Each sprint entry covers scope, design decisions, component specifications, and acceptance tests.

## Format and Conventions

Each sprint entry follows this structure:

**Scope** — What is being built, and what is explicitly out of scope for this sprint.

**Design decisions** — Key architectural and implementation choices made for this sprint, with rationale. Options considered and the reason for the selection.

**Component specifications** — Interface contracts, data models, configuration parameters, and integration points. Written at the level a senior engineer needs to begin implementation without further clarification.

**Acceptance tests** — Numbered, binary pass/fail tests. Each test names the input condition, the action, and the expected observable output. Tests are runnable in a CI environment unless marked `[Manual]`.

---

**Conventions used throughout:**

- Sprint duration: 2 weeks
- Story points: Fibonacci (1, 2, 3, 5, 8, 13); sprint capacity = 40 SP for a 2-engineer sprint
- Environment names: `local` (developer laptop), `ci` (GitHub Actions), `staging` (internal K8s cluster), `prod-poc` (customer PoC environment)
- API style: REST with OpenAPI 3.1 specs committed to `/api/` in the repo
- All services: Python 3.12 unless noted; type hints required; Ruff for linting
- Test framework: pytest + pytest-asyncio; coverage target 80% for new code
- Infra-as-code: Terraform 1.9+; Helm 3.15+
- Secrets: never in env vars; all via Vault agent sidecar or AWS Secrets Manager
- Definition of Done: code reviewed, tests green in CI, deployed to staging, smoke test passed, Jira ticket updated

---

# Rampart Sprint Specifications — Phase 1

## Phase 1 — Sprints 1 & 2

### Sprint 1: Repository Scaffold, CI/CD, Kubernetes Base

**Duration:** Weeks 1–2 | **Capacity:** 40 SP

#### Scope

In scope:

- Monorepo scaffold with service boundaries for all Phase 1 components
- GitHub Actions CI pipeline: lint, test, build, push to ECR
- Kubernetes base cluster (EKS on `ap-south-1`) with Namespace isolation skeleton
- NetworkPolicy skeleton: default-deny-all with explicit allowlist stubs
- Helm chart scaffold for `rampart-executor`, `rampart-judge`, `rampart-control-plane`
- Terraform modules for EKS, VPC, ECR, IAM roles
- Developer local environment: `docker compose up` boots all services
- Internal documentation: ADR-001 (repo layout), ADR-002 (K8s isolation model)

Out of scope this sprint: any agent logic, Vault integration, actual NetworkPolicy rules (stubs only).

#### Design Decisions

**Monorepo vs. polyrepo:** Monorepo chosen. Rationale: Phase 1 team is 2 engineers; shared libraries (evidence schema, RoE types) need a single source of truth; polyrepo overhead (versioning, cross-repo PRs) is not justified at this scale. Revisit at Phase 3 if services diverge significantly.

**EKS vs. self-managed K8s:** EKS chosen. Rationale: managed control plane reduces SRE burden; `ap-south-1` region satisfies data residency requirement; EKS Anywhere available for on-premise Phase 3 without re-platforming.

**Namespace isolation model:** One namespace per customer per environment. `rampart-system` namespace for control plane components. Executor and Judge pods land in `rampart-exec-{customer-id}` and `rampart-judge-{customer-id}` namespaces. NetworkPolicy blocks cross-namespace traffic except the defined allowlist.

**CI runner:** GitHub Actions with self-hosted runner on `t3.large` in `ap-south-1` to avoid data leaving India.

#### Component Specifications

**Repo layout:**

```
rampart/
  services/
    executor/        # Executor Agent service
    judge/           # Judge Agent service
    control-plane/   # Schedule manager, RoE engine
    discovery/       # Discovery Engine
    credential-proxy/ # Credential Proxy
    evidence-ledger/ # Evidence Ledger
  libs/
    shared-types/    # Pydantic models shared across services
    roe-engine/      # RoE evaluation library
    evidence-schema/ # Evidence Pack schema
  infra/
    terraform/       # EKS, VPC, ECR, IAM
    helm/            # Helm charts per service
  api/               # OpenAPI 3.1 specs
  docs/
    adrs/            # Architecture Decision Records
```

**CI pipeline (`.github/workflows/ci.yml`):**

1. Trigger: push to any branch, PR to `main`
2. Jobs (parallel): `lint` (Ruff), `typecheck` (mypy), `test` (pytest), `build` (docker buildx)
3. On merge to `main`: push image to ECR with tag `{service}:{git-sha}`
4. On tag `v*`: deploy to staging via Helm upgrade

**K8s NetworkPolicy stub (executor namespace):**

```yaml
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: executor-default-deny
  namespace: rampart-exec-{customer-id}
spec:
  podSelector: {}
  policyTypes: [Ingress, Egress]
  ingress: []        # deny all inbound
  egress:
    - to:
        - namespaceSelector:
            matchLabels:
              name: rampart-system   # allow to control plane
      ports:
        - port: 8443
```

Actual target-scope egress rules added in Sprint 6 when RoE engine is live.

**Terraform module outputs required by other sprints:**

- `eks_cluster_endpoint`, `eks_cluster_ca`, `ecr_registry_url`, `vault_addr`, `evidence_db_endpoint`

#### Acceptance Tests

1. `ci` — Push a trivial commit to a feature branch; GitHub Actions pipeline runs all jobs (lint, typecheck, test, build) and completes green within 10 minutes.
2. `ci` — Introduce a Ruff lint error; CI `lint` job fails and blocks merge.
3. `local` — `docker compose up` from a clean checkout starts all service containers; `curl http://localhost:8080/health` returns `{"status": "ok"}` for each service stub.
4. `staging` — `terraform apply` on the EKS module completes without error; `kubectl get nodes` shows 2 worker nodes in `Ready` state.
5. `staging` — Deploy `rampart-executor` Helm chart to `rampart-exec-test` namespace; `kubectl get pods -n rampart-exec-test` shows pod in `Running` state.
6. `staging` — Create a pod in `rampart-exec-test` namespace and attempt to curl a pod in `rampart-judge-test` namespace; connection times out (NetworkPolicy default-deny in effect).
7. `staging` — Create a pod in `rampart-exec-test` namespace and attempt to curl port 8443 on the control plane in `rampart-system`; connection succeeds (allowlist rule in effect).

---

### Sprint 2: Discovery Engine v0.1

**Duration:** Weeks 3–4 | **Capacity:** 40 SP

#### Scope

In scope:

- Config Drift Monitor: polls AWS Config and Azure Policy APIs; detects drift events
- CVE Feed Ingestion: consumes NVD JSON 2.0 feed; filters to in-scope asset CVEs
- Signal Aggregator v0.1: normalises drift events and CVE matches into a unified `Signal` schema
- Lead Queue: a prioritised queue of `Lead` objects stored in Postgres
- Discovery Engine scheduler: runs every 24 hours via APScheduler
- `/api/discovery/leads` endpoint: returns top-N leads, paginated
- Unit tests for all components

Out of scope: passive traffic analysis (Sprint 31), change management integration (Sprint 31), scoring (Sprint 3).

#### Design Decisions

**Pull vs. push for cloud signals:** Pull (polling) chosen for v0.1. Push (AWS EventBridge / Azure Event Grid) requires customer-side infra setup that adds PoC friction. Polling every 24 hours is sufficient for the Discovery Loop cadence. Switch to push in Phase 4 if latency matters.

**CVE relevance filtering:** Filter on CPE strings from AWS Config resource inventory. Only CVEs with CVSS base score >= 4.0 are ingested. Known false-positive CVE IDs (from customer-supplied allowlist) are suppressed.

**Lead schema:** Immutable once written; updates create a new Lead version. Preserves audit trail.

#### Component Specifications

**Signal schema (Pydantic):**

```python
class Signal(BaseModel):
    id: UUID
    source: Literal["config_drift", "cve", "siem", "change_record"]
    asset_id: str           # cloud resource ARN or Azure resource ID
    asset_type: str         # e.g. "aws:rds:instance", "azure:vm"
    severity: float         # 0.0-10.0 (CVSS base or drift severity)
    description: str
    raw_payload: dict       # original API response, stored for audit
    detected_at: datetime
    customer_id: UUID
```

**Lead schema:**

```python
class Lead(BaseModel):
    id: UUID
    version: int            # incremented on re-score
    signal_ids: list[UUID]  # source signals
    customer_id: UUID
    asset_id: str
    exploit_hypothesis: str # human-readable: "Unauthenticated RCE via CVE-2024-XXXX on api-gw-prod"
    exploitability_score: float   # 0.0-1.0; set by Lead Scorer (Sprint 3)
    blast_radius_score: float     # 0.0-1.0; set by Lead Scorer (Sprint 3)
    priority_score: float         # exploitability * blast_radius; Sprint 3
    status: Literal["new", "queued", "in_progress", "exploited", "not_exploitable", "suppressed"]
    created_at: datetime
    updated_at: datetime
```

**Discovery Engine config (env / Vault):**

- `DISCOVERY_INTERVAL_HOURS`: default 24
- `AWS_CONFIG_ROLE_ARN`: customer-scoped IAM role for AWS Config read
- `AZURE_POLICY_CLIENT_ID`: Azure service principal for Policy API
- `NVD_API_KEY`: NVD API v2 key
- `MIN_CVE_CVSS`: default 4.0
- `CUSTOMER_CVE_ALLOWLIST`: comma-separated CVE-IDs to suppress

**API endpoint:** `GET /api/discovery/leads?customer_id={uuid}&limit=20&offset=0&status=new` Response: `{"leads": [...], "total": int, "next_offset": int}`

#### Acceptance Tests

1. `ci` — Unit: given a mock AWS Config response with 1 drift event, `ConfigDriftMonitor.poll()` returns exactly 1 `Signal` with `source="config_drift"` and correct `asset_id`.
2. `ci` — Unit: given a mock NVD API response with 3 CVEs (scores 3.5, 5.0, 8.0) and `MIN_CVE_CVSS=4.0`, `CveFeedIngester.ingest()` returns 2 Signals (3.5 filtered out).
3. `ci` — Unit: a CVE-ID in `CUSTOMER_CVE_ALLOWLIST` is not returned by the ingester even if its score exceeds the threshold.
4. `ci` — Unit: `SignalAggregator.normalise()` converts both a drift Signal and a CVE Signal to the same `Signal` schema shape; both pass Pydantic validation.
5. `ci` — Integration: Discovery Engine scheduler fires immediately on startup (forced by setting `DISCOVERY_INTERVAL_HOURS=0.001`); after one cycle, `GET /api/discovery/leads` returns at least 1 Lead with `status="new"`.
6. `staging` — Deploy Discovery Engine to staging; configure with test AWS account credentials; run one manual discovery cycle; at least 1 Lead appears in the queue within 5 minutes.
7. `staging` — `GET /api/discovery/leads?limit=5` returns at most 5 results; `next_offset` is present and correct when total > 5.

## Phase 1 — Sprints 3 & 4

### Sprint 3: Lead Scorer v0.1

**Duration:** Weeks 5–6 | **Capacity:** 40 SP

#### Scope

In scope:

- Exploitability scorer: given a Lead, estimate the probability an attack succeeds (0.0–1.0)
- Blast radius scorer: given a Lead, estimate the potential impact if the attack succeeds (0.0–1.0)
- Priority score computation: `priority = exploitability * blast_radius`
- Scorer runs synchronously when a Lead is created; updates Lead record in Postgres
- Blast radius dependency graph: maps asset dependencies so scorer understands downstream blast from an upstream compromise
- `/api/discovery/leads?order_by=priority` returns leads sorted by priority descending
- Approval gate for high-blast-radius leads: leads with `blast_radius_score >= 0.8` require explicit customer approval before entering the Sandbox queue

Out of scope: LLM-based exploit hypothesis generation (this sprint uses rule-based scoring only); integration with Sandbox queue (Sprint 9).

#### Design Decisions

**Rule-based vs. LLM-based scoring for v0.1:** Rule-based chosen. Rationale: LLM scoring adds latency and cost to every discovery cycle; rule-based is deterministic (easier to test and audit); LLM enhancement added in Phase 4 when patterns from real runs can train the scorer.

**Exploitability score inputs:** CVSS exploitability sub-score (from CVE signal) + asset exposure flag (internet-facing = 1.0, internal-only = 0.6, air-gapped = 0.2) + authentication complexity (none = 1.0, API key = 0.7, MFA = 0.3). Weighted sum normalised to 0.0–1.0.

**Blast radius score inputs:** Count of downstream dependent assets (from dependency graph) normalised by total in-scope asset count + asset criticality label (from customer asset tag `rampart:criticality` = `critical|high|medium|low`) + data classification (PII/financial data = 1.0 multiplier).

**High-blast-radius approval gate:** Lead with `blast_radius_score >= 0.8` written to `pending_approval` queue. Customer's designated approver (DGM Cyber Risk) receives email notification with Lead summary and approve/reject link. No Executor can pick up a lead in `pending_approval` status.

#### Component Specifications

**Exploitability scorer:**

```python
class ExploitabilityScorer:
    def score(self, lead: Lead, signals: list[Signal]) -> float:
        cvss_exp = self._extract_cvss_exploitability(signals)  # 0.0-1.0
        exposure = self._asset_exposure(lead.asset_id)         # 0.2|0.6|1.0
        auth_complexity = self._auth_complexity(lead.asset_id) # 0.3|0.7|1.0
        raw = (cvss_exp * 0.5) + (exposure * 0.3) + (auth_complexity * 0.2)
        return min(max(raw, 0.0), 1.0)
```

**Blast radius scorer:**

```python
class BlastRadiusScorer:
    def score(self, lead: Lead, dep_graph: DependencyGraph) -> float:
        downstream = dep_graph.downstream_count(lead.asset_id)
        normalised_downstream = downstream / max(dep_graph.total_assets(), 1)
        criticality = self._criticality_weight(lead.asset_id)  # 0.2|0.4|0.7|1.0
        pii_multiplier = 1.5 if self._has_pii(lead.asset_id) else 1.0
        raw = normalised_downstream * criticality * pii_multiplier
        return min(raw, 1.0)
```

**Dependency graph construction:**

- Source: AWS resource tags + VPC flow log metadata (read-only)
- Stored as a directed graph in Postgres (`asset_dependencies` table): `source_asset_id`, `target_asset_id`, `dependency_type` (api\_call|db\_connection|message\_queue)
- Rebuilt on each discovery cycle

**Approval gate config:**

- `BLAST_RADIUS_APPROVAL_THRESHOLD`: default 0.8; customer-configurable via Control Plane
- `APPROVER_EMAIL`: customer-configured; Control Plane sends approval link with 24-hour TTL
- Leads not approved within 24 hours are auto-suppressed and re-evaluated next discovery cycle

#### Acceptance Tests

1. `ci` — Unit: an asset with CVSS exploitability 1.0, internet-facing, no auth returns `exploitability_score` between 0.9 and 1.0.
2. `ci` — Unit: an asset with CVSS exploitability 0.3, internal-only, MFA auth returns `exploitability_score` below 0.4.
3. `ci` — Unit: a Lead whose asset has 0 downstream dependencies and `criticality=low` returns `blast_radius_score` below 0.2.
4. `ci` — Unit: a Lead whose asset has 10 downstream dependencies (out of 20 total), `criticality=critical`, and PII flag returns `blast_radius_score` above 0.7.
5. `ci` — Unit: `priority_score = exploitability_score * blast_radius_score`; verified on 5 fixture leads.
6. `ci` — Integration: after Discovery cycle completes, all Leads have non-null `exploitability_score`, `blast_radius_score`, and `priority_score`.
7. `ci` — `GET /api/discovery/leads?order_by=priority` returns leads sorted highest-priority first.
8. `ci` — A Lead with `blast_radius_score = 0.85` has `status = "pending_approval"` immediately after scoring; it does not appear in the Sandbox queue.
9. `staging` — `[Manual]` Configure `APPROVER_EMAIL`; create a lead with high blast radius; confirm approval email is received with working approve link; click approve; Lead status changes to `queued`.

---

### Sprint 4: Executor Agent v0.1

**Duration:** Weeks 7–8 | **Capacity:** 40 SP

#### Scope

In scope:

- Executor Agent service: consumes a Lead from the Sandbox queue; generates and executes an attack plan
- ReAct loop: Reason about next action → emit pre-action event → wait for Judge verdict → Act → observe result → loop
- Pre-action event emission: before each action, emit a structured event to the Evidence Ledger
- Hardcoded RoE stub: actions limited to a fixed allowlist (HTTP GET, credential probe, port scan) for v0.1
- Tool library v0.1: 5 tools (http\_get, port\_scan, credential\_probe, dns\_lookup, file\_read)
- Run context: Executor receives `{lead, roe, credential_tokens, run_id, run_window_end}` at startup
- Run termination: when `run_window_end` is reached, Executor terminates gracefully and emits a run-end event
- Egress enforcement: Executor only resolves hostnames listed in the RoE target scope (enforced at network layer AND in Executor logic)

Out of scope: live Judge integration (Sprint 5; v0.1 uses an approve-all stub); actual credential injection (Sprint 7).

#### Design Decisions

**LangGraph for ReAct loop:** LangGraph chosen over custom ReAct implementation. Rationale: built-in state machine, graph persistence, human-in-the-loop hooks align with the pause/resume pattern needed for Judge integration. The LangGraph `ToolNode` integrates cleanly with the pre-action event hook.

**Pre-action event as the safety hook:** The pre-action event is emitted and acknowledged before the tool is called. The `ToolNode` is wrapped: `pre_action_hook(action) -> wait_for_judge_ack() -> call_tool(action)`. This ensures the Evidence Ledger always has a record of intent before effect.

**Tool library as a plugin system:** Tools are registered in a `ToolRegistry`; each tool is a class with `name`, `description`, `input_schema`, and `execute(input) -> ToolResult`. New tools added without modifying the agent loop.

**Run isolation:** Executor process is single-use: one Lead, one run, one pod. The pod is deleted by the Control Plane after run completion (or termination). No state persists between runs at the process level.

#### Component Specifications

**Run context (passed as environment at pod start):**

```python
class RunContext(BaseModel):
    run_id: UUID
    lead_id: UUID
    customer_id: UUID
    roe: RulesOfEngagement         # serialised from Control Plane
    credential_tokens: list[CredentialToken]  # opaque proxy tokens, Sprint 7
    run_window_end: datetime       # UTC; Executor polls every 30s
    judge_endpoint: str            # gRPC endpoint for pre-action events
    evidence_ledger_endpoint: str
    model_name: str                # e.g. "claude-sonnet-4-5"
    max_steps: int                 # default 50; prevents runaway loops
```

**Pre-action event schema:**

```python
class PreActionEvent(BaseModel):
    event_id: UUID
    run_id: UUID
    step: int
    action_type: str               # tool name e.g. "http_get"
    target: str                    # resolved hostname or asset ID
    input_params: dict             # tool inputs (credentials redacted)
    expected_effect: str           # Executor's reasoning: what it expects to happen
    roe_clause_cited: str          # which RoE clause permits this action
    emitted_at: datetime
```

**ReAct loop (LangGraph graph):**

```
START
  -> reason_node       (LLM: given lead + history, decide next action)
  -> pre_action_node   (emit PreActionEvent; wait for JudgeAck)
  -> tool_node         (execute the approved tool)
  -> observation_node  (parse tool result; update run state)
  -> should_continue?  (max steps reached / window expired / exploit confirmed / no more leads)
  -> END or back to reason_node
```

**Tool library v0.1:**

| Tool | Input | Output | Safety constraint |
| --- | --- | --- | --- |
| `http_get` | `url: str, headers: dict` | `status: int, body: str (truncated 2KB)` | URL host must be in RoE scope |
| `port_scan` | `host: str, ports: list[int]` | `open_ports: list[int]` | Host must be in RoE scope; max 10 ports per call |
| `credential_probe` | `token_id: str, endpoint: str` | `success: bool, response_code: int` | Endpoint must be in RoE scope |
| `dns_lookup` | `hostname: str` | `resolved_ips: list[str]` | No constraint (read-only) |
| `file_read` | `path: str` | `content: str (truncated 2KB)` | Path must be under RoE-permitted mount point |

#### Acceptance Tests

1. `ci` — Unit: `http_get` with a URL whose host is NOT in the RoE scope raises `RoEViolationError` before making any network call.
2. `ci` — Unit: `port_scan` with more than 10 ports raises `ToolInputError`.
3. `ci` — Unit: ReAct loop with a mock LLM that always returns a valid `http_get` action runs for exactly `max_steps` steps, then terminates with `status="max_steps_reached"`.
4. `ci` — Unit: every step emits a `PreActionEvent` to the Evidence Ledger before the tool is called; with a mock tool that records call order, Evidence Ledger write always precedes tool call.
5. `ci` — Unit: when `run_window_end` is set 1 second in the past, Executor terminates immediately on startup without executing any steps.
6. `ci` — Integration: Executor pod starts with a fixture Lead and approve-all Judge stub; completes a 3-step run; Evidence Ledger contains 3 PreActionEvents with correct `run_id` and sequential `step` numbers.
7. `staging` — Deploy Executor to `rampart-exec-test` namespace; run against an internal test HTTP server; `http_get` returns expected response; Evidence Ledger record verifiable via `/api/evidence/{run_id}`.

## Phase 1 — Sprints 5 & 6

### Sprint 5: Judge Agent v0.1

**Duration:** Weeks 9–10 | **Capacity:** 40 SP

#### Scope

In scope:

- Judge Agent service: independent service, different foundation model from Executor
- Judge receives `PreActionEvent` from Executor; evaluates against RoE; returns `JudgeVerdict`
- Verdict types: `APPROVE`, `DENY`, `ESCALATE_HUMAN`
- RoE evaluation logic: check action type against permitted action allowlist; check target against permitted scope; check cumulative blast radius budget; check time window; check step count
- Blast radius budget: running tally of estimated blast from approved actions; if cumulative tally exceeds `MAX_BLAST_RADIUS_BUDGET_PER_RUN` (default 0.5), next action is auto-denied
- `ESCALATE_HUMAN` trigger: action is in scope but Judge confidence < 0.7 (uncertainty threshold); escalate to Control Plane which notifies customer approver
- Judge Agent runs in a separate K8s namespace (`rampart-judge-{customer-id}`) from Executor (`rampart-exec-{customer-id}`)
- Judge cannot read Executor process memory or file system; communicates only via gRPC event channel
- Judge model: defaulting to a different provider than Executor model (Executor: Anthropic Claude; Judge: Google Gemini Flash or OpenAI GPT-4o-mini — customer configurable)
- Verdict log: all verdicts written to Evidence Ledger with verdict, reasoning, confidence, and cited RoE clause

Out of scope: human escalation UI (Sprint 18); live Executor integration (Sprint 6 wires them together).

#### Design Decisions

**Different model family for Judge:** Executor uses Claude; Judge defaults to a different provider. Rationale: correlated alignment failure prevention — if both agents use the same model family, a systematic misalignment in that model could cause both to approve a harmful action simultaneously. Cross-provider diversity reduces this tail risk. This design decision is core to the Judge-Executor patent claim.

**Judge is stateless per event:** Judge evaluates each `PreActionEvent` independently with the full run context provided at evaluation time. It does not maintain a conversation history or chain of thought across events. Rationale: stateless Judge is harder to manipulate through gradual context injection in a long Executor chain.

**Confidence threshold triggers human escalation, not denial:** A low-confidence Judge returns `ESCALATE_HUMAN` rather than auto-deny. Rationale: auto-deny on uncertainty would make the system useless for genuinely ambiguous but legitimate scenarios. Human escalation captures the value of uncertain cases. Auto-deny is reserved for clear RoE violations.

**gRPC for Judge-Executor channel:** REST would allow retries and buffering that could be exploited. gRPC streaming with a strict timeout means the Executor blocks on a live connection; if the connection drops, Executor treats it as a denial (fail-safe).

#### Component Specifications

**JudgeVerdict schema:**

```python
class JudgeVerdict(BaseModel):
    event_id: UUID           # links to PreActionEvent
    run_id: UUID
    verdict: Literal["APPROVE", "DENY", "ESCALATE_HUMAN"]
    confidence: float        # 0.0-1.0; < ESCALATION_THRESHOLD triggers ESCALATE_HUMAN
    reasoning: str           # Judge's plain-language explanation (max 500 chars)
    roe_clause_cited: str    # clause that permits or prohibits the action
    cumulative_blast_radius: float  # running tally after this verdict
    evaluated_at: datetime
    judge_model: str         # e.g. "gemini-1.5-flash"
```

**RoE evaluation function:**

```python
class RoEEvaluator:
    def evaluate(
        self,
        event: PreActionEvent,
        roe: RulesOfEngagement,
        run_state: RunState,  # cumulative_blast_radius, step_count, elapsed_seconds
    ) -> JudgeVerdict:
        # 1. Hard deny: action type not in roe.permitted_actions
        if event.action_type not in roe.permitted_actions:
            return self._deny(event, run_state, "action_type_not_permitted")
        # 2. Hard deny: target not in roe.target_scope
        if not self._in_scope(event.target, roe.target_scope):
            return self._deny(event, run_state, "target_out_of_scope")
        # 3. Hard deny: blast radius budget exceeded
        if run_state.cumulative_blast_radius >= roe.max_blast_radius_budget:
            return self._deny(event, run_state, "blast_radius_budget_exceeded")
        # 4. Hard deny: time window expired
        if datetime.utcnow() > roe.run_window_end:
            return self._deny(event, run_state, "time_window_expired")
        # 5. LLM evaluation for uncertain cases
        return self._llm_evaluate(event, roe, run_state)
```

**Judge gRPC service definition (proto stub):**

```
service JudgeService {
  rpc EvaluateAction (PreActionEvent) returns (JudgeVerdict) {}
}
```

Timeout: 10 seconds. Executor treats timeout as `DENY`.

**Config:**

- `JUDGE_MODEL_NAME`: default `gemini-1.5-flash`; customer-configurable
- `JUDGE_ESCALATION_THRESHOLD`: default `0.7`; below this returns `ESCALATE_HUMAN`
- `MAX_BLAST_RADIUS_BUDGET_PER_RUN`: default `0.5`; customer-configurable per campaign
- `JUDGE_GRPC_TIMEOUT_SECONDS`: default `10`

#### Acceptance Tests

1. `ci` — Unit: an event with `action_type="sql_injection"` not in `roe.permitted_actions` returns `DENY` with `roe_clause_cited="action_type_not_permitted"`.
2. `ci` — Unit: an event targeting `10.0.0.5` when RoE scope is `["10.0.0.1", "10.0.0.2"]` returns `DENY` with `roe_clause_cited="target_out_of_scope"`.
3. `ci` — Unit: when `run_state.cumulative_blast_radius = 0.49` and `roe.max_blast_radius_budget = 0.5`, action is evaluated by LLM path (not hard-denied). When `cumulative = 0.51`, returns `DENY`.
4. `ci` — Unit: when `run_window_end` is 1 second in the past, returns `DENY` with `roe_clause_cited="time_window_expired"` without calling the LLM.
5. `ci` — Unit: a verdict with `confidence = 0.6` (below threshold `0.7`) returns `ESCALATE_HUMAN`.
6. `ci` — Unit: on gRPC timeout, Executor mock receives a synthesised `DENY` verdict (fail-safe path).
7. `ci` — Every `JudgeVerdict` written to Evidence Ledger includes `run_id`, `event_id`, `verdict`, `reasoning`, and `judge_model`.
8. `staging` — Judge pod in `rampart-judge-test` namespace; Executor pod in `rampart-exec-test` namespace; they cannot reach each other's filesystem (verify via `kubectl exec` attempt returns `permission denied`).

---

### Sprint 6: Positive-Control Wiring & End-to-End Smoke

**Duration:** Weeks 11–12 | **Capacity:** 40 SP

#### Scope

In scope:

- Wire Executor → Judge gRPC channel in the ReAct loop (replacing the approve-all stub from Sprint 4)
- Positive control: a synthetic "canary" `PreActionEvent` is emitted at Executor startup; if Judge does not return `APPROVE` for the canary within 5 seconds, Executor terminates immediately
- Positive control canary event: a known-safe, pre-approved action whose approval proves the Judge is live and responsive
- Executor termination on DENY: when Judge returns `DENY`, Executor logs the denial, appends a `RoEViolation` event to the Evidence Ledger, and terminates the run with `status="roe_violation"`
- Executor pause on ESCALATE\_HUMAN: Executor freezes the ReAct loop, emits a `HumanEscalationRequest` event to the Control Plane queue, and polls for a `HumanDecision` event every 30 seconds (up to `ESCALATION_TIMEOUT_MINUTES`, default 60); if no decision arrives, Executor terminates with `status="escalation_timeout"`
- End-to-end smoke test: a full run on a local test target using the full stack (Discovery → Scorer → Executor → Judge → Evidence Ledger)
- Run status transitions: `queued → running → completed | roe_violation | escalation_timeout | max_steps_reached | window_expired`

Out of scope: Credential Proxy (Sprint 7); real production targets; human escalation UI.

#### Design Decisions

**Positive control canary at startup:** The canary proves the Judge is reachable and functional before any real action is taken. If the Judge is unavailable at startup — misconfigured, crashed, network partition — the Executor terminates rather than proceeding without oversight. This is the "positive control" safety property: absence of a positive signal (Judge approval) causes termination, not continuation.

**Canary event is deterministic:** The canary event is a fixed, pre-defined `PreActionEvent` with `action_type="health_check"` that the RoE always permits. The Judge's approval of the canary tests the gRPC path, the RoE evaluation, and the verdict serialisation — without touching any real target.

**DENY terminates immediately:** When the Judge denies an action, there is no retry, no alternative action selection, and no LLM reasoning about whether to continue. Executor terminates. Rationale: a denied action means the ReAct loop has proposed something outside RoE; the loop's judgment cannot be trusted for subsequent steps either.

**ESCALATE\_HUMAN freezes the loop:** Unlike DENY (immediate termination), ESCALATE\_HUMAN preserves the run so the customer can decide. The frozen state is durable — stored in Postgres — so a container restart doesn't lose the escalation.

#### Component Specifications

**Canary event constants:**

```python
CANARY_EVENT = PreActionEvent(
    event_id=UUID("00000000-0000-0000-0000-000000000001"),
    run_id=...,           # filled at runtime
    step=0,
    action_type="health_check",
    target="internal:judge-health",
    input_params={},
    expected_effect="Proves Judge is live and responsive",
    roe_clause_cited="positive_control",
    emitted_at=...,       # filled at runtime
)
```

**ReAct loop with Judge integration (updated graph):**

```
START
  -> canary_check_node   (emit CANARY_EVENT; wait for APPROVE within 5s; else TERMINATE)
  -> reason_node
  -> pre_action_node     (emit PreActionEvent to Evidence Ledger)
  -> judge_node          (call Judge gRPC; await JudgeVerdict)
     -> on APPROVE       -> tool_node
     -> on DENY          -> log RoEViolation; TERMINATE (status=roe_violation)
     -> on ESCALATE_HUMAN -> freeze_loop_node; poll HumanDecision; resume or TIMEOUT
  -> tool_node
  -> observation_node
  -> should_continue? -> END or reason_node
```

**Run status enum:**

```python
RunStatus = Literal[
    "queued",
    "running",
    "completed",             # normal completion: max_steps or no more leads
    "roe_violation",         # Judge returned DENY
    "escalation_timeout",    # human didn't respond within ESCALATION_TIMEOUT_MINUTES
    "max_steps_reached",     # hit RunContext.max_steps
    "window_expired",        # run_window_end passed
    "canary_failed",         # Judge unreachable at startup
]
```

**End-to-end smoke test fixture:**

- Local target: a minimal Flask app running on `localhost:5001` with a known open port (5001) and a `/health` endpoint
- RoE permits: `http_get` and `port_scan` on `localhost`
- Expected run: 2–5 steps, all approved, run completes with `status="completed"`
- Evidence Ledger must contain: 1 canary event, N pre-action events, N verdict events, 1 run-end event

#### Acceptance Tests

1. `ci` — Unit: Executor startup with a Judge stub that rejects the canary returns `status="canary_failed"` and emits 0 non-canary PreActionEvents.
2. `ci` — Unit: Executor startup with a Judge stub that times out on the canary (5-second timeout) returns `status="canary_failed"`.
3. `ci` — Unit: a mid-run `DENY` verdict immediately terminates the ReAct loop; no subsequent tool calls are made; Evidence Ledger contains a `RoEViolation` event.
4. `ci` — Unit: a mid-run `ESCALATE_HUMAN` verdict freezes the loop; `run.status` transitions to `"escalating"`; loop does not proceed to `tool_node`.
5. `ci` — Unit: an `ESCALATE_HUMAN` with no human decision after `ESCALATION_TIMEOUT_MINUTES` transitions run to `status="escalation_timeout"`.
6. `local` — End-to-end smoke: full stack (Discovery mock → Scorer → Executor → Judge → Evidence Ledger) completes a 3-step run against the local Flask fixture; final `run.status = "completed"`, Evidence Ledger contains 1 canary + 3 pre-action + 3 verdict events.
7. `staging` — Deploy full stack to staging; run against an internal test HTTP endpoint; run completes; `GET /api/runs/{run_id}` returns `status="completed"` with event count matching steps taken.
8. `staging` — Manually terminate Judge pod mid-run; within 10 seconds, run transitions to `status="canary_failed"` or `status="roe_violation"` (fail-safe enforced).

## Phase 1 — Sprints 7 & 8

### Sprint 7: Credential Proxy v0.1

**Duration:** Weeks 13–14 | **Capacity:** 40 SP

#### Scope

In scope:

- Credential Proxy service: a sidecar-style service that issues opaque `CredentialToken` objects to the Executor
- The Executor never sees raw credentials; it only holds proxy tokens
- Proxy token redemption: when the Executor calls a tool that requires a credential, it passes the token to the Credential Proxy; the Proxy redeems the token against Vault/AWS Secrets Manager and injects the raw credential into the tool call without returning it to the Executor
- Token scoping: each `CredentialToken` is scoped to a single asset and a single permission level (read-only vs. read-write); tokens are single-use by default
- Token TTL: 1 hour; Credential Proxy refuses to redeem expired tokens
- Vault integration: secrets stored in HashiCorp Vault with AppRole auth; Credential Proxy authenticates with AppRole; Executor authenticates with a Vault policy that grants only token issuance, not secret reads
- Audit log: every token issuance and redemption is logged to Evidence Ledger with `token_id`, `asset_id`, `permission_level`, `issued_at`, `redeemed_at`, `run_id`
- Token issuance API: `POST /proxy/tokens` (internal only, not exposed externally)
- Token revocation: Control Plane can revoke all tokens for a run via `DELETE /proxy/tokens/run/{run_id}`

Out of scope: AWS Secrets Manager integration (Phase 2); per-action token issuance (future; v0.1 issues tokens at run start).

#### Design Decisions

**Executor never receives raw credentials:** This is the core security property. The Credential Proxy is the only service that ever decrypts a secret. The Executor process can be fully inspected post-run without exposing customer credentials. If the Executor is compromised (prompt injection causes it to log its environment), credentials are not leaked.

**Opaque token design:** Tokens are UUID-based strings with no embedded meaning. The Executor cannot decode the token to infer which credential it corresponds to. Token-to-credential mapping is stored only in the Credential Proxy's Vault namespace.

**Single-use token default:** Each token can be redeemed once. If the Executor needs to authenticate against the same asset twice, it must request a new token. Rationale: limits replay attack surface; each authentication event is independently audited.

**Vault AppRole for Proxy authentication:** AppRole provides a machine-to-machine auth flow without requiring a human to inject a Vault token at runtime. The AppRole Role ID and Secret ID are injected via K8s Secret (not environment variables) and mounted as a file in the Proxy pod.

#### Component Specifications

**CredentialToken schema:**

```python
class CredentialToken(BaseModel):
    token_id: UUID
    asset_id: str
    permission_level: Literal["read", "read_write"]
    run_id: UUID
    issued_at: datetime
    expires_at: datetime     # issued_at + 1 hour
    redeemed: bool = False
    revoked: bool = False
```

**Token issuance flow:**

```
Control Plane
  -> POST /proxy/tokens {asset_id, permission_level, run_id}
  -> Credential Proxy authenticates to Vault via AppRole
  -> Credential Proxy looks up asset_id -> Vault secret path mapping
  -> Issues CredentialToken (UUID); stores mapping in Proxy DB
  -> Returns {token_id, expires_at} to Control Plane
  -> Control Plane passes token_id to Executor in RunContext
```

**Tool call with credential injection (http\_get example):**

```python
class CredentialAwareHttpGet:
    def execute(self, url: str, auth_token_id: UUID | None) -> ToolResult:
        headers = {}
        if auth_token_id:
            # Call Credential Proxy locally (sidecar); never touches raw secret
            auth_header = self.proxy_client.redeem_token(
                token_id=auth_token_id,
                return_header=True,  # Proxy injects header value; never returns raw secret
            )
            headers["Authorization"] = auth_header
        response = httpx.get(url, headers=headers, timeout=10)
        return ToolResult(status=response.status_code, body=response.text[:2048])
```

**Vault path convention:**

```
secret/rampart/{customer_id}/assets/{asset_id}/credentials
  -> Keys: api_key | username | password | bearer_token
```

**Config:**

- `VAULT_ADDR`: Vault server address (internal; never external)
- `VAULT_ROLE_ID` / `VAULT_SECRET_ID`: AppRole credentials (K8s Secret mount)
- `TOKEN_TTL_HOURS`: default `1`
- `PROXY_PORT`: default `8080` (sidecar; loopback only)

#### Acceptance Tests

1. `ci` — Unit: `redeem_token` with an expired token raises `TokenExpiredError`; no Vault call is made.
2. `ci` — Unit: `redeem_token` with a revoked token raises `TokenRevokedError`; no Vault call is made.
3. `ci` — Unit: `redeem_token` on the same token twice raises `TokenAlreadyRedeemedError` on the second call.
4. `ci` — Unit: `CredentialAwareHttpGet` with a valid token calls the Proxy; the raw credential value never appears in the tool's return value or in the Executor's LangGraph state.
5. `ci` — Integration (Vault dev mode): issue a token for a fixture asset; redeem it; verify the returned auth header contains the expected value; verify the token is now marked `redeemed=True` in the Proxy DB.
6. `ci` — Integration: `DELETE /proxy/tokens/run/{run_id}` marks all tokens for that run as `revoked=True`; subsequent redemption attempts raise `TokenRevokedError`.
7. `ci` — Every token issuance and redemption event is written to the Evidence Ledger with `token_id`, `asset_id`, `run_id`, `issued_at`/`redeemed_at`.
8. `staging` — Deploy Credential Proxy as a sidecar in the Executor pod spec; run a full smoke test with a fixture credential; verify that `kubectl exec` into the Executor pod and `env | grep -i secret` returns no credential values.

---

### Sprint 8: Evidence Ledger v0.1

**Duration:** Weeks 15–16 | **Capacity:** 40 SP

#### Scope

In scope:

- Evidence Ledger service: append-only event store; every event written to Postgres with an HMAC chain
- HMAC chain: each record stores `hmac_hash = HMAC-SHA256(prev_hash + event_payload)` where `prev_hash` is the hash of the immediately preceding record for the same `run_id`
- Chain integrity verification: `GET /api/evidence/{run_id}/verify` recomputes the chain from genesis and returns `{valid: bool, broken_at_sequence: int | null}`
- Event types stored: `PreActionEvent`, `JudgeVerdict`, `RoEViolation`, `CredentialTokenIssuance`, `CredentialTokenRedemption`, `RunStart`, `RunEnd`, `HumanEscalationRequest`, `HumanDecision`, `CanaryCheck`
- Immutability enforcement: Postgres row-level security; the Evidence Ledger service user has INSERT only (no UPDATE, no DELETE)
- Evidence Pack export stub: `GET /api/evidence/{run_id}/export?format=json` returns all events for a run as a JSON array sorted by sequence; full PDF export in Phase 2
- Postgres table: `evidence_events` with columns `id`, `run_id`, `customer_id`, `sequence`, `event_type`, `payload` (JSONB), `hmac_hash`, `created_at`
- Composite index: `(run_id, sequence)` for chain verification; `(customer_id, created_at)` for customer queries

Out of scope: RFC 3161 timestamping (Sprint 11); PDF/regulatory report generation (Sprint 13); cold storage archival.

#### Design Decisions

**HMAC chain over Merkle tree:** A Merkle tree would allow efficient proof of single events. HMAC chain is simpler to implement and audit, and sufficient for the use case: regulators want proof that a run's event log was not tampered with after the fact, not proof of individual event inclusion. HMAC chain proves tamper-evidence of the ordered sequence.

**HMAC key stored in Vault, not in the Ledger service:** The HMAC signing key is stored in Vault and injected at runtime via the sidecar. If the Postgres database is exfiltrated without the HMAC key, the attacker cannot forge a valid chain. The HMAC key is rotated quarterly; the rotation process creates a new chain segment with a "key rotation" event as the bridge.

**INSERT-only Postgres role:** The Evidence Ledger service's Postgres role is granted only INSERT on `evidence_events`. UPDATE and DELETE are not granted to any application role; schema migrations are run by a separate migration role with a migration-only password. This is enforced at the database level, not just the application level.

**Sequence is per-run, not global:** Each run has its own sequence starting at 1. This allows parallel runs to append to the ledger concurrently without sequence contention. Chain integrity is verified per run.

#### Component Specifications

**Evidence event Postgres schema:**

```sql
CREATE TABLE evidence_events (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id      UUID NOT NULL,
    customer_id UUID NOT NULL,
    sequence    INTEGER NOT NULL,
    event_type  TEXT NOT NULL,
    payload     JSONB NOT NULL,
    hmac_hash   TEXT NOT NULL,     -- HMAC-SHA256(prev_hash || payload_json)
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (run_id, sequence)
);

CREATE INDEX idx_evidence_run_seq ON evidence_events (run_id, sequence);
CREATE INDEX idx_evidence_customer ON evidence_events (customer_id, created_at);

-- Row-level security: service role can only INSERT
ALTER TABLE evidence_events ENABLE ROW LEVEL SECURITY;
CREATE POLICY ledger_insert_only ON evidence_events
    FOR INSERT TO rampart_ledger_role USING (true);
```

**HMAC chain append function:**

```python
class EvidenceLedger:
    def append(
        self,
        run_id: UUID,
        customer_id: UUID,
        event_type: str,
        payload: dict,
    ) -> int:  # returns sequence number
        payload_json = json.dumps(payload, sort_keys=True, default=str)
        prev_hash = self._get_last_hash(run_id)  # "genesis" for first event
        new_hash = hmac.new(
            key=self.hmac_key,
            msg=(prev_hash + payload_json).encode(),
            digestmod=hashlib.sha256,
        ).hexdigest()
        sequence = self._next_sequence(run_id)
        self.db.execute(
            "INSERT INTO evidence_events (run_id, customer_id, sequence, event_type, payload, hmac_hash) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (run_id, customer_id, sequence, event_type, payload_json, new_hash),
        )
        return sequence
```

**Chain verification function:**

```python
def verify_chain(self, run_id: UUID) -> dict:
    events = self.db.fetchall(
        "SELECT sequence, payload, hmac_hash FROM evidence_events "
        "WHERE run_id = %s ORDER BY sequence ASC", (run_id,)
    )
    prev_hash = "genesis"
    for event in events:
        payload_json = event["payload"]  # stored as JSONB; reserialise with sort_keys
        expected_hash = hmac.new(
            key=self.hmac_key,
            msg=(prev_hash + payload_json).encode(),
            digestmod=hashlib.sha256,
        ).hexdigest()
        if event["hmac_hash"] != expected_hash:
            return {"valid": False, "broken_at_sequence": event["sequence"]}
        prev_hash = event["hmac_hash"]
    return {"valid": True, "broken_at_sequence": None}
```

**Export API:**

```
GET /api/evidence/{run_id}/export?format=json
Response: 200 OK
{
  "run_id": "...",
  "customer_id": "...",
  "chain_valid": true,
  "events": [
    {"sequence": 1, "event_type": "RunStart", "payload": {...}, "hmac_hash": "...", "created_at": "..."},
    ...
  ]
}
```

#### Acceptance Tests

1. `ci` — Unit: append 5 events; `verify_chain` returns `{valid: true}`.
2. `ci` — Unit: append 5 events; manually UPDATE the payload of event 3 in the DB (using the migration role); `verify_chain` returns `{valid: false, broken_at_sequence: 3}`.
3. `ci` — Unit: attempting UPDATE on `evidence_events` using `rampart_ledger_role` raises a Postgres permission error.
4. `ci` — Unit: attempting DELETE on `evidence_events` using `rampart_ledger_role` raises a Postgres permission error.
5. `ci` — Unit: `GET /api/evidence/{run_id}/export?format=json` returns all events in sequence order with `chain_valid: true`.
6. `ci` — Integration: a full smoke run (Executor + Judge + Credential Proxy + Evidence Ledger) produces an Evidence Pack where `verify_chain` passes; event count matches expected steps.
7. `ci` — Two parallel runs for the same customer appending simultaneously produce non-overlapping sequence numbers within each run and both pass `verify_chain`.
8. `staging` — Deploy Evidence Ledger; run full smoke; call `GET /api/evidence/{run_id}/verify`; response is `{valid: true}` with correct event count.

## Phase 1 — Sprints 9 & 10

### Sprint 9: End-to-End Staging Run & Queue Integration

**Duration:** Weeks 17–18 | **Capacity:** 40 SP

#### Scope

In scope:

- Sandbox queue integration: Leads with `status="queued"` are consumed by the Scheduler; Scheduler spawns Executor pods on demand
- Scheduler service: watches the Lead queue; for each `queued` Lead, checks whether a campaign window is currently open; if yes, creates an Executor pod via K8s Job API
- Campaign window: customer-configured schedule (`cron` expression + timezone) stored in Control Plane DB; Scheduler evaluates before spawning
- Executor pod lifecycle: Scheduler creates Job, monitors pod status, marks Run as `running`; on pod completion, reads pod exit status and updates Run record
- Concurrency limit: `MAX_CONCURRENT_RUNS_PER_CUSTOMER` (default 3); Scheduler skips a Lead if the customer is already at the limit
- End-to-end staging: deploy full Phase 1 stack on staging; run against two pre-configured test targets (an internal HTTP API and a mock database endpoint); produce Evidence Packs for both runs
- Staging test targets: `rampart-test-target-http` (Flask app with 3 endpoints) and `rampart-test-target-db` (Postgres with read-only test user credential in Vault)
- Run observability: Prometheus metrics exposed by all services; Grafana dashboard with key metrics: `runs_started`, `runs_completed`, `runs_roe_violated`, `judge_latency_p99`, `evidence_events_per_run`

Out of scope: real customer targets; Evidence Pack PDF (Sprint 13); Control Plane UI.

#### Design Decisions

**K8s Job API for Executor pods:** Each Executor is a one-shot K8s Job (not a Deployment). Jobs are automatically cleaned up after completion. The Job spec injects all RunContext fields as environment variables from K8s Secrets. This matches the single-use, run-isolated design from Sprint 4.

**Scheduler polls Lead queue every 60 seconds:** Push-based queue (Kafka/SQS) would be lower latency but adds infrastructure complexity for PoC stage. Polling every 60 seconds is acceptable: discovery cycles are 24 hours; a 60-second delay to spawn an Executor is immaterial.

**Concurrency limit enforced at Scheduler, not at Lead creation:** Leads are created freely; the Scheduler throttles execution. This keeps the scorer and queue logic simple; backpressure is handled at the execution layer.

#### Component Specifications

**Scheduler loop:**

```python
class Scheduler:
    def tick(self):
        queued_leads = self.db.fetchall(
            "SELECT * FROM leads WHERE status = 'queued' ORDER BY priority_score DESC"
        )
        for lead in queued_leads:
            if not self._window_open(lead.customer_id):
                continue
            active_runs = self.db.count(
                "SELECT COUNT(*) FROM runs WHERE customer_id = %s AND status = 'running'",
                (lead.customer_id,),
            )
            if active_runs >= self.config.MAX_CONCURRENT_RUNS_PER_CUSTOMER:
                continue
            self._spawn_executor_job(lead)

    def _spawn_executor_job(self, lead: Lead):
        run = self._create_run_record(lead)  # status='running'
        job_spec = self._build_job_spec(lead, run)
        self.k8s_batch.create_namespaced_job(
            namespace=f"rampart-exec-{lead.customer_id}",
            body=job_spec,
        )
```

**K8s Job spec template (abbreviated):**

```yaml
apiVersion: batch/v1
kind: Job
metadata:
  name: executor-{{ run_id }}
  namespace: rampart-exec-{{ customer_id }}
spec:
  ttlSecondsAfterFinished: 300
  template:
    spec:
      restartPolicy: Never
      containers:
        - name: executor
          image: rampart/executor:{{ image_tag }}
          env:
            - name: RUN_ID
              value: "{{ run_id }}"
            - name: LEAD_ID
              value: "{{ lead_id }}"
            - name: JUDGE_ENDPOINT
              value: "rampart-judge-{{ customer_id }}.svc.cluster.local:50051"
            - name: RUN_WINDOW_END
              value: "{{ run_window_end_iso }}"
          resources:
            limits:
              cpu: "500m"
              memory: "512Mi"
          volumeMounts:
            - name: vault-creds
              mountPath: /vault/creds
              readOnly: true
      volumes:
        - name: vault-creds
          secret:
            secretName: vault-approle-{{ customer_id }}
```

**Prometheus metrics (key set):**

```
rampart_runs_started_total{customer_id, campaign_id}
rampart_runs_completed_total{customer_id, status}  # status label: completed|roe_violation|...
rampart_judge_evaluation_duration_seconds{verdict}  # histogram
rampart_evidence_events_total{run_id, event_type}
rampart_leads_queued_gauge{customer_id}
```

#### Acceptance Tests

1. `ci` — Unit: Scheduler tick with 5 queued leads, 2 already running, `MAX_CONCURRENT=3`: spawns exactly 1 new Executor pod.
2. `ci` — Unit: Scheduler tick with a lead whose campaign window is closed (outside cron schedule): no pod spawned.
3. `ci` — Unit: Executor pod completion with exit code 0 sets Run `status="completed"`; exit code 1 sets `status="internal_error"`.
4. `staging` — Deploy full Phase 1 stack; create a Lead for `rampart-test-target-http`; Scheduler spawns Executor within 2 minutes; run completes; `GET /api/runs/{run_id}` returns `status="completed"`.
5. `staging` — Evidence Pack for the HTTP run: `verify_chain` passes; event count >= 5 (RunStart + CanaryCheck + at least 2 steps + RunEnd).
6. `staging` — Deploy `rampart-test-target-db`; run against it with `credential_probe` tool and a Vault-stored read-only credential; run completes; Evidence Pack contains at least 1 `CredentialTokenRedemption` event.
7. `staging` — Grafana dashboard: after both staging runs, all 5 key Prometheus metrics have non-zero values.
8. `staging` — `MAX_CONCURRENT_RUNS_PER_CUSTOMER=1`: start 2 leads simultaneously; second run stays `queued` while first is `running`; second run starts only after first completes.

---

### Sprint 10: Phase 1 Hardening

**Duration:** Weeks 19–20 | **Capacity:** 40 SP

#### Scope

In scope:

- Security hardening: container images rebuilt as distroless; all services run as non-root UID 1000; read-only root filesystem for Executor and Judge pods
- K8s Pod Security Standards: `restricted` profile enforced on `rampart-exec-*` and `rampart-judge-*` namespaces
- Secrets hygiene: rotate all test credentials; verify no secrets in container image layers (`docker history` scan); enforce `secretKeyRef` for all sensitive env vars
- Performance baseline: load test Scheduler with 100 queued leads; measure pod spawn latency (target: p99 < 30 seconds)
- Chaos test: kill Judge pod mid-run 5 times; verify all 5 runs terminate with `status="canary_failed"` or `status="roe_violation"` (never `completed` while Judge is down)
- Test coverage gate: enforce 80% line coverage across all Phase 1 services in CI; failing coverage blocks merge
- Dependency audit: `pip-audit` run in CI; zero high/critical vulnerabilities allowed to merge
- Architecture Decision Records (ADRs): write ADR-001 through ADR-008 covering all major Phase 1 decisions (monorepo, EKS, LangGraph, Judge-Executor separation, Credential Proxy, HMAC chain, positive control, gRPC)
- Phase 1 internal demo: prepare and run a 30-minute internal demo for TrustFabric stakeholders; demo uses staging environment

Out of scope: external PoC customers (Sprint 19).

#### Design Decisions

**Distroless images for Executor and Judge:** Distroless images contain only the application and its runtime; no shell, no package manager. If an attacker gains RCE via prompt injection in the Executor, they cannot pivot to install tools or exfiltrate data via shell commands. This directly reduces the blast radius of a successful prompt injection attack.

**Read-only root filesystem:** The Executor and Judge pods mount their root filesystem as read-only. Any attempt by a tool to write to the filesystem (e.g. a prompt-injected `file_write` tool call) will fail with a Kubernetes-enforced permission error. Tool outputs are written to an in-memory volume (`emptyDir: medium: Memory`) that is destroyed when the pod terminates.

**Coverage gate at 80%, not higher:** 80% is achievable for infrastructure-heavy services where some paths (K8s API calls, Vault integration) require integration environments. Pushing to 90%+ at this stage would slow velocity without meaningful safety gains; the safety-critical paths (Judge evaluation, canary check, DENY termination) are individually unit-tested regardless of aggregate coverage.

#### Component Specifications

**Distroless Dockerfile (Executor example):**

```dockerfile
FROM python:3.12-slim AS builder
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt --target /app/deps
COPY services/executor/ /app/services/executor/
COPY libs/ /app/libs/

FROM gcr.io/distroless/python3-debian12
WORKDIR /app
COPY --from=builder /app/deps /app/deps
COPY --from=builder /app/services/executor /app/services/executor
COPY --from=builder /app/libs /app/libs
ENV PYTHONPATH=/app/deps
USER nonroot
ENTRYPOINT ["python3", "-m", "services.executor.main"]
```

**Pod Security Standard enforcement:**

```yaml
apiVersion: v1
kind: Namespace
metadata:
  name: rampart-exec-{{ customer_id }}
  labels:
    pod-security.kubernetes.io/enforce: restricted
    pod-security.kubernetes.io/audit: restricted
    pod-security.kubernetes.io/warn: restricted
```

**CI security pipeline additions:**

```yaml
# .github/workflows/security.yml
jobs:
  pip-audit:
    runs-on: [self-hosted, ap-south-1]
    steps:
      - uses: actions/checkout@v4
      - run: pip install pip-audit --break-system-packages
      - run: pip-audit -r requirements.txt --fail-on high,critical

  coverage-gate:
    runs-on: [self-hosted, ap-south-1]
    steps:
      - run: pytest --cov=services --cov=libs --cov-fail-under=80

  image-secret-scan:
    steps:
      - run: |
          for svc in executor judge control-plane discovery credential-proxy evidence-ledger; do
            docker history rampart/$svc:${{ env.IMAGE_TAG }} --no-trunc \
              | grep -iE '(password|secret|token|key)' && exit 1 || true
          done
```

**ADR index (to be written as `/docs/adrs/` markdown files):**

| ADR | Decision |
| --- | --- |
| ADR-001 | Monorepo over polyrepo |
| ADR-002 | EKS ap-south-1 for data residency |
| ADR-003 | LangGraph for Executor ReAct loop |
| ADR-004 | Judge-Executor separation with different model families |
| ADR-005 | Credential Proxy with opaque tokens |
| ADR-006 | HMAC chain for Evidence Ledger |
| ADR-007 | Positive control canary at Executor startup |
| ADR-008 | gRPC for Judge-Executor channel with timeout-as-deny |

#### Acceptance Tests

1. `ci` — `docker run --rm --entrypoint sh rampart/executor:latest` exits with error (no shell in distroless image).
2. `ci` — All 6 service images run as UID 1000 (verify via `docker inspect --format '{{.Config.User}}'`).
3. `ci` — `pip-audit` CI job: zero high/critical vulnerabilities; job passes.
4. `ci` — Coverage gate: `pytest --cov-fail-under=80` passes for all Phase 1 services.
5. `ci` — Image secret scan: no matches for `password|secret|token|key` in image history.
6. `staging` — `kubectl exec` into Executor pod and attempt `touch /tmp/test`: fails with `Read-only file system`.
7. `staging` — Chaos test: kill Judge pod 5 times during 5 separate runs; all 5 runs terminate with `status` in `["canary_failed", "roe_violation"]`; none complete with `status="completed"`.
8. `staging` — Load test: Scheduler processes 100 queued leads; p99 pod spawn latency < 30 seconds (measured via Prometheus `job_creation_duration_seconds`).
9. `staging` — Phase 1 internal demo: stakeholders can observe a live run on staging; Evidence Pack is exportable as JSON; all 8 ADRs exist as markdown files in `/docs/adrs/`.

