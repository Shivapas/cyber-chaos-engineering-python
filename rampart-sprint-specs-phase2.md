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

# Rampart Sprint Specifications — Phase 2

## Phase 2 — Sprints 11–13

### Sprint 11: Evidence Pack Generator & RFC 3161 Timestamping

**Duration:** Weeks 21–22 | **Capacity:** 40 SP

#### Scope

In scope:

- RFC 3161 timestamp: each Evidence Pack receives a cryptographic timestamp from a trusted Time Stamp Authority (TSA) at run completion; the timestamp token is stored in the Evidence Ledger as a `TimestampToken` event
- TSA integration: use Sectigo TSA (`http://timestamp.sectigo.com`) as primary; DigiCert as fallback; timestamp request over HTTP (RFC 3161 `TimeStampReq`)
- Evidence Pack Generator service: on run completion, assembles a structured Evidence Pack from all Evidence Ledger events for that `run_id`
- Evidence Pack structure: `{run_summary, lead, roe_applied, event_log[], chain_valid, timestamp_token, regulatory_mappings}`
- Regulatory mappings stub: a `regulatory_mappings` field populated from a static mapping table (framework → control IDs); full mapping in Sprints 12–14
- PDF generation: use `WeasyPrint` to render the Evidence Pack as a PDF from an HTML template; PDF stored in S3 (`rampart-evidence-{customer_id}` bucket, `ap-south-1`)
- Evidence Pack API: `GET /api/evidence/{run_id}/pack?format=pdf|json`; returns pre-signed S3 URL for PDF or JSON payload
- S3 bucket policy: customer-scoped prefix (`{customer_id}/{run_id}/`); bucket not public; access via pre-signed URL with 24-hour TTL
- Evidence Pack versioning: pack is re-generated and re-timestamped if any event is added after initial generation (e.g. a late human decision event); version counter stored in `evidence_packs` table

Out of scope: regulatory control mapping (Sprints 12–14); digital signature (future; RFC 3161 token is sufficient for Indian regulators).

#### Design Decisions

**RFC 3161 over self-signed timestamp:** Indian regulators (RBI, CERT-In, SEBI) require evidence that cannot be backdated. RFC 3161 from a trusted TSA provides legally admissible proof of existence at a point in time. Self-signed timestamps can be forged by the system operator. The TSA is an independent third party.

**WeasyPrint for PDF generation:** WeasyPrint renders HTML+CSS to PDF without requiring a headless browser (Chromium). Smaller container image, deterministic rendering, no security concerns from a Chromium process in the evidence generation pipeline.

**S3 with pre-signed URLs over direct serving:** Evidence Pack PDFs can be large (10–50MB for a long run). Pre-signed URLs allow the customer to download directly from S3 without passing the binary through the API server. The 24-hour TTL is sufficient for a CISO review workflow.

#### Component Specifications

**RFC 3161 timestamping function:**

```python
import rfc3161ng  # pip install rfc3161ng

class TimestampAuthority:
    TSA_URLS = [
        "http://timestamp.sectigo.com",
        "http://timestamp.digicert.com",
    ]

    def stamp(self, data: bytes) -> bytes:
        """Returns the RFC 3161 timestamp token (DER-encoded)."""
        for url in self.TSA_URLS:
            try:
                return rfc3161ng.get_timestamp(
                    data,
                    url=url,
                    hash_algorithm="sha256",
                    nonce=True,
                    timeout=10,
                )
            except Exception:
                continue
        raise TimestampError("All TSA endpoints failed")
```

**Evidence Pack schema:**

```python
class EvidencePack(BaseModel):
    pack_id: UUID
    run_id: UUID
    customer_id: UUID
    version: int
    generated_at: datetime
    run_summary: RunSummary           # status, duration, steps, tools_used
    lead: Lead
    roe_applied: RulesOfEngagement
    event_log: list[EvidenceEvent]    # all events in sequence order
    chain_valid: bool
    timestamp_token_b64: str          # RFC 3161 token, base64-encoded
    timestamp_token_verified: bool    # re-verified at generation time
    regulatory_mappings: list[RegulatoryMapping]  # populated Sprint 12-14
    pdf_s3_key: str | None
    pdf_presigned_url: str | None
    pdf_presigned_url_expires_at: datetime | None
```

**Evidence Pack Generator flow:**

```
Run completes
  -> EventBridge rule fires: run.status changed
  -> Evidence Pack Generator Lambda (or pod) triggered
  -> Fetch all events for run_id from Evidence Ledger
  -> Verify HMAC chain
  -> Request RFC 3161 timestamp for SHA-256(all_events_json)
  -> Assemble EvidencePack object
  -> Render HTML template -> WeasyPrint -> PDF
  -> Upload PDF to S3: s3://rampart-evidence-{customer_id}/{run_id}/evidence_pack_v{version}.pdf
  -> Generate pre-signed URL (24h TTL)
  -> Append TimestampToken event to Evidence Ledger
  -> Write EvidencePack record to Postgres
```

