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

# Rampart Sprint Specifications — Phase 3

## Phase 3 — Sprints 21–24

### Sprint 21: IRDAI Cyber Security Framework Mapping

**Duration:** Weeks 41–42 | **Capacity:** 40 SP

#### Scope

In scope:

- IRDAI Cyber Security Framework 2023 (IRCF): map Rampart evidence events to the 5 pillars (Governance, Identify, Protect, Detect, Respond & Recover)
- IRDAI mapping YAML file: `irdai_cscf_2023.yaml` following the standard schema
- IRDAI-specific controls: Sections 5.4 (Vulnerability Assessment and Penetration Testing), 5.5 (Security Incident Management), 5.6 (Cyber Crisis Management Plan)
- IRCF control 5.4 maps to completed Rampart runs (evidence of VAPT); IRCF 5.5 maps to `IncidentDetected` events; IRCF 5.6 maps to the existence of a completed run with an Evidence Pack (proof the CCMP was exercised)
- Insurance-specific asset classification: `asset_type` values extended with `insurance_policy_system`, `claims_processing_system`, `actuarial_model`; these are mapped to higher-criticality weights in the blast radius scorer
- IRDAI annex in Evidence Pack PDF: rendered with IRCF pillar grouping (matches IRDAI examination structure)
- Full regulatory coverage: a customer can now configure all 5 frameworks (`RBI_MRM_2026`, `CERT-In_2022`, `SEBI_CSCRF_2024`, `DPDPA_2023`, `IRDAI_CSCF_2023`) and receive a single consolidated Evidence Pack covering all five

Out of scope: automated IRDAI submission portal integration.

#### Design Decisions

**IRDAI pillar grouping in PDF follows IRDAI examination format:** IRDAI examiners use the 5-pillar structure during regulatory inspections. Presenting evidence in the same structure reduces the examiner's work and positions Rampart as "examination-ready." This is a deliberate positioning decision, not merely a formatting preference.

#### Component Specifications

**IRDAI CSCF 2023 mapping YAML (excerpt):**

```yaml
framework: IRDAI_CSCF_2023
version: "1.0"
effective_date: "2023-01-01"
pillars: [Governance, Identify, Protect, Detect, Respond_Recover]
controls:
  - id: IRDAI-5.4
    pillar: Protect
    title: "VAPT — Vulnerability Assessment and Penetration Testing"
    description: "Regulated entities must conduct VAPT at least annually; critical systems quarterly."
    satisfied_by:
      - event_type: RunEnd
        condition: "run.status == 'completed'"
    partial_if:
      - condition: "campaign.interval_days > 90 AND asset.criticality == 'critical'"
        note: "Run interval exceeds quarterly requirement for critical assets."

  - id: IRDAI-5.5
    pillar: Respond_Recover
    title: "Security Incident Management"
    description: "Incidents must be detected, reported, and managed per documented procedures."
    satisfied_by:
      - event_type: IncidentDetected
        condition: "True"
    partial_if:
      - condition: "NOT incident_reported_to_cert_in"
        note: "Rampart detected an incident; CERT-In notification is a manual step."
```

**Extended asset type weights (blast radius scorer update):**

```python
ASSET_CRITICALITY_WEIGHTS = {
    # existing
    "critical": 1.0, "high": 0.7, "medium": 0.4, "low": 0.2,
    # insurance-specific overrides (always mapped to critical weight)
    "insurance_policy_system": 1.0,
    "claims_processing_system": 1.0,
    "actuarial_model": 0.9,
}
```

#### Acceptance Tests

1. `ci` — `irdai_cscf_2023.yaml` passes schema validation.
2. `ci` — Unit: a completed run against a `critical` asset with `campaign.interval_days=30` maps IRDAI-5.4 as `satisfied`.
3. `ci` — Unit: a completed run against a `critical` asset with `campaign.interval_days=100` maps IRDAI-5.4 as `partial` with the interval note.
4. `ci` — Unit: a run with an `IncidentDetected` event maps IRDAI-5.5 as `satisfied`.
5. `ci` — Unit: an `insurance_policy_system` asset gets blast radius weight `1.0`.
6. `ci` — Unit: a customer with all 5 frameworks produces an Evidence Pack with 5 regulatory annex sections.
7. `staging` — Evidence Pack PDF with IRDAI annex: pillar grouping matches the 5 IRCF pillars in order.
8. `staging` — Customer configured with all 5 frameworks: Evidence Pack PDF contains 5 annex sections; all render without errors.

---

### Sprint 22: Executive Cyber Risk Report

**Duration:** Weeks 43–44 | **Capacity:** 40 SP

#### Scope

In scope:

- Executive Summary Report: a separate, board-level PDF generated monthly (or on demand) summarising all runs for the past 30 days
- Report sections: Risk Posture Score (0–100 composite), Run Summary Table (runs, outcomes, avg steps), Top 5 Findings (highest-priority completed exploits), Regulatory Compliance Dashboard (all configured frameworks, % satisfied), Trend chart (risk score over last 6 months)
- Risk Posture Score: `100 - (sum of priority_scores of exploited leads / max possible) * 100`; a score of 100 = no exploits; 0 = all high-priority assets exploited
- Monthly schedule: EventBridge rule fires on the 1st of each month at 06:00 IST; report generated and emailed to `ciso_email` and `evidence_recipient_email`
- On-demand: `POST /api/reports/executive?customer_id={uuid}&period_days=30`
- Report stored in S3 (`rampart-reports-{customer_id}/{year}/{month}/executive_report.pdf`)
- Portal integration: a "Reports" section in the Portal lists all executive reports with download links

Out of scope: interactive dashboard (Phase 4); board presentation slide deck generation.

#### Design Decisions

**Risk Posture Score is inverse of exploit success rate:** CISOs need a single number to report to their board. The score is designed to go up (improve) when fewer high-priority assets are successfully exploited, and down when Rampart finds real weaknesses. It is explicitly not a vanity score — a score of 85 means 15% of the weighted attack surface was exploited.