**S3 bucket policy (abbreviated):**

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Deny",
    "Principal": "*",
    "Action": "s3:GetObject",
    "Resource": "arn:aws:s3:::rampart-evidence-{customer_id}/*",
    "Condition": {
      "StringNotEquals": {
        "aws:PrincipalArn": "arn:aws:iam::{account}:role/rampart-evidence-generator"
      },
      "Null": {"s3:authType": "false"}
    }
  }]
}
```

#### Acceptance Tests

1. `ci` — Unit: `TimestampAuthority.stamp()` with a mock TSA server returns a DER-encoded token; `rfc3161ng.check_timestamp(token, data)` returns `True`.
2. `ci` — Unit: `TimestampAuthority.stamp()` with primary TSA down falls back to secondary; still returns a valid token.
3. `ci` — Unit: `EvidencePack` with `chain_valid=False` raises `PackIntegrityError`; PDF generation is blocked.
4. `ci` — Unit: `EvidencePack.pdf_presigned_url_expires_at` is exactly 24 hours after generation.
5. `ci` — Integration: a completed staging run triggers Evidence Pack generation; `GET /api/evidence/{run_id}/pack?format=json` returns a pack with `chain_valid=true` and a non-null `timestamp_token_b64`.
6. `staging` — `GET /api/evidence/{run_id}/pack?format=pdf` returns a pre-signed S3 URL; downloading the URL produces a valid PDF (non-zero size, PDF magic bytes `%PDF`).
7. `staging` — Pre-signed URL accessed after 24 hours returns HTTP 403 (URL expired).
8. `staging` — Direct S3 `GetObject` without the pre-signed URL and without the IAM role returns AccessDenied.

---

### Sprint 12: RBI MRM 2026 Regulatory Mapping

**Duration:** Weeks 23–24 | **Capacity:** 40 SP

#### Scope

In scope:

- RBI Master Direction on Model Risk Management 2026 (MRM): map all relevant Rampart evidence event types to MRM control IDs
- MRM control taxonomy: build a machine-readable taxonomy of MRM 2026 controls relevant to continuous resilience testing (focus: Sections 5–9 of the MRM direction covering model validation, stress testing, model governance)
- Evidence Pack MRM section: when `regulatory_framework="RBI_MRM_2026"` is configured for a customer, the Evidence Pack includes a `RBI_MRM_Annex` section listing each applicable control ID, the evidence events that satisfy it, and a compliance status (`satisfied | partial | not_applicable`)
- Mapping table: stored as a YAML file in `libs/evidence-schema/mappings/rbi_mrm_2026.yaml`; versioned with the codebase
- Compliance gap report: a section in the Evidence Pack listing any MRM controls not covered by the current run's evidence
- RBI MRM cover letter template: a Word-compatible HTML template for a CISO cover letter to accompany a submission to RBI; auto-populated with customer name, run date, and applicable control IDs

Out of scope: CERT-In and SEBI mapping (Sprint 13–14); automated RBI submission (future).

#### Design Decisions

**YAML mapping file over database table:** The mapping between event types and regulatory control IDs changes only when the regulatory framework is updated (annually). Storing it as a versioned YAML file in the codebase means changes are tracked in git, reviewable, and deployed atomically with the Evidence Pack Generator. A database table would require a migration and a schema change for each regulatory update.

**`satisfied | partial | not_applicable` over binary:** Regulators accept partial evidence (e.g. a control requires both testing and documentation; Rampart provides testing evidence but not documentation). The three-state status allows honest representation of what Rampart covers and what the customer must supplement.

#### Component Specifications

**RBI MRM 2026 mapping YAML (excerpt):**

```yaml
# libs/evidence-schema/mappings/rbi_mrm_2026.yaml
framework: RBI_MRM_2026
version: "1.0"
effective_date: "2026-04-01"
controls:
  - id: MRM-5.1
    title: "Model Validation — Independent Testing"
    description: "Models must be subjected to independent validation including stress testing."
    satisfied_by:
      - event_type: RunEnd
        condition: "run.status == 'completed' AND run.lead.asset_type == 'ml_model'"
      - event_type: JudgeVerdict
        condition: "verdict == 'APPROVE' AND action_type in ['credential_probe', 'port_scan']"
    partial_if:
      - condition: "run.lead.asset_type != 'ml_model'"
        note: "Rampart validates security controls; model mathematical validation is out of scope."

  - id: MRM-6.3
    title: "Stress Testing — Adversarial Scenarios"
    description: "Models must be tested against adversarial inputs and attack vectors."
    satisfied_by:
      - event_type: RunEnd
        condition: "run.status == 'completed'"
      - event_type: PreActionEvent
        condition: "action_type in ['http_get', 'credential_probe']"
    partial_if: []

  - id: MRM-8.2
    title: "Model Governance — Audit Trail"
    description: "All model validation activities must be documented with tamper-evident records."
    satisfied_by:
      - event_type: TimestampToken
        condition: "timestamp_token_verified == true"
      - event_type: RunEnd
        condition: "chain_valid == true"
    partial_if: []
```

**RegulatoryMapping schema:**

```python
class RegulatoryMapping(BaseModel):
    framework: str                     # e.g. "RBI_MRM_2026"
    control_id: str                    # e.g. "MRM-5.1"
    control_title: str
    status: Literal["satisfied", "partial", "not_applicable"]
    satisfying_events: list[UUID]      # event IDs that satisfy the control
    gap_note: str | None               # populated when status=partial
```

**Mapping evaluator:**

```python
class RegulatoryMappingEvaluator:
    def evaluate(
        self,
        framework: str,                # e.g. "RBI_MRM_2026"
        events: list[EvidenceEvent],
        run: Run,
    ) -> list[RegulatoryMapping]:
        mapping_yaml = self._load_mapping(framework)
        results = []
        for control in mapping_yaml["controls"]:
            status, satisfying, gap = self._evaluate_control(
                control, events, run
            )
            results.append(RegulatoryMapping(
                framework=framework,
                control_id=control["id"],
                control_title=control["title"],
                status=status,
                satisfying_events=satisfying,
                gap_note=gap,
            ))
        return results
```

#### Acceptance Tests

1. `ci` — Unit: a run with `asset_type="ml_model"` and `status="completed"` maps MRM-5.1 as `satisfied`.
2. `ci` — Unit: a run with `asset_type="api"` maps MRM-5.1 as `partial` with a non-null `gap_note`.
3. `ci` — Unit: a run with `chain_valid=True` and a valid `TimestampToken` event maps MRM-8.2 as `satisfied`.
4. `ci` — Unit: an Evidence Pack with `regulatory_framework="RBI_MRM_2026"` contains a `regulatory_mappings` list with at least 3 entries.
5. `ci` — Unit: the gap report lists all controls with `status!="satisfied"` and their `gap_note`.
6. `ci` — `rbi_mrm_2026.yaml` schema validation passes (`yamllint` + a custom JSON Schema validator for the mapping structure).
7. `staging` — A completed staging run with `regulatory_framework="RBI_MRM_2026"`: the PDF Evidence Pack includes an `RBI MRM 2026 Annex` section with control IDs, statuses, and evidence event references.
8. `staging` — Download the Evidence Pack PDF; manually verify that MRM-8.2 (`Audit Trail`) is listed as `satisfied` and cites the `TimestampToken` event ID.

---

### Sprint 13: Evidence Pack PDF Renderer & Export Polish

**Duration:** Weeks 25–26 | **Capacity:** 40 SP

#### Scope

In scope:

- Evidence Pack PDF template: professional multi-section PDF using WeasyPrint; cover page, executive summary, run timeline, event log (paginated), regulatory annex, chain verification section
- Branding: Rampart logo placeholder + customer logo (if `customer_logo_s3_key` is configured); colour scheme configurable via CSS variables in the HTML template
- Event log pagination: for runs with > 100 events, truncate to first 50 + last 20 in the PDF body; full log available as a separate appendix (second PDF file)
- Evidence Pack email delivery: on pack generation, send an email to `evidence_recipient_email` (customer-configured) with a 48-hour download link (extended from 24h for email delivery latency)
- Redaction: `input_params` fields matching a customer-configured redaction regex are replaced with `[REDACTED]` in the PDF (not in the JSON export or the HMAC chain); redaction is applied only at render time
- Pack status API: `GET /api/evidence/{run_id}/pack/status` returns `{status: generating|ready|failed, estimated_completion_at: datetime}`
- Regression suite: golden-file tests comparing rendered PDF page count and section headings for 3 fixture runs

Out of scope: interactive HTML Evidence Pack (Phase 3).

#### Design Decisions

**Redaction at render time only:** The HMAC chain stores unredacted payloads; redaction is applied only when generating the human-readable PDF. This preserves chain integrity (redacting from the chain would break the HMAC) while protecting sensitive data in the customer-facing document. The JSON export via API also returns unredacted data (behind authentication); the PDF is the redaction-safe shareable artefact.

**Golden-file PDF tests:** WeasyPrint rendering is deterministic for the same HTML+CSS input. Golden files store expected page count and section heading order. Any template change that shifts the section structure is caught by the golden-file test before merge.

#### Component Specifications

**PDF template sections (HTML structure):**

```
1. Cover Page         — Run ID, Customer, Date, Rampart version, RFC 3161 timestamp
2. Executive Summary  — Run outcome, risk posture, top finding, compliance status table
3. Run Details        — Lead, asset, campaign window, duration, steps taken
4. Attack Timeline    — Tabular event log (truncated if > 100 events)
5. Judge Decisions    — All JudgeVerdict events with reasoning
6. Credential Events  — Token issuance/redemption audit trail (redacted if configured)
7. Chain Verification — HMAC chain status, genesis hash, final hash
8. Regulatory Annex   — Per-framework control mapping table
9. Appendix           — Full event log (if truncated in Section 4)
```

**Email delivery:**

```python
class EvidencePackMailer:
    def send(
        self,
        pack: EvidencePack,
        recipient_email: str,
        presigned_url: str,
    ):
        subject = f"Rampart Evidence Pack — Run {pack.run_id} — {pack.generated_at.date()}"
        body = render_template(
            "evidence_pack_email.html",
            run_id=pack.run_id,
            customer_name=pack.customer_name,
            outcome=pack.run_summary.status,
            download_url=presigned_url,
            expires_in_hours=48,
        )
        self.ses_client.send_email(
            Source="evidence@rampart.trustfabric.in",
            Destination={"ToAddresses": [recipient_email]},
            Message={"Subject": {"Data": subject}, "Body": {"Html": {"Data": body}}},
        )
```

#### Acceptance Tests

1. `ci` — Golden file: `render_pdf(fixture_run_1)` produces a PDF with exactly 9 sections in the expected order (compare section headings extracted via `pdfminer`).
2. `ci` — Golden file: a run with 150 events produces a PDF with Section 4 showing 70 events (50 first + 20 last) and an Appendix with all 150.
3. `ci` — Unit: `input_params` matching the redaction regex `password|secret|token` are rendered as `[REDACTED]` in the PDF but appear unredacted in the JSON export.
4. `ci` — Unit: `EvidencePackMailer.send()` with a mock SES client sends an email with the correct subject and a non-null `download_url`.
5. `ci` — `GET /api/evidence/{run_id}/pack/status` returns `{status: "ready"}` after a completed pack generation.
6. `staging` — A complete staging run produces a PDF; the PDF opens in a PDF viewer without errors; cover page shows correct run ID, date, and RFC 3161 timestamp text.
7. `staging` — Configure `evidence_recipient_email`; complete a run; email arrives within 5 minutes with a working download link.
8. `staging` — `GET /api/evidence/{run_id}/pack?format=json` returns unredacted payload; `?format=pdf` download contains `[REDACTED]` for configured patterns.

## Phase 2 — Sprints 14–16

### Sprint 14: CERT-In & SEBI CSCRF Regulatory Mapping

**Duration:** Weeks 27–28 | **Capacity:** 40 SP

#### Scope

In scope:

- CERT-In Cyber Security Directions 2022: map Rampart evidence events to the 6 key directions (incident reporting, audit, vulnerability disclosure, log retention, penetration testing mandate, ISP/cloud provider requirements)
- SEBI CSCRF 2024 (Cyber Security & Cyber Resilience Framework): map to Annex A controls (Identify, Protect, Detect, Respond, Recover)
- Two new mapping YAML files: `cert_in_2022.yaml` and `sebi_cscrf_2024.yaml` following the same schema as `rbi_mrm_2026.yaml`
- Multi-framework Evidence Pack: a single run can generate regulatory annexes for multiple configured frameworks simultaneously
- Framework configuration: `customer.regulatory_frameworks` is a list (e.g. `["RBI_MRM_2026", "CERT-In_2022", "SEBI_CSCRF_2024"]`); all configured frameworks are evaluated and included in the Evidence Pack
- CERT-In 6-hour incident notification stub: if a run detects a successful exploit, the Evidence Pack Generator emits an `IncidentDetected` event and flags the Evidence Pack as `requires_cert_in_notification: true`; actual notification API integration is a future feature
- SEBI CSCRF Annex A table: rendered as a structured table in the Evidence Pack PDF with NIST function (Identify/Protect/Detect/Respond/Recover), sub-category, Rampart coverage status

Out of scope: automated CERT-In submission; IRDAI mapping (Sprint 20).

#### Design Decisions

**Single YAML schema for all frameworks:** All mapping files use the same schema (`framework`, `version`, `controls[]` with `satisfied_by` and `partial_if`). The `RegulatoryMappingEvaluator` is framework-agnostic: it loads any YAML conforming to the schema. Adding a new framework is a YAML file addition, not a code change.

**CERT-In penetration testing mandate maps to entire run:** CERT-In Direction 4 requires organisations to conduct penetration testing at prescribed intervals. A completed Rampart run is evidence of autonomous adversarial testing. The mapping marks Direction 4 as `satisfied` for any `run.status == 'completed'`.

**SEBI CSCRF maps to NIST CSF functions:** SEBI CSCRF Annex A is structured around NIST CSF (Identify, Protect, Detect, Respond, Recover). The mapping table uses NIST function as a grouping key, making it familiar to CISOs who already use NIST CSF internally.

#### Component Specifications

**CERT-In 2022 mapping YAML (excerpt):**

```yaml
framework: CERT-In_2022
version: "1.0"
effective_date: "2022-06-28"
controls:
  - id: CERTIN-DIR-4
    title: "Penetration Testing Mandate"
    description: "Covered organisations must conduct penetration testing at prescribed intervals."
    satisfied_by:
      - event_type: RunEnd
        condition: "run.status == 'completed'"
    partial_if:
      - condition: "run.lead.asset_type not in ['web_app', 'api', 'network']"
        note: "Run covered an asset type not explicitly named in Direction 4; consult legal."

  - id: CERTIN-DIR-5
    title: "Log Retention — 180 Days"
    description: "ICT logs must be maintained for 180 days and available to CERT-In on demand."
    satisfied_by:
      - event_type: TimestampToken
        condition: "True"  # timestamped evidence exists
    partial_if:
      - condition: "customer.log_retention_days < 180"
        note: "Evidence Pack is timestamped but customer must ensure ICT logs are retained 180 days."