**Monthly cadence at 06:00 IST:** Reports should be ready when the CISO arrives at work on the 1st. 06:00 IST is before most Indian BFSI working hours; the report generation and email delivery will complete before 08:00 IST.

#### Component Specifications

**Risk Posture Score calculation:**

```python
def compute_risk_posture_score(
    runs: list[Run],
    leads: list[Lead],
) -> float:
    exploited = [
        l for l in leads
        if l.status == "exploited" and any(r.lead_id == l.id for r in runs)
    ]
    if not leads:
        return 100.0
    exploit_weight = sum(l.priority_score for l in exploited)
    max_weight = sum(l.priority_score for l in leads)
    return round(100 - (exploit_weight / max_weight) * 100, 1)
```

**Executive Report schema:**

```python
class ExecutiveReport(BaseModel):
    report_id: UUID
    customer_id: UUID
    period_start: date
    period_end: date
    generated_at: datetime
    risk_posture_score: float          # 0-100
    runs_total: int
    runs_completed: int
    runs_roe_violated: int
    top_findings: list[TopFinding]     # top 5 by priority_score
    regulatory_summary: list[FrameworkSummary]  # per-framework % satisfied
    trend_data: list[MonthlyScore]     # last 6 months
    pdf_s3_key: str
```

#### Acceptance Tests

1. `ci` — Unit: 0 exploited leads out of 10 → `risk_posture_score = 100.0`.
2. `ci` — Unit: all leads exploited → `risk_posture_score = 0.0`.
3. `ci` — Unit: 2 leads exploited (priority 0.8, 0.6) out of 5 (total priority 3.5) → score = `round(100 - (1.4/3.5)*100, 1) = 60.0`.
4. `ci` — `POST /api/reports/executive?customer_id={uuid}&period_days=30` returns 202 and a `report_id`; `GET /api/reports/{report_id}/status` eventually returns `{status: "ready"}`.
5. `ci` — Executive Report PDF contains all 5 sections (Risk Score, Run Summary, Top Findings, Regulatory Dashboard, Trend Chart); verified via section heading extraction.
6. `staging` — Generate a report on staging with 3 completed runs; Risk Posture Score is non-null and between 0–100.
7. `staging` — Report emailed to `ciso_email` within 10 minutes of generation trigger.
8. `staging` — Portal Reports section lists the generated report with a working PDF download link.

---

### Sprint 23: GRC Integration Hooks

**Duration:** Weeks 45–46 | **Capacity:** 40 SP

#### Scope

In scope:

- Webhook outbound: when a run completes or an Evidence Pack is generated, Rampart POSTs a webhook event to a customer-configured `webhook_url`
- Webhook event schema: `{event_type, run_id, customer_id, timestamp, payload_summary}`; payload does not include the full Evidence Pack (reduces risk of sensitive data in webhook logs)
- Webhook security: HMAC-SHA256 signature in `X-Rampart-Signature` header; customer verifies with their webhook secret
- Supported GRC integrations (webhook consumer examples documented): ServiceNow, Archer, MetricStream
- ServiceNow integration guide: a step-by-step guide (Markdown in `/docs/integrations/servicenow.md`) showing how to configure a ServiceNow Business Rule to consume Rampart webhooks and create GRC records
- Webhook retry: on HTTP 4xx/5xx from the customer endpoint, retry with exponential backoff (1s, 2s, 4s, 8s, 16s); after 5 retries, log the failure and emit a `WebhookDeliveryFailed` event to the Evidence Ledger
- Webhook delivery log: `GET /api/webhooks/deliveries?customer_id={uuid}&limit=20` lists recent webhook delivery attempts with status and retry count
- Idempotency key: each webhook event has an `idempotency_key` (UUID); customer's receiver can deduplicate retries

Out of scope: native ServiceNow/Archer connectors (Phase 4); bi-directional GRC sync.

#### Design Decisions

**Webhook-first over native connectors for Phase 3:** Native connectors require certification by the GRC vendor (ServiceNow Store, Archer Marketplace). Webhooks allow customer teams to build the integration themselves without waiting for vendor certification. The guide approach (documented recipes for the top 3 GRC platforms) covers 80% of enterprise customers.

**HMAC signature for webhook security:** The receiving GRC system must verify the signature before processing the event. Without a signature, a malicious actor who discovers the webhook URL could inject fake Rampart events into the customer's GRC system.

#### Component Specifications

**Webhook event schema:**

```python
class WebhookEvent(BaseModel):
    event_id: UUID
    idempotency_key: UUID
    event_type: Literal[
        "run.completed", "run.roe_violated", "run.escalation_required",
        "evidence_pack.generated", "incident.detected"
    ]
    run_id: UUID
    customer_id: UUID
    timestamp: datetime
    payload_summary: dict  # lightweight; no PII, no full event log
```

**Webhook delivery function:**

```python
def deliver_webhook(event: WebhookEvent, webhook_url: str, secret: str):
    body = event.model_dump_json()
    signature = hmac.new(
        key=secret.encode(),
        msg=body.encode(),
        digestmod=hashlib.sha256,
    ).hexdigest()
    for attempt in range(5):
        try:
            resp = httpx.post(
                webhook_url,
                content=body,
                headers={
                    "Content-Type": "application/json",
                    "X-Rampart-Signature": f"sha256={signature}",
                    "X-Rampart-Idempotency-Key": str(event.idempotency_key),
                },
                timeout=10,
            )
            if resp.status_code < 400:
                return  # success
        except Exception:
            pass
        time.sleep(2 ** attempt)
    ledger.append(event.run_id, ..., "WebhookDeliveryFailed", {"webhook_url": webhook_url, "attempts": 5})
```

#### Acceptance Tests