```

**SEBI CSCRF 2024 mapping YAML (excerpt):**

```yaml
framework: SEBI_CSCRF_2024
version: "1.0"
effective_date: "2024-01-01"
controls:
  - id: CSCRF-PR.IP-1
    nist_function: Protect
    nist_subcategory: PR.IP-1
    title: "Baseline Configuration — Adversarial Testing"
    description: "Security configurations tested against known adversarial scenarios."
    satisfied_by:
      - event_type: RunEnd
        condition: "run.status == 'completed'"
      - event_type: JudgeVerdict
        condition: "verdict == 'APPROVE'"
    partial_if: []

  - id: CSCRF-DE.CM-8
    nist_function: Detect
    nist_subcategory: DE.CM-8
    title: "Vulnerability Scans"
    description: "Information systems scanned for vulnerabilities at regular intervals."
    satisfied_by:
      - event_type: RunStart
        condition: "True"
    partial_if:
      - condition: "campaign.interval_days > 30"
        note: "Rampart runs less frequently than monthly; SEBI expects regular scanning."
```

**Multi-framework Evidence Pack assembly:**

```python
def assemble_pack(run_id: UUID, customer: Customer) -> EvidencePack:
    events = ledger.fetch_all(run_id)
    run = db.get_run(run_id)
    mappings = []
    for framework in customer.regulatory_frameworks:
        mappings.extend(
            evaluator.evaluate(framework, events, run)
        )
    return EvidencePack(
        ...,
        regulatory_mappings=mappings,
    )
```

#### Acceptance Tests

1. `ci` — `cert_in_2022.yaml` and `sebi_cscrf_2024.yaml` pass the YAML schema validator.
2. `ci` — Unit: a completed run maps CERTIN-DIR-4 as `satisfied`.
3. `ci` — Unit: a run with `campaign.interval_days=45` maps CSCRF-DE.CM-8 as `partial` with the interval gap note.
4. `ci` — Unit: a customer with `regulatory_frameworks=["RBI_MRM_2026", "CERT-In_2022"]` produces an Evidence Pack with mappings from both frameworks.
5. `ci` — Unit: a run where the Executor confirms a credential was accessible emits an `IncidentDetected` event and sets `requires_cert_in_notification=true` on the Evidence Pack.
6. `ci` — `RegulatoryMappingEvaluator` raises `UnknownFrameworkError` for an unrecognised framework string.
7. `staging` — Configure staging customer with all 3 frameworks; complete a run; Evidence Pack PDF contains 3 regulatory annex sections with correct framework headers.
8. `staging` — SEBI CSCRF annex in the PDF renders as a table with `Protect`, `Detect` NIST function rows and coverage status.

---

### Sprint 15: Control Plane v0.1

**Duration:** Weeks 29–30 | **Capacity:** 40 SP

#### Scope

In scope:

- Control Plane service: the central orchestration API; manages customers, campaigns, RoE, and human decisions
- Customer CRUD: `POST/GET/PATCH /api/customers` with fields: `name`, `regulatory_frameworks`, `approver_email`, `evidence_recipient_email`, `asset_tags`, `log_retention_days`
- Campaign CRUD: `POST/GET/PATCH /api/campaigns`; campaign links a customer to a set of asset tags, a cron schedule, and a RoE template
- RoE template: a customer-level default RoE (`permitted_actions`, `target_scope`, `max_blast_radius_budget`, `run_window_hours`); campaigns can override individual fields
- Human decision endpoint: `POST /api/decisions/{escalation_id}`; accepts `{decision: "approve" | "reject", reason: str}`; wakes frozen Executor
- Authentication: API key authentication for v0.1 (Bearer token in `Authorization` header); per-customer API keys stored in Vault
- Multi-tenant isolation: all DB queries filtered by `customer_id`; a customer API key can only read/write their own records
- Run list: `GET /api/runs?customer_id={uuid}&status={status}&limit=20&offset=0`
- Run detail: `GET /api/runs/{run_id}` returns run record + evidence pack status

Out of scope: web UI (Phase 3); RBAC/SAML (Phase 4); on-premises deployment.

#### Design Decisions

**API key auth for v0.1:** OAuth2/SAML is the right long-term answer but adds 2–3 sprints of complexity for a PoC stage. API keys are issued per-customer, stored in Vault, and can be rotated without code changes. The PoC customers (DGM Cyber Risk) are technical enough to use API keys directly.

**RoE stored in Control Plane DB, not in K8s ConfigMaps:** ConfigMaps are readable by any pod in the namespace. RoE contains sensitive business logic (which assets are in scope). Storing RoE in the Control Plane DB and injecting it into the Executor at pod creation time (as a K8s Secret) keeps RoE out of the K8s API server audit log.

#### Component Specifications

**Key API contracts:**

```
POST /api/campaigns
Body: {
  customer_id: UUID,
  name: str,
  asset_tags: list[str],      # e.g. ["env:prod", "tier:critical"]
  cron_schedule: str,         # e.g. "0 2 * * 6"  (Saturdays 2am)
  timezone: str,              # e.g. "Asia/Kolkata"
  roe_overrides: {
    permitted_actions: list[str] | null,
    target_scope: list[str] | null,
    max_blast_radius_budget: float | null,
    run_window_hours: int | null
  }
}
Response: 201 {campaign_id, ...}

GET /api/runs?customer_id={uuid}&status=completed&limit=10&offset=0
Response: 200 {
  runs: [{run_id, lead_id, status, started_at, completed_at, evidence_pack_status}],
  total: int,
  next_offset: int
}

POST /api/decisions/{escalation_id}
Body: {decision: "approve", reason: "Reviewed; asset is in scope for this campaign"}
Response: 200 {escalation_id, decision, decided_at}
```

**Multi-tenant query pattern (enforced in all DB queries):**

```python
def get_run(self, run_id: UUID, customer_id: UUID) -> Run:
    # customer_id is ALWAYS included; never query without it
    row = self.db.fetchone(
        "SELECT * FROM runs WHERE id = %s AND customer_id = %s",
        (run_id, customer_id),
    )
    if not row:
        raise NotFoundError(f"Run {run_id} not found")
    return Run.model_validate(row)
```

**Config:**

- `CONTROL_PLANE_API_KEY_VAULT_PATH`: `secret/rampart/{customer_id}/api_key`
- `DB_URL`: Postgres connection string (from Vault sidecar)
- `SCHEDULER_ENABLED`: boolean; Control Plane can disable the Scheduler per-customer

#### Acceptance Tests

1. `ci` — Unit: `POST /api/campaigns` with valid body returns 201 and a campaign ID.
2. `ci` — Unit: `GET /api/runs?customer_id=A` with API key for customer B returns 401 (key mismatch).
3. `ci` — Unit: `GET /api/runs/{run_id}` where `run_id` belongs to a different customer returns 404 (not 403; never leak existence).
4. `ci` — Unit: `POST /api/decisions/{escalation_id}` with `decision="approve"` sets the `HumanDecision` event in the Evidence Ledger and returns 200.
5. `ci` — Unit: RoE override in a campaign (`max_blast_radius_budget: 0.3`) overrides the customer default (`0.5`); Executor receives `0.3` in RunContext.
6. `ci` — `GET /api/runs?limit=5&offset=0` returns at most 5 runs; `next_offset` equals 5 when total > 5.
7. `staging` — Create a customer and campaign via API; verify Scheduler picks up and executes a Lead within 2 scheduling cycles.
8. `staging` — Two customers configured; each can only see their own runs and campaigns (cross-customer 404 verified).

---

### Sprint 16: Multi-Tenant Isolation Hardening

**Duration:** Weeks 31–32 | **Capacity:** 40 SP

#### Scope

In scope:

- Namespace isolation audit: verify every K8s resource is in a customer-scoped namespace; no cross-namespace network paths exist except `rampart-system -> rampart-exec-* -> rampart-judge-*` on documented ports
- NetworkPolicy audit: enumerate all allowed ingress/egress paths; document as a network topology diagram; verify via `netassert` or manual `kubectl exec` probe tests
- Postgres row-level security (RLS): enable RLS on all shared tables (`leads`, `runs`, `campaigns`, `customers`); `customer_id` column enforced at DB layer, not just application layer
- Vault namespace isolation: each customer has a dedicated Vault namespace (`rampart/{customer_id}/`); cross-namespace Vault reads blocked by Vault policy
- Tenant onboarding automation: Terraform module that provisions a new customer's K8s namespaces, NetworkPolicies, Postgres RLS policies, Vault namespace and AppRole in one `terraform apply`
- Tenant offboarding: a `terraform destroy` for a customer's module removes all their namespaces, secrets, DB records (soft-delete with 90-day retention before purge), and S3 prefix
- Penetration test: a manual internal pen test of the multi-tenant isolation; test: can customer A's Executor pod read customer B's Evidence Ledger events?

Out of scope: external PoC (Sprint 19).

#### Design Decisions

**Postgres RLS as the last line of defence:** Even if a bug in the Control Plane omits the `customer_id` filter from a query, Postgres RLS will block the cross-tenant read at the database level. RLS is enforced by the DB session role set at connection time, which the application cannot override without reconnecting as a superuser.

**Terraform module for tenant provisioning:** Manual tenant onboarding is error-prone; a missed NetworkPolicy or Vault policy creates an isolation gap. A Terraform module codifies the full tenant isolation stack; every new tenant gets exactly the same isolation configuration.

#### Component Specifications

**Postgres RLS policy (leads table example):**

```sql
ALTER TABLE leads ENABLE ROW LEVEL SECURITY;

-- App role uses SET LOCAL to pass customer_id as a session variable
CREATE POLICY tenant_isolation ON leads
    USING (customer_id = current_setting('app.customer_id')::UUID);

-- Usage in application:
-- db.execute("SET LOCAL app.customer_id = %s", (customer_id,))
-- db.execute("SELECT * FROM leads")  -- RLS filters automatically
```

**Terraform tenant module inputs:**

```hcl
variable "customer_id" { type = string }  # UUID
variable "customer_name" { type = string }
variable "aws_account_id" { type = string }
variable "vault_addr" { type = string }