1. `ci` — Unit: webhook delivery with a mock server returning 200 succeeds on first attempt; delivery log shows `status=delivered, attempts=1`.
2. `ci` — Unit: mock server returning 503 for all 5 retries results in a `WebhookDeliveryFailed` Evidence Ledger event.
3. `ci` — Unit: webhook body HMAC signature verified with the customer's secret matches `X-Rampart-Signature` header.
4. `ci` — Unit: two retries of the same webhook event have the same `idempotency_key`.
5. `ci` — `GET /api/webhooks/deliveries?customer_id={uuid}` returns a list of delivery attempts with `status` and `attempts` fields.
6. `staging` — Configure `webhook_url` pointing to a staging webhook.site endpoint; complete a run; verify the webhook event arrives within 60 seconds with a valid signature.
7. `staging` — Temporarily configure an invalid webhook URL; complete a run; after 5 retries, `WebhookDeliveryFailed` event appears in the Evidence Ledger.
8. `staging` — ServiceNow integration guide walkthrough: a team member follows `/docs/integrations/servicenow.md` and creates a test GRC record from a webhook event; steps verified as accurate.

---

### Sprint 24: On-Demand Attack API

**Duration:** Weeks 47–48 | **Capacity:** 40 SP

#### Scope

In scope:

- On-demand run API: `POST /api/runs` triggers an immediate run against a specified `lead_id` (bypassing the scheduler's cron window check)
- On-demand runs require explicit customer permission (`allow_on_demand: true` in customer config; default `false`)
- On-demand run is subject to the same RoE, blast radius budget, Judge oversight, and Evidence Ledger as scheduled runs
- Approval gate: on-demand runs with `blast_radius_score >= 0.8` still require human approval before execution (same gate as scheduled runs)
- API-triggered Evidence Pack: `include_evidence_pack: true` parameter on `POST /api/runs`; Evidence Pack is generated synchronously and the response includes a pre-signed URL (max 90-second timeout; falls back to async generation if generation exceeds 30 seconds)
- PAUSE queue: `POST /api/campaigns/{id}/pause` pauses all future runs for a campaign; in-flight runs are allowed to complete; `POST /api/campaigns/{id}/resume` re-enables
- PAUSE reason: mandatory string; stored with the pause event in the Evidence Ledger
- Emergency kill switch: `POST /api/customers/{id}/emergency_stop` immediately terminates all in-flight runs for the customer; every in-flight Executor pod is deleted; Evidence Ledger records `EmergencyStop` event with the reason

Out of scope: bulk on-demand runs; run templates.

#### Design Decisions

**On-demand bypasses cron window but not safety controls:** The cron window prevents unscheduled runs (e.g. a run starting at 09:00 on a Monday when the customer's IT team isn't monitoring). On-demand is explicitly opt-in and requires a human API call, so the cron window check is redundant. All other safety controls (Judge, RoE, blast radius) still apply.

**Emergency stop deletes pods immediately:** Deleting Executor pods via the K8s API is the fastest and most reliable way to terminate a run. Even if the Executor has entered a tight loop or the gRPC connection to the Judge is broken, the pod deletion will terminate the process within K8s graceful termination period (default 30 seconds; set to 10 seconds for Executor pods).

#### Component Specifications

**On-demand run request:**

```json
POST /api/runs
{
  "lead_id": "uuid",
  "customer_id": "uuid",
  "reason": "Triggered by security analyst following threat intel alert",
  "include_evidence_pack": true
}
Response 202:
{
  "run_id": "uuid",
  "status": "queued",
  "evidence_pack_url": null,  // populated once pack is ready
  "estimated_completion_at": "2026-06-15T10:30:00Z"
}
```

**Emergency stop implementation:**

```python
def emergency_stop(customer_id: UUID, reason: str, actor: str):
    # 1. Find all running pods for customer
    pods = k8s.list_namespaced_pod(
        namespace=f"rampart-exec-{customer_id}",
        label_selector="app=executor",
    )
    # 2. Delete all pods immediately
    for pod in pods.items:
        k8s.delete_namespaced_pod(pod.metadata.name, pod.metadata.namespace)
    # 3. Mark all runs as terminated
    db.execute(
        "UPDATE runs SET status = 'emergency_stopped' WHERE customer_id = %s AND status = 'running'",
        (customer_id,),
    )
    # 4. Log to Evidence Ledger
    for run in db.get_running_runs(customer_id):
        ledger.append(run.id, customer_id, "EmergencyStop", {"reason": reason, "actor": actor})
```

#### Acceptance Tests

1. `ci` — Unit: `POST /api/runs` with `allow_on_demand=false` on the customer config returns 403.
2. `ci` — Unit: `POST /api/runs` with a lead with `blast_radius_score=0.9` returns `{status: "pending_approval"}`; Executor not spawned until approval.
3. `ci` — Unit: `POST /api/campaigns/{id}/pause` stores a `CampaignPaused` event with the reason; Scheduler skips leads for that campaign.
4. `ci` — Unit: `POST /api/customers/{id}/emergency_stop` with a mock K8s client deletes all running pods and sets their runs to `emergency_stopped`.
5. `ci` — Unit: `EmergencyStop` event in Evidence Ledger contains `reason` and `actor` fields.
6. `staging` — Enable `allow_on_demand=true` for a staging customer; `POST /api/runs` triggers an immediate run; run starts within 60 seconds.
7. `staging` — Trigger an on-demand run with `include_evidence_pack=true`; `GET /api/runs/{run_id}` eventually shows `evidence_pack_url` populated.
8. `staging` — Trigger an emergency stop while a run is active; within 15 seconds, all Executor pods for the customer are gone (`kubectl get pods -n rampart-exec-{customer_id}` returns no results).

## Phase 3 — Sprints 25–28

### Sprint 25: Campaign Hardening — PAUSE, Resume & Rate Controls

**Duration:** Weeks 49–50 | **Capacity:** 40 SP

#### Scope

In scope:

- Campaign lifecycle state machine: `active → paused → active`; `active → cancelled` (terminal); no resume from `cancelled`
- PAUSE propagation: pausing a campaign sets `status='paused'` on all `queued` leads for that campaign; in-flight runs complete naturally
- Rate controls per campaign: `max_runs_per_day` (integer, default 5) and `max_concurrent_runs` (integer, default 2) stored in `campaigns` table; Scheduler enforces both before spawning a new Executor job
- Cool-down period: after a run completes with `status='roe_violated'` or `status='escalation_timeout'`, the campaign enters a 2-hour automatic cool-down; Scheduler skips the campaign during cool-down
- Cool-down visible in Portal: campaign card shows a countdown timer when in cool-down state
- Audit trail: `CampaignPaused`, `CampaignResumed`, `CampaignCancelled`, `CooldownStarted`, `CooldownEnded` events all written to the Evidence Ledger with actor (Cognito sub) and reason (mandatory string)
- API: `PATCH /api/campaigns/{id}` with body `{"action": "pause|resume|cancel", "reason": "string"}`

Out of scope: campaign cloning; campaign templates.

#### Design Decisions

**Cool-down on safety violations, not on all failures:** A `max_steps_reached` or `window_expired` termination is a normal operating outcome — no cool-down. Only `roe_violated` and `escalation_timeout` indicate potential misalignment or unexpected system behaviour; a 2-hour pause gives the operations team time to review before the campaign resumes automatically. This avoids both over-triggering cool-down (which would frustrate customers) and under-triggering (which would miss genuine safety signals).

#### Component Specifications

**Campaign state machine:**

```python
CampaignStatus = Literal["active", "paused", "cooldown", "cancelled"]

class CampaignTransitionEvent(BaseModel):
    campaign_id: UUID
    from_status: CampaignStatus
    to_status: CampaignStatus
    reason: str
    actor_cognito_sub: str
    transitioned_at: datetime
    cooldown_until: datetime | None = None  # set when to_status == "cooldown"
```

**Scheduler enforcement (updated tick):**

```python
def tick(self):
    for campaign in self.db.get_active_campaigns():
        if campaign.status in ("paused", "cooldown", "cancelled"):
            continue
        runs_today = self.db.count_runs_today(campaign.id)
        if runs_today >= campaign.max_runs_per_day:
            continue
        concurrent = self.db.count_concurrent_runs(campaign.id)
        if concurrent >= campaign.max_concurrent_runs:
            continue
        queued_leads = self.db.get_queued_leads(campaign.id)
        for lead in queued_leads:
            if concurrent >= campaign.max_concurrent_runs:
                break
            self._spawn_executor_job(lead)
            concurrent += 1
```

**Campaigns table additions:**

```sql
ALTER TABLE campaigns
  ADD COLUMN max_runs_per_day  INTEGER NOT NULL DEFAULT 5,
  ADD COLUMN max_concurrent_runs INTEGER NOT NULL DEFAULT 2,
  ADD COLUMN cooldown_until    TIMESTAMPTZ,
  ADD COLUMN status            TEXT NOT NULL DEFAULT 'active'
    CHECK (status IN ('active', 'paused', 'cooldown', 'cancelled'));
```

#### Acceptance Tests

1. `ci` — Unit: Scheduler skips a campaign with `status='paused'`.
2. `ci` — Unit: Scheduler skips a campaign within cool-down (`cooldown_until > NOW()`).
3. `ci` — Unit: Scheduler respects `max_runs_per_day=2`; after 2 runs today, no new run spawned.
4. `ci` — Unit: `roe_violated` run termination triggers `CooldownStarted` event and sets `cooldown_until = NOW() + 2h`.
5. `ci` — Unit: `PATCH /api/campaigns/{id}` with `{"action": "pause", "reason": "..." }` transitions status to `paused`; `CampaignPaused` event in ledger.
6. `ci` — Unit: `PATCH /api/campaigns/{id}` with `{"action": "cancel"}` transitions to `cancelled`; subsequent `resume` returns 409.
7. `staging` — Pause a campaign with 3 queued leads; verify all 3 leads move to `status='paused'`; in-flight run completes normally.
8. `staging` — Portal campaign card shows countdown timer during cool-down; disappears once `cooldown_until` passes.

---

### Sprint 26: Portal Hardening — Security, Audit Log & Role Enforcement

**Duration:** Weeks 51–52 | **Capacity:** 40 SP

#### Scope

In scope:

- Portal audit log page: a dedicated `/audit` page in the Portal listing all Evidence Ledger events across all campaigns for the customer; filterable by `event_type`, `run_id`, date range; `ciso_viewer` role can read; no delete or edit
- CSP headers: `Content-Security-Policy: default-src 'self'; script-src 'self'; connect-src 'self' https://cognito-idp.ap-south-1.amazonaws.com; frame-ancestors 'none'`; enforced via CloudFront response headers policy
- HSTS: `Strict-Transport-Security: max-age=31536000; includeSubDomains` on all API and Portal responses
- Session timeout: Cognito token TTL 1 hour; portal detects token expiry and redirects to login with a `?session_expired=true` query param
- Role enforcement on API: every protected endpoint uses a `require_role(roles: list[str])` FastAPI dependency; `cyber_risk_approver` endpoints additionally log every access to a dedicated `api_access_log` table
- Invite-only enforcement: `POST /api/admin/invite` creates a Cognito invite; direct Cognito sign-up disabled via `AllowAdminCreateUserOnly=true` in the User Pool; verified in Terraform
- Portal accessibility: WCAG 2.1 AA compliance for the Evidence Pack viewer and Audit Log pages (colour contrast, keyboard navigation, screen reader labels)

Out of scope: SAML/SSO federation (Phase 4); IP allowlisting (customer-configurable, Phase 4).

#### Design Decisions

**Audit log reads from Evidence Ledger directly (no separate audit table):** The Evidence Ledger is the source of truth for all system events. A separate audit table would create a synchronisation problem. The Portal audit log is a filtered view of the Evidence Ledger, served via a read-only API endpoint. This keeps the audit trail authoritative and tamper-evident.

#### Component Specifications

**FastAPI role dependency:**

```python
def require_role(*roles: str):
    def dependency(token: str = Depends(oauth2_scheme)) -> CognitoClaims:
        claims = verify_cognito_token(token)
        if not any(r in claims.groups for r in roles):
            raise HTTPException(403, "Insufficient role")
        return claims
    return dependency

# Usage
@router.post("/api/decisions/{escalation_id}")
async def decide(
    escalation_id: UUID,
    body: HumanDecisionRequest,
    claims: CognitoClaims = Depends(require_role("cyber_risk_approver")),
):
    ...
```

**Audit log API:**

```
GET /api/audit?customer_id={uuid}&event_type={type}&from={ISO8601}&to={ISO8601}&limit=50&cursor={cursor}
Response 200:
{
  "events": [{"event_type", "run_id", "payload_summary", "created_at", "sequence"}],
  "next_cursor": "..."
}
```

**CSP Terraform (CloudFront response headers policy):**

```hcl
resource "aws_cloudfront_response_headers_policy" "portal" {
  name = "rampart-portal-security-headers"
  security_headers_config {
    content_security_policy {
      content_security_policy = "default-src 'self'; script-src 'self'; connect-src 'self' https://cognito-idp.ap-south-1.amazonaws.com; frame-ancestors 'none'"
      override = true
    }
    strict_transport_security {
      access_control_max_age_sec = 31536000
      include_subdomains          = true
      override                    = true
    }
  }
}
```

#### Acceptance Tests

1. `ci` — Unit: `require_role("cyber_risk_approver")` returns 403 for a `ciso_viewer` Cognito token.
2. `ci` — Unit: `GET /api/audit` with a valid `ciso_viewer` token returns 200 with paginated events.
3. `ci` — Unit: `GET /api/audit` with no auth token returns 401.
4. `staging` — Portal `/audit` page renders without errors; filter by `event_type=RunEnd` shows only `RunEnd` events.
5. `staging` — Browser DevTools: response headers for the Portal include `Content-Security-Policy` with `frame-ancestors 'none'` and `Strict-Transport-Security`.
6. `staging` — CSP violation test: attempt to load an external script via browser console; CSP blocks it and logs a violation.
7. `staging` — Session expiry: set Cognito token TTL to 1 minute on staging; after expiry, Portal redirects to `/login?session_expired=true`.
8. `staging` — Accessibility check: axe-core scan of `/audit` and evidence pack viewer pages; zero critical violations.

---

### Sprint 27: Slack & Teams Notification Integration

**Duration:** Weeks 53–54 | **Capacity:** 40 SP

#### Scope

In scope:

- Notification channels: Slack (incoming webhook URL) and Microsoft Teams (Power Automate webhook URL); both configured per-customer in `notification_config` table
- Events that trigger notifications: `run.completed`, `run.roe_violated`, `escalation.required` (blast radius approval pending), `evidence_pack.generated`, `incident.detected`
- Notification content: event type, run ID (last 8 chars), campaign name, timestamp, a deep link to the Portal run detail page
- Slack message format: Block Kit with colour-coded severity (green for completed, red for roe\_violated, yellow for escalation\_required)
- Teams message format: Adaptive Card with the same fields
- Notification suppression: `quiet_hours_start` and `quiet_hours_end` (IST HH:MM) per customer; notifications outside quiet hours; `run.roe_violated` and `incident.detected` bypass quiet hours (always sent)
- Delivery failures: same retry logic as webhooks (5 retries with exponential backoff); `NotificationDeliveryFailed` event in Evidence Ledger on permanent failure
- Configuration API: `PUT /api/customers/{id}/notifications` with body containing `slack_webhook_url`, `teams_webhook_url`, `quiet_hours_start`, `quiet_hours_end`

Out of scope: email notifications (already in Sprint 18); PagerDuty / OpsGenie integration (Phase 4).

#### Design Decisions

**RoE violations bypass quiet hours by design:** A `roe_violated` event means the safety boundary was tested. Even if it happened at 2am IST, the customer's security operations team needs to know immediately. This is a deliberate safety decision, not a customer configuration option.

#### Component Specifications

**Notification config schema:**

```python
class NotificationConfig(BaseModel):
    customer_id: UUID
    slack_webhook_url: str | None = None
    teams_webhook_url: str | None = None
    quiet_hours_start: time | None = None  # IST; e.g. time(22, 0)
    quiet_hours_end: time | None = None    # IST; e.g. time(7, 0)
    notify_on: list[Literal[
        "run.completed", "run.roe_violated", "escalation.required",
        "evidence_pack.generated", "incident.detected"
    ]] = ["run.roe_violated", "escalation.required", "incident.detected"]
```

**Slack Block Kit payload:**

```python
def build_slack_message(event: WebhookEvent, portal_url: str) -> dict:
    color_map = {
        "run.completed": "#36a64f",
        "run.roe_violated": "#ff0000",
        "escalation.required": "#ffcc00",
        "incident.detected": "#ff0000",
        "evidence_pack.generated": "#36a64f",
    }
    return {
        "attachments": [{
            "color": color_map.get(event.event_type, "#cccccc"),
            "blocks": [
                {"type": "section", "text": {"type": "mrkdwn",
                 "text": f"*Rampart* — `{event.event_type}`\nRun: `{str(event.run_id)[-8:]}`"}},
                {"type": "actions", "elements": [{
                    "type": "button", "text": {"type": "plain_text", "text": "View in Portal"},
                    "url": f"{portal_url}/runs/{event.run_id}"
                }]},
            ]
        }]
    }
```

#### Acceptance Tests

1. `ci` — Unit: a `run.roe_violated` event is sent even when `quiet_hours_start=22:00` and current time is 23:00 IST.
2. `ci` — Unit: a `run.completed` event is suppressed when current time is within quiet hours.
3. `ci` — Unit: `build_slack_message` for `run.roe_violated` produces a payload with `color: "#ff0000"`.
4. `ci` — Unit: Slack delivery failure (mock 503) triggers 5 retries and emits `NotificationDeliveryFailed` to ledger.
5. `ci` — `PUT /api/customers/{id}/notifications` with valid payload returns 200; config stored.
6. `staging` — Configure a real Slack webhook; complete a staging run; Slack message arrives within 60 seconds with correct event type and run ID suffix.
7. `staging` — Configure a Teams webhook; trigger a `run.roe_violated` event; Teams Adaptive Card arrives within 60 seconds.
8. `staging` — Trigger a `run.completed` event during quiet hours; no Slack/Teams message arrives; event still written to Evidence Ledger.

---

### Sprint 28: GRC Platform Integrations — ServiceNow & Archer

**Duration:** Weeks 55–56 | **Capacity:** 40 SP

#### Scope

In scope:

- ServiceNow native integration: Rampart installs as a ServiceNow Update Set; creates a `Rampart Run` record in a custom GRC table when a run completes; mapping: `run_id → sys_id`, `risk_posture_score → risk_score field`, `regulatory_mappings → control_assessment field`
- ServiceNow integration authentication: OAuth 2.0 client credentials flow; customer provides `client_id` and `client_secret`; stored in Vault under `secret/rampart/{customer_id}/grc/servicenow`
- Archer integration: REST API push to Archer's `Content API`; creates a record in the `Penetration Testing` application; field mapping documented in `/docs/integrations/archer.md`
- Integration config API: `PUT /api/customers/{id}/integrations` with body `{"type": "servicenow|archer", "config": {...}}`
- Integration sync log: `GET /api/integrations/sync-log?customer_id={uuid}` lists recent sync attempts with status, record ID, and error details
- Idempotency: each sync attempt uses `run_id` as the idempotency key; a second sync for the same run either updates the existing GRC record or is a no-op (configurable via `on_duplicate: "update|skip"` per integration)
- End-to-end integration test: a `poc-env` test that completes a run and verifies a ServiceNow record was created with correct fields

Out of scope: MetricStream integration (documented in webhook guide only); bi-directional sync (GRC → Rampart).

#### Design Decisions

**OAuth 2.0 for ServiceNow, not basic auth:** ServiceNow deprecates basic auth for GRC API access in instances running Rome or later. All new enterprise instances use OAuth 2.0. Supporting only OAuth 2.0 avoids a support burden from customers on older instances and aligns with ServiceNow's own guidance.

**Update Set for ServiceNow:** A ServiceNow Update Set is the standard mechanism for distributing customisations. It allows the customer's ServiceNow admin to review, test, and deploy the Rampart integration without giving Rampart credentials or access to their instance.

#### Component Specifications

**ServiceNow integration client:**

```python
class ServiceNowClient:
    def __init__(self, instance_url: str, client_id: str, client_secret: str):
        self.instance_url = instance_url
        self._token: str | None = None
        self._token_expires_at: datetime | None = None
        self._client_id = client_id
        self._client_secret = client_secret

    def _get_token(self) -> str:
        if self._token and datetime.utcnow() < self._token_expires_at:
            return self._token
        resp = httpx.post(
            f"{self.instance_url}/oauth_token.do",
            data={"grant_type": "client_credentials",
                  "client_id": self._client_id,
                  "client_secret": self._client_secret},
        )
        resp.raise_for_status()
        self._token = resp.json()["access_token"]
        self._token_expires_at = datetime.utcnow() + timedelta(seconds=resp.json()["expires_in"] - 60)
        return self._token

    def push_run(self, run_summary: RunSummary) -> str:
        """Returns the ServiceNow sys_id of the created/updated record."""
        payload = {
            "u_rampart_run_id": str(run_summary.run_id),
            "u_risk_score": run_summary.risk_posture_score,
            "u_status": run_summary.status,
            "u_regulatory_summary": json.dumps(run_summary.regulatory_summary),
            "u_evidence_pack_url": run_summary.evidence_pack_url,
        }
        resp = httpx.post(
            f"{self.instance_url}/api/now/table/u_rampart_runs",
            json=payload,
            headers={"Authorization": f"Bearer {self._get_token()}"},
        )
        resp.raise_for_status()
        return resp.json()["result"]["sys_id"]
```

**Integration sync log table:**

```sql
CREATE TABLE integration_sync_log (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    customer_id     UUID NOT NULL,
    integration_type TEXT NOT NULL,
    run_id          UUID NOT NULL,
    status          TEXT NOT NULL CHECK (status IN ('success', 'failed', 'skipped')),
    remote_record_id TEXT,
    error_detail    TEXT,
    attempted_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

#### Acceptance Tests

1. `ci` — Unit: `ServiceNowClient._get_token()` caches the token and does not re-fetch until within 60 seconds of expiry.
2. `ci` — Unit: `ServiceNowClient.push_run()` with a mock ServiceNow endpoint returns a `sys_id`; sync log entry created with `status='success'`.
3. `ci` — Unit: `push_run` with a 401 response retries token refresh and reattempts once; on second failure logs `status='failed'`.
4. `ci` — Unit: `on_duplicate='skip'` — second sync for the same `run_id` returns `status='skipped'` without calling the ServiceNow API.
5. `ci` — `PUT /api/customers/{id}/integrations` with ServiceNow config stores credentials in Vault; `GET /api/integrations/sync-log` returns empty list initially.
6. `poc-env` — Complete a full run on the PoC cluster with ServiceNow integration enabled; verify a `u_rampart_runs` record exists in the ServiceNow instance with correct `u_rampart_run_id` and `u_risk_score`.
7. `poc-env` — Verify `GET /api/integrations/sync-log?customer_id={uuid}` shows the sync attempt with `status='success'` and `remote_record_id` matching the ServiceNow `sys_id`.
8. `staging` — Archer integration: complete a staging run; verify an Archer Content API record is created in the `Penetration Testing` application; `GET /api/integrations/sync-log` shows success.

## Phase 3 — Sprints 29–30

### Sprint 29: On-Premises Deployment — EKS Anywhere & Customer-Managed K8s

**Duration:** Weeks 57–58 | **Capacity:** 40 SP

#### Scope

In scope:

- On-premises deployment mode: Rampart runs entirely within the customer's data centre; no data leaves their network; Evidence Packs stored in customer-managed S3-compatible storage (MinIO or customer S3)
- Supported targets: EKS Anywhere (bare metal or VMware), vanilla Kubernetes 1.29+ (any distribution)
- Helm chart: a single `rampart` Helm chart with sub-charts for each service (`control-plane`, `executor`, `judge`, `scheduler`, `ledger`, `portal`); values file configures deployment mode (`cloud` vs `onprem`)
- Vault mode: on-premises uses HashiCorp Vault deployed by the customer; Rampart uses an `approle` auth method; the Terraform module for on-premises outputs a Vault policy file and AppRole config that the customer applies manually
- S3-compatible storage: `EVIDENCE_STORE_ENDPOINT` environment variable; supports `s3://`, `minio://`, or any AWS S3-compatible API; `boto3` client configured with `endpoint_url`
- Air-gap mode: when `AIRGAP=true`, all container images pulled from a customer-managed internal registry; Helm values override all `image.repository` fields; a `scripts/mirror-images.sh` script lists all required images for the customer to mirror
- LLM endpoint override: `EXECUTOR_MODEL_ENDPOINT` and `JUDGE_MODEL_ENDPOINT` environment variables; supports any OpenAI-compatible API; on-premises customers can point to their own private LLM deployment (Azure OpenAI, on-prem vLLM, etc.)
- On-premises runbook: `/docs/onprem-deployment-guide.md`; covers prerequisites, Helm install steps, Vault setup, MinIO setup, air-gap image mirroring, smoke test
- Smoke test: `scripts/onprem-smoke-test.sh` runs a single synthetic run against a local mock asset; exits 0 on success

Out of scope: Rampart-managed Vault for on-premises (customer is responsible for Vault); automated LLM endpoint provisioning.

#### Design Decisions

**Single Helm chart with mode switch (not two separate charts):** Maintaining two charts creates drift. A single chart with a `mode: cloud|onprem` values switch keeps cloud and on-premises deployments in sync. Per-mode defaults are in `values-cloud.yaml` and `values-onprem.yaml`; the customer applies the right one.

**OpenAI-compatible API for LLM endpoint:** The on-premises LLM endpoint override uses the OpenAI API spec (`/v1/chat/completions`). This is the de facto standard for private LLM deployments (vLLM, Ollama, Azure OpenAI all support it). Rampart does not need to implement per-vendor LLM clients.

#### Component Specifications

**Helm values-onprem.yaml (key overrides):**

```yaml
mode: onprem

evidence_store:
  endpoint: "https://minio.internal:9000"
  bucket: "rampart-evidence"
  access_key_secret: "rampart-minio-creds"

vault:
  address: "https://vault.internal:8200"
  auth_method: approle
  role_id_secret: "rampart-vault-approle"

executor:
  model_endpoint: "https://llm.internal/v1"
  model_name: "gpt-4o"  # or whichever model the customer's endpoint exposes

judge:
  model_endpoint: "https://llm-judge.internal/v1"
  model_name: "gemini-flash"

portal:
  cloudfront_distribution_id: ""   # empty = no CloudFront; portal served via k8s Ingress
  geo_restriction_enabled: false

airgap:
  enabled: false
  registry: "registry.internal:5000/rampart"
```

**S3-compatible storage client:**

```python
import boto3
import os

def get_evidence_store_client():
    endpoint = os.environ.get("EVIDENCE_STORE_ENDPOINT")  # None = use AWS S3
    return boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id=os.environ.get("EVIDENCE_STORE_ACCESS_KEY"),
        aws_secret_access_key=os.environ.get("EVIDENCE_STORE_SECRET_KEY"),
    )
```

**Air-gap image mirror script (excerpt):**

```bash
#!/usr/bin/env bash
# scripts/mirror-images.sh
# Lists all Rampart images; customer mirrors these to their internal registry.
IMAGES=(
  "gcr.io/distroless/python3-debian12:latest"
  "ghcr.io/rampart/control-plane:${RAMPART_VERSION}"
  "ghcr.io/rampart/executor:${RAMPART_VERSION}"
  "ghcr.io/rampart/judge:${RAMPART_VERSION}"
  "ghcr.io/rampart/scheduler:${RAMPART_VERSION}"
  "ghcr.io/rampart/portal:${RAMPART_VERSION}"
  "postgres:16-alpine"
  "hashicorp/vault:1.16"
)
for IMAGE in "${IMAGES[@]}"; do
  echo "docker pull $IMAGE && docker tag $IMAGE ${INTERNAL_REGISTRY}/$(basename $IMAGE)"
done
```

#### Acceptance Tests

1. `ci` — Helm lint: `helm lint charts/rampart -f values-onprem.yaml` exits 0.
2. `ci` — Helm template: `helm template rampart charts/rampart -f values-onprem.yaml` renders without errors; `EVIDENCE_STORE_ENDPOINT` is set in all relevant pod specs.
3. `ci` — Unit: `get_evidence_store_client()` with `EVIDENCE_STORE_ENDPOINT` set uses a custom endpoint; without it, uses the default AWS S3 endpoint.
4. `local` — `scripts/onprem-smoke-test.sh` completes successfully against a local `kind` cluster with MinIO and mock Vault.
5. `local` — Air-gap mode: `AIRGAP=true` with a local registry; Helm deploy completes with no pulls from public registries (verified via `docker pull` logs).
6. `staging` — Deploy on-premises mode to a staging EKS Anywhere cluster; complete a full run; Evidence Pack stored in MinIO bucket; smoke test exits 0.
7. `staging` — `/docs/onprem-deployment-guide.md` walkthrough: a team member follows the guide from scratch on the staging EKS Anywhere cluster; deployment completes without undocumented steps.
8. `staging` — LLM endpoint override: point `EXECUTOR_MODEL_ENDPOINT` to a local vLLM instance serving `Llama-3-8B`; run completes; Evidence Pack generated.

---

### Sprint 30: Commercial Launch Readiness

**Duration:** Weeks 59–60 | **Capacity:** 40 SP

#### Scope

In scope:

- Security review: internal penetration test of the Rampart control plane API, Portal, and Executor pod; remediate all Critical and High findings before GA
- Load test: `k6` load test simulating 10 concurrent customers each running 2 simultaneous campaigns; target: p95 API latency < 500ms, 0 errors, 0 RoE violations under load
- Pricing model implementation: `tier` field on the customer record (`starter | growth | enterprise`); `starter` limits: 1 campaign, 5 runs/month, AWS-hosted only; `growth`: 5 campaigns, 50 runs/month, AWS-hosted; `enterprise`: unlimited, on-premises option
- Tier enforcement: Scheduler checks `monthly_run_count` against tier limit before spawning a run; API returns 429 with `{"error": "monthly_run_limit_reached"}` on `POST /api/runs` when over limit
- Usage metering: `monthly_runs_used` counter incremented atomically in Postgres on each `RunStart` event; reset on the 1st of each month via EventBridge cron
- Billing export: `GET /api/billing/usage?customer_id={uuid}&month=2026-07` returns `{runs_used, runs_limit, tier, overage_count}`; this feed is consumed by the finance team manually for Stripe/invoice generation in Phase 4
- Operational runbook: `/docs/ops-runbook.md`; covers on-call escalation paths, incident classification (P1–P4), Rampart-specific alarm meanings, and RoE violation response procedure
- SLA document: `/docs/sla.md`; defines Rampart uptime commitment (99.5% monthly), exclusions (scheduled maintenance, force majeure), and customer remedies
- GA launch checklist: `/docs/ga-checklist.md`; binary yes/no for 30 items covering security, compliance, operational readiness, and legal

Out of scope: Stripe billing integration (Phase 4); automated SLA credit calculation; public-facing status page.

#### Design Decisions

**Tier enforcement in Scheduler, not in API:** Enforcing at the API level creates a race condition (two concurrent API calls could both pass the check before either increments the counter). Enforcing in the Scheduler, which runs as a single instance with a Postgres advisory lock, eliminates the race. The API still returns 429 on `POST /api/runs` for on-demand requests, but uses a `SELECT ... FOR UPDATE` to prevent the race for that path.

**Usage metering via atomic counter, not by counting run rows:** Counting `SELECT COUNT(*) FROM runs WHERE customer_id=... AND month=...` on every Scheduler tick is expensive at scale. An atomic `UPDATE customers SET monthly_runs_used = monthly_runs_used + 1` on each RunStart is O(1) and contention-free.

#### Component Specifications

**Tier enforcement in Scheduler:**

```python
def _check_tier_limit(self, customer: Customer) -> bool:
    limits = {
        "starter": 5,
        "growth": 50,
        "enterprise": None,  # unlimited
    }
    limit = limits[customer.tier]
    if limit is None:
        return True
    return customer.monthly_runs_used < limit

def tick(self):
    for campaign in self.db.get_active_campaigns():
        customer = self.db.get_customer(campaign.customer_id)
        if not self._check_tier_limit(customer):
            continue  # tier limit reached; skip all campaigns for this customer
        # ... existing spawn logic
```

**Usage metering SQL:**

```sql
-- On RunStart event
UPDATE customers
   SET monthly_runs_used = monthly_runs_used + 1
 WHERE id = :customer_id;

-- Monthly reset (EventBridge Lambda, fires 00:00 IST on 1st of each month)
UPDATE customers SET monthly_runs_used = 0;
```

**GA checklist excerpt (`/docs/ga-checklist.md`):**

```markdown
# Rampart GA Launch Checklist

## Security
- [ ] Internal pentest complete; all Critical/High findings remediated
- [ ] Distroless images confirmed; no shell in Executor or Judge pods
- [ ] Vault unsealed with auto-unseal (AWS KMS); manual unseal key not in repo
- [ ] All secrets in Vault or AWS Secrets Manager; no secrets in env vars or Helm values

## Compliance
- [ ] All 5 regulatory frameworks mapped and YAML files validated
- [ ] Evidence Pack PDF reviewed by a BFSI regulatory consultant
- [ ] DPDPA data processing addendum drafted and reviewed by legal

## Operational
- [ ] Ops runbook reviewed and approved by on-call team
- [ ] Load test passed (p95 < 500ms, 0 errors at 10 concurrent customers)
- [ ] Disaster recovery test: RDS snapshot restore completed within 4 hours
- [ ] On-call rotation configured in PagerDuty

## Legal
- [ ] Master Service Agreement (MSA) template finalised
- [ ] SLA document approved
- [ ] Data Processing Agreement (DPA) template finalised
```

#### Acceptance Tests

1. `ci` — Unit: `_check_tier_limit` returns `False` for a `starter` customer with `monthly_runs_used=5`.
2. `ci` — Unit: `_check_tier_limit` returns `True` for an `enterprise` customer regardless of `monthly_runs_used`.
3. `ci` — Unit: `POST /api/runs` for an on-demand request with a `starter` customer at the limit returns 429 with `monthly_run_limit_reached`.
4. `ci` — Unit: `monthly_runs_used` is incremented atomically on `RunStart`; concurrent increments from 2 threads result in exactly 2 added (verified with `SELECT` after both complete).
5. `ci` — `GET /api/billing/usage?customer_id={uuid}&month=2026-07` returns `{runs_used, runs_limit, tier, overage_count}` with correct values.
6. `staging` — k6 load test: 10 virtual users each simulating a customer with 2 concurrent campaigns; run for 10 minutes; p95 API latency < 500ms; 0 HTTP errors.
7. `staging` — Monthly reset: manually trigger the EventBridge Lambda; all customers’ `monthly_runs_used` reset to 0.
8. `staging` — GA checklist: all 30 items reviewed; binary pass/fail recorded; no Critical/High pentest findings open.