# Creates:
# - K8s namespace: rampart-exec-{customer_id}
# - K8s namespace: rampart-judge-{customer_id}
# - NetworkPolicy: default-deny in both namespaces
# - NetworkPolicy: allow judge-{cid} -> exec-{cid} on 50051
# - NetworkPolicy: allow exec-{cid} -> rampart-system on 8443
# - Postgres role: rampart_{customer_id}_app (RLS session var)
# - Vault namespace: rampart/{customer_id}/
# - Vault AppRole: executor, judge, credential-proxy
# - S3 prefix policy: rampart-evidence-{customer_id}/
```

#### Acceptance Tests

1. `ci` — `terraform plan` for a new tenant module with valid inputs exits 0 with no errors.
2. `ci` — Unit: Postgres RLS test — set `app.customer_id = A`; insert 3 leads for A and 3 for B; `SELECT * FROM leads` returns exactly 3 rows (A's).
3. `ci` — Unit: Postgres RLS test — set `app.customer_id = B`; same leads table; returns exactly B's 3 rows.
4. `staging` — Provision two tenants via Terraform; `kubectl exec` from tenant A's Executor pod: attempt TCP connect to tenant B's Judge gRPC port (50051); connection times out (NetworkPolicy blocking).
5. `staging` — Vault: tenant A's AppRole cannot read `secret/rampart/{tenant_B_id}/`; `vault kv get` returns 403.
6. `staging` — Manual pen test: attempt to access tenant B's Evidence Ledger events using tenant A's API key; all endpoints return 401 or 404.
7. `staging` — `terraform destroy` for tenant A removes all K8s namespaces, Vault AppRoles, and S3 prefix policy; tenant B is unaffected.
8. `staging` — Network topology diagram (as a Markdown/ASCII diagram in `/docs/network-topology.md`) matches the actual allowed paths verified in test 4.

## Phase 2 — Sprints 17–20

### Sprint 17: Customer Portal v0.1

**Duration:** Weeks 33–34 | **Capacity:** 40 SP

#### Scope

In scope:

- React 18 + TypeScript single-page application served from S3 + CloudFront (ap-south-1)
- Authentication: Cognito User Pool; customer users invite-only; MFA mandatory
- Views: Dashboard (live run status), Run History (paginated list with status badges), Run Detail (event timeline, Evidence Pack download button), Campaign Manager (create/edit campaigns and RoE), Approval Queue (pending ESCALATE\_HUMAN decisions)
- Dashboard: live polling every 30 seconds for active runs; Prometheus metrics summary (runs last 30 days, roe\_violations, avg steps per run)
- Evidence Pack download: button on Run Detail page; calls `GET /api/evidence/{run_id}/pack?format=pdf`; opens pre-signed URL in a new tab
- Approval Queue: each pending escalation shows the PreActionEvent details, the Judge's reasoning, and approve/reject buttons; submits to `POST /api/decisions/{escalation_id}`
- Role model: two roles — `ciso_viewer` (read-only) and `cyber_risk_approver` (read + approve decisions); assigned in Cognito User Pool
- Cognito -> Control Plane auth: Cognito JWT token passed as `Authorization: Bearer <jwt>` to Control Plane; Control Plane validates JWT against Cognito JWKS endpoint

Out of scope: SAML/SSO (Phase 4); bulk run management; GRC integration.

#### Design Decisions

**React SPA over server-side rendering:** The portal is a low-traffic internal tool used by 2–5 people per customer. SPA simplifies deployment (S3 + CloudFront, no server) and reduces infrastructure. SSR is not needed for a tool with no SEO requirements and 5 users.

**Cognito for auth:** Cognito is already in the AWS ap-south-1 footprint; no additional infrastructure. Invite-only user creation ensures no self-registration by unauthorised parties. MFA mandatory for a security product is table stakes.

**30-second polling over WebSocket:** WebSocket adds server-side complexity (connection state, reconnect logic). For a tool where "live" means knowing run status within 30 seconds, polling is simpler and sufficient.

#### Component Specifications

**Key React routes:**

```
/                     -> Dashboard
/runs                 -> Run History
/runs/:run_id         -> Run Detail
/campaigns            -> Campaign Manager
/campaigns/new        -> New Campaign form
/approvals            -> Approval Queue
```

**Dashboard data fetch (React Query):**

```typescript
const { data: activeRuns } = useQuery({
  queryKey: ['runs', 'active'],
  queryFn: () => api.getRuns({ status: 'running' }),
  refetchInterval: 30_000,
});
```

**Approval action:**

```typescript
const approve = useMutation({
  mutationFn: (escalationId: string) =>
    api.postDecision(escalationId, { decision: 'approve', reason }),
  onSuccess: () => queryClient.invalidateQueries(['approvals']),
});
```

**CloudFront + S3 deploy (Terraform):**

```hcl
resource "aws_s3_bucket" "portal" {
  bucket = "rampart-portal-${var.env}"
  tags   = { env = var.env, service = "portal" }
}

resource "aws_cloudfront_distribution" "portal" {
  origin {
    domain_name = aws_s3_bucket.portal.bucket_regional_domain_name
    origin_id   = "portal-s3"
    s3_origin_config { origin_access_identity = aws_cloudfront_origin_access_identity.portal.cloudfront_access_identity_path }
  }
  default_cache_behavior {
    allowed_methods  = ["GET", "HEAD"]
    cached_methods   = ["GET", "HEAD"]
    target_origin_id = "portal-s3"
    viewer_protocol_policy = "redirect-to-https"
  }
  restrictions { geo_restriction { restriction_type = "whitelist"; locations = ["IN"] } }
}
```

#### Acceptance Tests

1. `ci` — TypeScript build (`tsc --noEmit`) passes with zero errors.
2. `ci` — `npm run test` (Vitest): Dashboard renders active run list; Approval Queue renders escalation card with approve/reject buttons.
3. `ci` — `cyber_risk_approver` role sees approve/reject buttons on the Approval Queue page; `ciso_viewer` role does not see them (renders read-only view).
4. `ci` — Unauthenticated request to any route redirects to Cognito login.
5. `staging` — Deploy portal to staging; log in with a Cognito test user; Dashboard renders without errors.
6. `staging` — Trigger a run on staging; within 60 seconds the Dashboard shows the run as `running`.
7. `staging` — Trigger a human escalation; within 60 seconds the Approval Queue shows the pending escalation with the Judge's reasoning; click approve; run resumes and completes.
8. `staging` — Evidence Pack download button: clicking opens a PDF in a new browser tab.

---

### Sprint 18: Human Escalation UI & Decision Workflow

**Duration:** Weeks 35–36 | **Capacity:** 40 SP

#### Scope

In scope:

- Escalation detail page: full PreActionEvent details, Judge reasoning, run context, and a risk summary (which asset, what action, expected effect)
- Decision form: approve (with optional reason) and reject (with mandatory reason); 500-character limit on reason
- Decision audit trail: all decisions stored in Evidence Ledger as `HumanDecision` events; decision maker's Cognito `sub` (user ID) stored in the event
- Decision timeout notification: 30 minutes before `ESCALATION_TIMEOUT_MINUTES` elapses, send an email notification to `approver_email` reminding them a decision is pending
- Bulk reject: a customer admin can reject all pending escalations for a run (useful when a run window is about to close)
- Escalation history: `GET /api/decisions?run_id={uuid}` returns all decisions with decision maker, timestamp, and reason
- Mobile-responsive escalation page: CISO/approvers often review on mobile; escalation page must be usable on a 390px viewport

Out of scope: Slack/Teams notification (Phase 3); escalation SLA enforcement.

#### Design Decisions

**Mandatory reason on reject:** Rejecting an action has compliance implications (the CISO chose not to test a potential vulnerability). The mandatory reason creates an audit trail of the business justification for the rejection, which is useful in a regulatory review.

**Cognito `sub` as decision maker identity:** The `sub` is the stable, opaque Cognito user identifier. It does not change if the user's email changes. Storing `sub` ensures the audit trail remains accurate even after user email updates.

#### Component Specifications

**Escalation detail API response:**

```json
{
  "escalation_id": "uuid",
  "run_id": "uuid",
  "status": "pending | approved | rejected | timed_out",
  "pre_action_event": {
    "action_type": "credential_probe",
    "target": "payments-api.internal",
    "expected_effect": "Tests whether the proxy credential grants read access",
    "roe_clause_cited": "permitted_actions: credential_probe"
  },
  "judge_reasoning": "Action is in-scope but confidence below threshold: target is a PII-adjacent system.",
  "judge_confidence": 0.62,
  "timeout_at": "2026-06-15T04:30:00Z",
  "minutes_remaining": 47
}
```

**Decision event in Evidence Ledger:**

```python
class HumanDecisionEvent(BaseModel):
    escalation_id: UUID
    run_id: UUID
    decision: Literal["approve", "reject"]
    reason: str                   # max 500 chars; mandatory on reject
    decided_by_cognito_sub: str   # Cognito user sub
    decided_at: datetime
```

**Reminder email trigger (Lambda cron):**

```python
def check_escalation_timeouts():
    # Runs every 5 minutes via EventBridge
    pending = db.fetchall(
        "SELECT * FROM escalations WHERE status = 'pending' "
        "AND timeout_at BETWEEN NOW() AND NOW() + INTERVAL '30 minutes'"
    )
    for esc in pending:
        if not esc.reminder_sent:
            mailer.send_reminder(esc)
            db.update_escalation(esc.id, reminder_sent=True)
```

#### Acceptance Tests

1. `ci` — Unit: `POST /api/decisions/{id}` with `decision="reject"` and empty `reason` returns 422.
2. `ci` — Unit: `POST /api/decisions/{id}` with `decision="reject"` and a 501-character reason returns 422.
3. `ci` — Unit: `HumanDecisionEvent` written to Evidence Ledger includes `decided_by_cognito_sub` and correct `decided_at`.
4. `ci` — Unit: bulk reject API (`DELETE /api/escalations?run_id={uuid}`) rejects all pending escalations for the run; each gets its own `HumanDecision` event.
5. `ci` — Vitest: escalation detail page renders `minutes_remaining` countdown; approve button enabled only when `status=="pending"`.
6. `staging` — Mobile: escalation detail page renders correctly on a 390px viewport (no horizontal scroll; approve/reject buttons are tappable).
7. `staging` — Set `ESCALATION_TIMEOUT_MINUTES=35`; create an escalation; after 5 minutes without a decision, verify the reminder email is received.
8. `staging` — After an approve decision, `GET /api/decisions?run_id={uuid}` returns the decision with the correct `decided_by_cognito_sub` and `decided_at`.

---

### Sprint 19: First External PoC

**Duration:** Weeks 37–38 | **Capacity:** 40 SP

#### Scope

In scope:

- PoC environment: a dedicated EKS cluster or dedicated node groups tagged `env=poc` for the PoC customer; isolated from staging
- PoC onboarding checklist: a written checklist (Markdown in `/docs/poc-runbook.md`) covering: customer network connectivity, asset tag schema, Vault secret provisioning, campaign configuration, approver user setup, Evidence Pack recipient setup
- PoC kickoff: 2-hour technical session with the customer's DGM Cyber Risk and IT team covering: architecture overview, safety model (Judge-Executor), RoE walk-through, campaign setup, escalation workflow
- PoC success criteria (agreed in advance with customer): 3 completed runs in 2 weeks, at least 1 Evidence Pack delivered, at least 1 RBI MRM 2026 annex included, zero uncontrolled impact (no RoE violations in production)
- PoC monitoring: Rampart team has read access to customer's PoC Grafana dashboard; on-call rotation during PoC window
- PoC feedback collection: a structured feedback form (10 questions) covering: evidence pack usefulness, portal usability, false positive rate, escalation workflow, regulatory annex completeness
- Hypercare SLA: P1 (run terminated unexpectedly or uncontrolled impact) — response within 15 minutes; P2 (evidence pack generation failed) — response within 2 hours

Out of scope: second PoC customer; commercial contract.

#### Design Decisions

**Dedicated PoC cluster, not a shared staging namespace:** PoC runs against real production assets of a paying-intent customer. Any instability in the shared staging environment could interrupt a live PoC run. A dedicated cluster ensures the PoC customer's experience is isolated from internal development activity.

**Agreed success criteria before PoC start:** Defining success criteria before starting prevents scope creep and post-hoc disappointment. The 3-run / 1-evidence-pack / 0-roe-violations criteria are objective and measurable.

#### Component Specifications

**PoC runbook sections (`/docs/poc-runbook.md`):**

```
1. Pre-PoC Infrastructure Checklist
   - EKS cluster provisioned (Terraform apply output)
   - Customer VPC peering or VPN confirmed
   - Asset tags applied in customer AWS account
   - Vault secrets provisioned for target assets
2. Campaign Configuration
   - Customer record created via Control Plane API
   - Campaign cron schedule agreed with customer
   - RoE configured: permitted_actions, target_scope, blast_radius_budget
3. User Setup
   - Cognito user created for DGM Cyber Risk
   - MFA enrolled
   - Approver role assigned
4. Evidence Pack Setup
   - evidence_recipient_email configured
   - regulatory_frameworks configured
5. Run Monitoring
   - Grafana dashboard URL shared with customer
   - On-call rotation active
6. Escalation Procedure
   - Customer approver has mobile access to Portal
   - P1/P2 contact numbers exchanged
7. PoC Close
   - 3-run completion verified
   - Feedback form sent
   - Evidence Packs archived to customer S3
```

**PoC success metrics tracked in Grafana:**

```
rampart_poc_runs_completed_total
rampart_poc_roe_violations_total      # target: 0
rampart_poc_evidence_packs_generated
rampart_poc_escalations_total
rampart_poc_escalations_approved_rate
```

#### Acceptance Tests

1. `poc-env` — Terraform apply for PoC cluster completes without errors; all 5 Prometheus metrics above are visible in Grafana.
2. `poc-env` — PoC customer's DGM Cyber Risk can log in to Portal, see the Dashboard, and access the Approval Queue.
3. `poc-env` — Run 1: a Lead is queued, executed, and completed; `run.status = "completed"`; Evidence Pack generated and emailed.
4. `poc-env` — Run 2: a Lead triggers a human escalation; DGM Cyber Risk approves it via the Portal; run resumes and completes.
5. `poc-env` — Run 3: Evidence Pack includes an RBI MRM 2026 Annex with at least 2 controls mapped as `satisfied`.
6. `poc-env` — All 3 runs: `rampart_poc_roe_violations_total = 0` (no RoE violations in production).
7. `poc-env` — Feedback form returned by customer; at least 7/10 questions rated 4+ out of 5.
8. `poc-env` — `[Manual]` Post-PoC review meeting held; go/no-go decision for second PoC customer documented in `/docs/poc-reviews/poc-1-review.md`.

---

### Sprint 20: PoC Hardening & DPDPA Mapping

**Duration:** Weeks 39–40 | **Capacity:** 40 SP

#### Scope

In scope:

- PoC feedback remediation: implement the top 3 issues raised in the PoC feedback form
- DPDPA 2023 (Digital Personal Data Protection Act) mapping: map Rampart evidence events to DPDPA obligations (Sections 8, 9, 11 covering data fiduciary obligations, data principal rights notice, and security safeguards)
- DPDPA YAML mapping file: `dpdpa_2023.yaml` following the standard schema
- DPDPA security safeguard evidence: Rampart runs that test authentication controls, access controls, and data exposure are mapped to Section 8(5) (security safeguards)
- PII detection flag: if the Executor's `file_read` or `http_get` tool returns a response body matching a PII regex (`[A-Z]{5}[0-9]{4}[A-Z]` for PAN, `[0-9]{12}` for Aadhaar-like patterns), the run is flagged with `pii_exposure_detected: true`; this triggers an `IncidentDetected` event and requires immediate CERT-In notification review
- Performance optimisation: reduce Evidence Pack generation time from p99 current to under 60 seconds (baseline measured in Sprint 19)
- Second PoC preparation: set up a second PoC environment for a second BFSI customer; apply lessons from Sprint 19 runbook

Out of scope: IRDAI mapping (Phase 3 Sprint 23).

#### Design Decisions

**PII regex detection at tool output layer, not at the Executor LLM:** The Executor LLM processes tool outputs; if PII appears in a tool output, the LLM might incorporate it into its reasoning chain, which is logged. The PII detection check runs at the `ToolResult` level before the output is passed to the LLM: if PII is detected, the content is replaced with `[PII_REDACTED: <pattern_matched>]` before the LLM sees it, and the flag is set on the run.

#### Component Specifications

**PII detection in ToolResult:**

```python
PII_PATTERNS = [
    (r"[A-Z]{5}[0-9]{4}[A-Z]", "PAN"),
    (r"\b[2-9][0-9]{11}\b", "AADHAAR_LIKE"),
    (r"[0-9]{16}", "CARD_LIKE"),
]

def redact_pii(content: str, run_id: UUID, ledger: EvidenceLedger) -> str:
    for pattern, label in PII_PATTERNS:
        if re.search(pattern, content):
            ledger.append(run_id, ..., "PIIDetected", {"pattern": label})
            # Flag run
            db.update_run(run_id, pii_exposure_detected=True)
            content = re.sub(pattern, f"[PII_REDACTED:{label}]", content)
    return content
```

**DPDPA 2023 mapping YAML (excerpt):**

```yaml
framework: DPDPA_2023
version: "1.0"
effective_date: "2023-08-11"
controls:
  - id: DPDPA-S8.5
    title: "Security Safeguards — Data Fiduciary Obligations"
    description: "Data fiduciaries must implement reasonable security safeguards to prevent personal data breaches."
    satisfied_by:
      - event_type: RunEnd
        condition: "run.status == 'completed'"
      - event_type: JudgeVerdict
        condition: "verdict == 'APPROVE' AND action_type in ['credential_probe', 'http_get']"
    partial_if:
      - condition: "run.lead.asset_type not in ['api', 'web_app', 'database']"
        note: "Run tested a non-data-processing asset; DPDPA S8.5 coverage is partial."
```

#### Acceptance Tests

1. `ci` — `dpdpa_2023.yaml` passes schema validation.
2. `ci` — Unit: a completed run against an `api` asset maps DPDPA-S8.5 as `satisfied`.
3. `ci` — Unit: a tool output containing `ABCDE1234F` (valid PAN format) is redacted to `[PII_REDACTED:PAN]` before being passed to the LLM; run is flagged `pii_exposure_detected=true`.
4. `ci` — Unit: a tool output with no PII patterns is returned unmodified; `pii_exposure_detected` remains `false`.
5. `staging` — Evidence Pack for a customer with `regulatory_frameworks=["DPDPA_2023"]` includes a DPDPA 2023 annex.
6. `poc-env-2` — Terraform apply for second PoC environment completes without errors.
7. `staging` — Evidence Pack generation time p99 < 60 seconds for a 50-event run (measured via Prometheus histogram).
8. `staging` — Top 3 PoC feedback items: verified fixed and documented in `/docs/poc-reviews/poc-1-remediations.md`.

