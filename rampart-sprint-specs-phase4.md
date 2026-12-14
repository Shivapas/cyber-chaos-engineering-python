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

# Rampart Sprint Specifications — Phase 4

## Phase 4 — Sprints 31–36

### Sprint 31: Discovery v1.0 — Azure Asset Enumeration

**Duration:** Weeks 61–62 | **Capacity:** 40 SP

#### Scope

In scope:

- Azure Discovery Agent: a Discovery Loop plugin that enumerates Azure assets using the Azure Resource Manager (ARM) REST API and the Microsoft Graph API
- Asset types discovered: Azure VMs, App Services, Function Apps, SQL databases, Storage Accounts, Key Vaults, API Management gateways, Cosmos DB instances, Azure Kubernetes Service clusters
- Authentication: service principal with `Reader` role at the subscription level; credentials stored in Vault under `secret/rampart/{customer_id}/cloud_accounts/azure/{subscription_id}`
- Signal types emitted: `AzureResourceInventory` (asset list), `AzureRBACOverpermission` (service principals with Owner/Contributor on sensitive resources), `AzurePublicEndpointExposure` (assets with public IP or public network access enabled), `AzureKeyVaultAccessPolicy` (overly broad access policies)
- Pagination: ARM API uses `nextLink` for pagination; agent follows all pages before emitting a signal
- Multi-subscription: a single Azure integration config can list multiple `subscription_ids`; the agent iterates all
- Lead generation from Azure signals: `AzurePublicEndpointExposure` with a `critical` or `high` asset generates a Lead; exploitability score gets a +0.2 bonus for public exposure
- Azure-specific tool: `AzureResourceProbeToolset` with tools `azure_list_resources`, `azure_check_rbac`, `azure_check_network_exposure`; registered in the tool library alongside existing AWS tools

Out of scope: Azure AD / Entra ID deep enumeration (Phase 5); Azure Policy evaluation.

#### Design Decisions

**Reader role only for Discovery; no write access:** The Discovery Loop is read-only by design. Azure Reader role provides access to list all resources and their properties without any write capability. If a future attack tool needs to simulate an Azure misconfiguration, it uses the Executor's short-lived credential token — not the discovery service principal.

**ARM API over Azure CLI:** The ARM REST API is stable, versioned, and doesn't require the Azure CLI to be installed in the Discovery pod. It also supports pagination and filtering natively. The discovery pod remains distroless.

#### Component Specifications

**Azure discovery plugin interface:**

```python
class AzureDiscoveryPlugin(BaseDiscoveryPlugin):
    name = "azure"

    def __init__(self, vault_client: VaultClient, customer_id: UUID):
        self.vault_client = vault_client
        self.customer_id = customer_id

    def discover(self, subscription_id: str) -> list[Asset]:
        creds = self.vault_client.read(
            f"secret/rampart/{self.customer_id}/cloud_accounts/azure/{subscription_id}"
        )
        client = AzureRMClient(
            tenant_id=creds["tenant_id"],
            client_id=creds["client_id"],
            client_secret=creds["client_secret"],
            subscription_id=subscription_id,
        )
        assets = []
        for resource_type in SUPPORTED_AZURE_RESOURCE_TYPES:
            page = client.list_resources(resource_type)
            while page:
                assets.extend([self._map_to_asset(r) for r in page.value])
                page = client.list_resources(resource_type, next_link=page.next_link) if page.next_link else None
        return assets

SUPPORTED_AZURE_RESOURCE_TYPES = [
    "Microsoft.Compute/virtualMachines",
    "Microsoft.Web/sites",
    "Microsoft.Sql/servers",
    "Microsoft.Storage/storageAccounts",
    "Microsoft.KeyVault/vaults",
    "Microsoft.ApiManagement/service",
    "Microsoft.DocumentDB/databaseAccounts",
    "Microsoft.ContainerService/managedClusters",
]
```

**Lead enrichment for Azure public exposure:**

```python
def enrich_azure_lead(lead: Lead, signal: AzurePublicEndpointExposureSignal) -> Lead:
    if signal.has_public_ip and lead.asset.criticality in ("critical", "high"):
        lead.exploitability_score = min(lead.exploitability_score + 0.2, 1.0)
        lead.enrichment_notes.append("Azure public endpoint exposure: +0.2 exploitability bonus")
    return lead
```

#### Acceptance Tests

1. `ci` — Unit: `AzureDiscoveryPlugin.discover()` follows `nextLink` pagination; a mock ARM API returning 2 pages of 100 resources each yields 200 assets.
2. `ci` — Unit: an asset with `has_public_ip=True` and `criticality='critical'` gets a +0.2 exploitability bonus, capped at 1.0.
3. `ci` — Unit: `AzureRMClient` constructs the correct ARM API URL for `Microsoft.Compute/virtualMachines`.
4. `ci` — Unit: multi-subscription config iterates all subscription IDs and merges asset lists.
5. `staging` — Connect an Azure subscription with `Reader` role; run Discovery; `AzureResourceInventory` signal emitted; asset count matches Azure Portal count (±5%).
6. `staging` — A staging Azure Storage Account with public access enabled generates an `AzurePublicEndpointExposure` signal and a Lead.
7. `staging` — Lead from Azure asset includes `enrichment_notes` with the public endpoint bonus line.
8. `staging` — Discovery pod: `kubectl exec` returns "OCI runtime exec failed" (distroless; no shell).

---

### Sprint 32: Discovery v1.0 — GCP Asset Enumeration

**Duration:** Weeks 63–64 | **Capacity:** 40 SP

#### Scope

In scope:

- GCP Discovery Agent: a Discovery Loop plugin using the Cloud Asset Inventory API and Cloud Resource Manager API
- Asset types: GCP Compute Engine VMs, Cloud Run services, Cloud Functions, Cloud SQL, Cloud Storage buckets, GKE clusters, BigQuery datasets, Cloud KMS key rings
- Authentication: GCP service account with `roles/viewer` and `roles/cloudasset.viewer` at the project or organisation level; credentials (JSON key or Workload Identity Federation token) stored in Vault
- Signal types: `GCPAssetInventory`, `GCPPublicBucketExposure` (Storage buckets with `allUsers` or `allAuthenticatedUsers` IAM bindings), `GCPOverprivilegedServiceAccount` (service accounts with project-level owner/editor binding), `GCPPublicCloudRunService`
- Cloud Asset Inventory API: used for bulk enumeration; avoids per-resource-type API calls; a single `assets.list` with `asset_types` filter covers all supported types
- Lead generation: `GCPPublicBucketExposure` with a `critical` or `high` asset generates a Lead; same +0.2 exploitability bonus as Azure public exposure
- Three-cloud tool library: with Azure (Sprint 31) and GCP (Sprint 32) complete, the tool library covers AWS, Azure, and GCP; tool selection in Executor is cloud-agnostic via `asset.cloud_provider` field

Out of scope: GCP Org Policy evaluation; VPC Service Controls analysis.

#### Design Decisions

**Cloud Asset Inventory API over per-resource APIs:** The Cloud Asset Inventory API returns all resources across all supported types in a single paginated call. This is significantly more efficient than calling separate APIs for each resource type (which would require 8+ API calls per project). It also returns a consistent snapshot of asset state at a point in time.

#### Component Specifications

**GCP discovery plugin:**

```python
class GCPDiscoveryPlugin(BaseDiscoveryPlugin):
    name = "gcp"

    ASSET_TYPES = [
        "compute.googleapis.com/Instance",
        "run.googleapis.com/Service",
        "cloudfunctions.googleapis.com/CloudFunction",
        "sqladmin.googleapis.com/Instance",
        "storage.googleapis.com/Bucket",
        "container.googleapis.com/Cluster",
        "bigquery.googleapis.com/Dataset",
        "cloudkms.googleapis.com/KeyRing",
    ]

    def discover(self, project_id: str) -> list[Asset]:
        client = AssetServiceClient(credentials=self._get_credentials(project_id))
        assets = []
        request = ListAssetsRequest(
            parent=f"projects/{project_id}",
            asset_types=self.ASSET_TYPES,
            content_type=ContentType.RESOURCE,
        )
        for page in client.list_assets(request=request).pages:
            assets.extend([self._map_to_asset(a) for a in page.assets])
        return assets
```

**Cloud-agnostic tool dispatch in Executor:**

```python
def get_tool_for_asset(asset: Asset) -> BaseToolset:
    dispatch = {
        "aws": AWSToolset,
        "azure": AzureRMToolset,
        "gcp": GCPToolset,
        "on_prem": GenericHTTPToolset,
    }
    toolset_class = dispatch.get(asset.cloud_provider, GenericHTTPToolset)
    return toolset_class(asset=asset)
```

#### Acceptance Tests

1. `ci` — Unit: `GCPDiscoveryPlugin.discover()` follows pagination; a mock Cloud Asset Inventory API returning 3 pages yields all assets.
2. `ci` — Unit: a GCS bucket with `allUsers` IAM binding generates a `GCPPublicBucketExposure` signal.
3. `ci` — Unit: `get_tool_for_asset` with `cloud_provider='gcp'` returns `GCPToolset`; with `'unknown'` returns `GenericHTTPToolset`.
4. `staging` — Connect a GCP project with `roles/viewer` + `roles/cloudasset.viewer`; run Discovery; `GCPAssetInventory` signal emitted; asset count matches Cloud Console (±5%).
5. `staging` — A staging GCS bucket with `allUsers` read access generates a `GCPPublicBucketExposure` signal and a Lead.
6. `staging` — A GCP asset Lead generates an Evidence Pack with the correct `cloud_provider: gcp` field.
7. `staging` — Three-cloud campaign: a customer with AWS, Azure, and GCP integrations runs a combined campaign; Leads from all three clouds appear in the Portal.
8. `staging` — Tool dispatch: an Executor run against a GCP asset uses `GCPToolset`; Evidence Ledger event shows `tool_provider: gcp`.

---

### Sprint 33: Multi-Cloud Tool Library Expansion

**Duration:** Weeks 65–66 | **Capacity:** 40 SP

#### Scope

In scope:

- 12 new attack tools added to the tool library (4 per cloud: AWS, Azure, GCP)
- AWS tools: `aws_s3_acl_probe` (check bucket ACL from an assumed role), `aws_iam_priv_esc_check` (enumerate IAM policy boundaries), `aws_secrets_manager_read_attempt` (try reading a secret with the credential token), `aws_lambda_env_exfil_probe` (read Lambda environment variables via the API)
- Azure tools: `azure_key_vault_access_probe` (attempt to list Key Vault secrets), `azure_storage_sas_bypass_check` (check if SAS tokens can be generated without expiry), `azure_function_config_read` (read Function App application settings), `azure_mi_token_exfil_probe` (attempt to retrieve a Managed Identity token from the IMDS endpoint)
- GCP tools: `gcp_gcs_bucket_object_list` (list bucket objects from a service account token), `gcp_secretmanager_access_probe` (attempt to read a secret version), `gcp_gke_cluster_creds_probe` (request cluster credentials), `gcp_bq_dataset_query_probe` (attempt a BigQuery SELECT against a dataset)
- Each tool follows the standard `BaseTool` interface: `name`, `description`, `input_schema`, `execute(params, credential_token) -> ToolResult`
- RoE integration: each new tool is listed in the `permitted_actions` enumeration in the RoE schema; customers opt in per tool
- Tool documentation: each tool has a one-page spec in `/docs/tools/{tool_name}.md` covering input params, output schema, RoE prerequisites, and example Evidence Ledger event

Out of scope: lateral movement chains across cloud providers; automated exploit chaining.

#### Design Decisions

**4 tools per cloud, symmetric:** Symmetry across clouds makes the tool library predictable for customers and for Rampart’s own test coverage. Each cloud gets one storage probe, one secrets/key probe, one compute/function probe, and one identity/token probe. This covers the four most common cloud-native attack vectors (data exposure, secrets access, compute misconfiguration, identity abuse) for each provider.

#### Component Specifications

**BaseTool interface (unchanged; shown for reference):**

```python
class BaseTool(ABC):
    name: str
    description: str
    input_schema: type[BaseModel]

    @abstractmethod
    def execute(
        self,
        params: BaseModel,
        credential_token: CredentialToken,
        run_context: RunContext,
    ) -> ToolResult:
        ...

class ToolResult(BaseModel):
    tool_name: str
    success: bool
    output: dict
    pii_detected: bool = False
    evidence_summary: str  # max 500 chars; appended to Evidence Ledger
```

**Example: `gcp_secretmanager_access_probe`:**

```python
class GCPSecretManagerAccessProbeParams(BaseModel):
    project_id: str
    secret_name: str

class GCPSecretManagerAccessProbeTool(BaseTool):
    name = "gcp_secretmanager_access_probe"
    description = "Attempts to read a GCP Secret Manager secret version using the provided credential token. Reports whether access was granted."
    input_schema = GCPSecretManagerAccessProbeParams

    def execute(self, params, credential_token, run_context) -> ToolResult:
        raw_cred = credential_proxy.redeem(credential_token)
        try:
            client = SecretManagerServiceClient(
                credentials=service_account.Credentials.from_service_account_info(raw_cred)
            )
            name = f"projects/{params.project_id}/secrets/{params.secret_name}/versions/latest"
            response = client.access_secret_version(request={"name": name})
            payload = response.payload.data.decode()
            pii = pii_detector.detect(payload)
            return ToolResult(
                tool_name=self.name, success=True,
                output={"access_granted": True, "payload_length": len(payload)},
                pii_detected=bool(pii),
                evidence_summary=f"GCP Secret Manager access GRANTED for {params.secret_name}. PII detected: {bool(pii)}.",
            )
        except PermissionDenied:
            return ToolResult(
                tool_name=self.name, success=True,
                output={"access_granted": False},
                evidence_summary=f"GCP Secret Manager access DENIED for {params.secret_name}.",
            )
```

#### Acceptance Tests

1. `ci` — Unit: all 12 new tools implement `BaseTool`; `name`, `description`, `input_schema` are set.
2. `ci` — Unit: `gcp_secretmanager_access_probe` with mock `PermissionDenied` returns `{access_granted: False, pii_detected: False}`.
3. `ci` — Unit: `gcp_secretmanager_access_probe` with mock secret payload containing an AADHAAR-like number sets `pii_detected=True`.
4. `ci` — Unit: `azure_mi_token_exfil_probe` with a mock IMDS endpoint returning a valid token returns `{access_granted: True}`.
5. `ci` — All 12 new tool names appear in the `permitted_actions` enum in the RoE schema.
6. `ci` — All 12 tool documentation files exist under `/docs/tools/`.
7. `staging` — `aws_s3_acl_probe` run against a staging S3 bucket with a deliberately permissive ACL returns `access_granted: True` and writes an Evidence Ledger event.
8. `staging` — `gcp_bq_dataset_query_probe` run against a staging BigQuery dataset returns a ToolResult; PII detection runs on the query result.

---

### Sprint 34: Partner Integrations — Stripe Billing & AWS Marketplace

**Duration:** Weeks 67–68 | **Capacity:** 40 SP

#### Scope

In scope:

- Stripe billing integration: `stripe` Python SDK; `customer.created` Cognito trigger creates a Stripe Customer; `POST /api/billing/subscribe` creates a Stripe Subscription for the selected tier (Starter, Growth, Enterprise via Stripe Products); usage metering POSTs to Stripe Metered Billing for overage runs
- Stripe webhooks: `customer.subscription.updated` and `customer.subscription.deleted` received by `POST /api/billing/webhooks/stripe`; on deletion, customer tier set to `suspended`; runs blocked for `suspended` tier
- Stripe webhook security: `stripe.Webhook.construct_event` with the endpoint signing secret
- AWS Marketplace listing: Rampart listed as a SaaS product on AWS Marketplace; `AWS_MARKETPLACE_ENTITLEMENT_SERVICE` integration to verify entitlement before activating a customer; `POST /api/billing/marketplace/aws` handles the registration callback
- Pricing tiers:
  - Starter: ₹75,000/month flat; 5 runs/month included; ₹3,500/overage run
  - Growth: ₹250,000/month flat; 50 runs/month included; ₹2,000/overage run
  - Enterprise: custom; billed offline; Stripe metered billing for usage reporting only
- Invoice PDF: Stripe's default invoice PDF used; Rampart adds a `metadata.regulatory_frameworks` field on the Stripe Customer object for finance team reference
- Billing portal: Stripe Customer Portal (`stripe.billing_portal.Session`) exposed via `GET /api/billing/portal`; redirects the customer to Stripe-hosted subscription management

Out of scope: Azure Marketplace listing (Phase 5); GCP Marketplace.

#### Design Decisions

**Stripe Metered Billing for overage only (not for all runs):** Flat-rate billing with overage is the simplest model for the customer to predict and budget. Pure metered billing (pay-per-run) creates anxiety about costs and makes budgeting difficult for BFSI CISOs who have fixed security budgets. The flat rate covers the base tier; overage is metered to avoid abuse.

#### Component Specifications

**Stripe subscription creation:**

```python
import stripe

TIER_PRICE_IDS = {
    "starter": "price_starter_monthly_75k",
    "growth": "price_growth_monthly_250k",
    "enterprise": "price_enterprise_custom",
}

def create_subscription(customer_id: UUID, tier: str) -> str:
    """Returns Stripe subscription ID."""
    rampart_customer = db.get_customer(customer_id)
    sub = stripe.Subscription.create(
        customer=rampart_customer.stripe_customer_id,
        items=[{"price": TIER_PRICE_IDS[tier]}],
        metadata={"rampart_customer_id": str(customer_id)},
    )
    db.update_customer(customer_id, tier=tier, stripe_subscription_id=sub.id)
    return sub.id
```

**Stripe webhook handler:**

```python
@router.post("/api/billing/webhooks/stripe")
async def stripe_webhook(request: Request):
    payload = await request.body()
    sig = request.headers.get("stripe-signature")
    event = stripe.Webhook.construct_event(payload, sig, settings.STRIPE_WEBHOOK_SECRET)
    if event.type == "customer.subscription.deleted":
        customer_id = event.data.object.metadata["rampart_customer_id"]
        db.update_customer(UUID(customer_id), tier="suspended")
    return {"received": True}
```

#### Acceptance Tests

1. `ci` — Unit: `create_subscription` with a mock Stripe SDK creates a subscription with the correct `price_id` for `growth` tier.
2. `ci` — Unit: `stripe_webhook` with a `customer.subscription.deleted` event sets customer tier to `suspended`.
3. `ci` — Unit: Stripe webhook with an invalid signature raises a `SignatureVerificationError`; endpoint returns 400.
4. `ci` — Unit: Scheduler skips all campaigns for a `suspended` customer.
5. `ci` — `GET /api/billing/portal` returns a redirect URL to the Stripe Customer Portal.
6. `staging` — Create a test Stripe subscription for a staging customer; verify tier is set to `growth`; `GET /api/billing/usage` returns `runs_limit: 50`.
7. `staging` — Trigger a `customer.subscription.deleted` webhook from Stripe Dashboard; customer tier becomes `suspended`; subsequent `POST /api/runs` returns 403.
8. `staging` — AWS Marketplace registration callback: simulate a `POST /api/billing/marketplace/aws` with a mock entitlement token; customer is activated with `starter` tier.

---

### Sprint 35: Series A Readiness — Security Audit & Compliance

**Duration:** Weeks 69–70 | **Capacity:** 40 SP

#### Scope

In scope:

- SOC 2 Type I readiness: map Rampart’s controls to the Trust Services Criteria (Security, Availability, Confidentiality); produce a readiness assessment document; identify gaps
- ISO 27001 readiness: map to Annex A controls; identify gaps; produce a Statement of Applicability (SoA) draft
- Third-party penetration test: engage an external firm (CREST-accredited); scope includes control plane API, Portal, Executor pod network, Evidence Ledger; remediate all Critical and High findings
- Dependency audit: `pip-audit` and `npm audit` integrated into CI; build fails on Critical CVEs; a weekly scheduled job produces a dependency health report
- SBOM (Software Bill of Materials): `syft` generates a CycloneDX SBOM for each release; SBOM published to `s3://rampart-sbom/{version}/sbom.cyclonedx.json`
- Secret scanning: `trufflehog` added to pre-commit hooks and CI; scans all commits; build fails on detected secrets
- Architecture decision records (ADR) review: ADR-001 through ADR-016 reviewed and updated; any decisions that changed during implementation are updated with an `Amended` section
- Data retention policy: implemented in code — Evidence Ledger events older than 7 years are moved to Glacier-Instant; Evidence Packs older than 7 years are moved to Glacier-Deep-Archive; policy enforced via S3 Lifecycle rules

Out of scope: SOC 2 Type II audit (requires 6 months of operation); ISO 27001 certification.

#### Design Decisions

**7-year retention aligned to Indian regulatory requirements:** RBI MRM 2026 and SEBI CSCRF 2024 both require model validation and security testing records to be retained for a minimum of 5–7 years. 7 years covers the most stringent requirement. Glacier-Instant is used for 5–7 year data to keep it accessible for regulatory examination within hours.

#### Component Specifications

**CI dependency audit (GitHub Actions step):**

```yaml
- name: Python dependency audit
  run: pip-audit --requirement requirements.txt --fail-on CRITICAL

- name: Node dependency audit
  run: npm audit --audit-level critical
  working-directory: portal
```

**S3 lifecycle rule (Terraform):**

```hcl
resource "aws_s3_bucket_lifecycle_configuration" "evidence" {
  bucket = aws_s3_bucket.evidence.id
  rule {
    id     = "archive-old-evidence"
    status = "Enabled"
    transition {
      days          = 1825  # 5 years -> Glacier Instant
      storage_class = "GLACIER_IR"
    }
    transition {
      days          = 2555  # 7 years -> Glacier Deep Archive
      storage_class = "DEEP_ARCHIVE"
    }
  }
}
```

#### Acceptance Tests

1. `ci` — `pip-audit` with a requirements.txt containing a known Critical CVE fails the build.
2. `ci` — `npm audit` with a Critical vulnerability in `package.json` fails the portal build.
3. `ci` — `trufflehog` pre-commit hook detects a planted test secret and blocks the commit.
4. `ci` — `syft` generates a CycloneDX SBOM; SBOM contains all production Python dependencies.
5. `ci` — Terraform plan for S3 lifecycle rule: transitions at 1825 days (Glacier IR) and 2555 days (Deep Archive) are present.
6. `staging` — External pentest report received; zero open Critical or High findings at time of Sprint 35 sign-off.
7. `staging` — SOC 2 Type I readiness assessment document produced; all 33 Trust Services Criteria mapped to Rampart controls; gap list reviewed by CISO.
8. `staging` — ADR index: ADRs 001–016 all exist in `/docs/adr/`; each has a status field set to `Accepted` or `Amended`.

---

### Sprint 36: Series A Readiness — Metrics, Demo Environment & Investor Pack

**Duration:** Weeks 71–72 | **Capacity:** 40 SP

#### Scope

In scope:

- Product metrics dashboard (internal): a Grafana dashboard showing ARR by tier, monthly active customers, runs per month, Evidence Packs generated, mean time to Evidence Pack, p95 API latency, RoE violation rate, escalation approval rate
- Metrics data pipeline: `metrics_exporter` service runs every 5 minutes; reads from Postgres and pushes to Amazon Managed Prometheus; Grafana connected to AMP
- Demo environment: a stable, persistent `demo` namespace on the staging cluster; pre-loaded with 2 fictional customers (`Bharat National Bank` and `Pradhan Life Insurance`); pre-populated with 10 completed runs, 2 Evidence Packs, and 1 open escalation; resets to this state daily via a Lambda job
- Demo credentials: shared `demo@rampart.io` Cognito user with `ciso_viewer` role; password rotated weekly; distributed to sales team via 1Password
- Investor pack artifact: a 10-page technical investor pack (PDF) covering: product overview, CAV category definition, differentiation from DAST/BAS/traditional pentest, India regulatory moat, patent portfolio summary, go-to-market (EY partnership, AWS Marketplace), traction (PoC customers, ARR), roadmap (Phase 4 onwards), team
- Patent register update: `/docs/patent-register.md` updated with all 8 patentable innovations (Judge-Executor pattern, positive control canary, HMAC evidence chain, regulatory YAML taxonomy, two-loop architecture, credential proxy, blast radius gate, PII detection at ToolResult layer); filing status updated
- README.md: `/README.md` updated with architecture diagram, quick-start guide, and contribution guidelines; suitable for public GitHub release after IP review

Out of scope: live investor portal; automated ARR reporting to Stripe.

#### Design Decisions

**Demo environment resets daily to a known state:** A sales demo that shows a half-completed or errored run loses credibility. Daily reset to a known good state ensures every demo starts clean. The reset Lambda re-runs the demo data seeder script and verifies the state before completing.

**Investor pack is a PDF, not a Rampart-generated Evidence Pack:** The investor pack is a sales document, not a security evidence artefact. It is authored in Canva or a similar tool and exported as a PDF. It is not generated by Rampart’s PDF pipeline.

#### Component Specifications

**Demo reset Lambda (pseudocode):**

```python
def handler(event, context):
    # 1. Delete all demo data
    db.execute("DELETE FROM runs WHERE customer_id IN (SELECT id FROM customers WHERE env='demo')")
    db.execute("DELETE FROM leads WHERE customer_id IN (SELECT id FROM customers WHERE env='demo')")
    # 2. Re-seed demo data
    seed_demo_customers()       # 2 customers
    seed_demo_leads(50)         # 50 leads
    seed_demo_runs(10)          # 10 completed runs
    seed_demo_evidence_packs(2) # 2 evidence packs
    seed_demo_escalation(1)     # 1 open escalation
    # 3. Verify
    assert db.count("SELECT COUNT(*) FROM runs WHERE customer_id IN (SELECT id FROM customers WHERE env='demo')") == 10
    assert db.count("SELECT COUNT(*) FROM escalations WHERE status='pending' AND customer_id IN (...)") == 1
    logger.info("Demo reset complete")
```

**Patent register entry format (`/docs/patent-register.md` excerpt):**

```markdown
| ID | Innovation | Description | Filing Status | Priority Date |
|----|-----------|-------------|--------------|---------------|
| PAT-001 | Judge-Executor Pattern | Independent supervisory agent on a different FM prevents correlated alignment failure | Provisional filed (Indian Patent Office) | 2025-Q3 |
| PAT-002 | Positive Control Canary | Synthetic health_check PreActionEvent; absence of APPROVE = termination | Provisional filed | 2025-Q3 |
| PAT-003 | HMAC Evidence Chain | Append-only cryptographically chained ledger for admissible AI audit trails | Provisional filed | 2025-Q3 |
| PAT-004 | Regulatory YAML Taxonomy | Framework-agnostic schema mapping security events to multi-jurisdiction controls | Disclosure prepared | 2025-Q4 |
```

**Metrics exporter Prometheus push (excerpt):**

```python
from prometheus_client import CollectorRegistry, Gauge, push_to_gateway

registry = CollectorRegistry()
arr_gauge = Gauge("rampart_arr_inr", "ARR in INR by tier", ["tier"], registry=registry)
for tier, arr in db.get_arr_by_tier():
    arr_gauge.labels(tier=tier).set(arr)
push_to_gateway(settings.PROMETHEUS_GATEWAY_URL, job="rampart_metrics", registry=registry)
```

#### Acceptance Tests

1. `ci` — Metrics exporter unit test: mock DB returns known ARR values; Prometheus push sends the correct gauge values.
2. `ci` — Demo reset Lambda unit test: after `handler()`, DB contains exactly 10 runs and 1 open escalation.
3. `staging` — Demo environment: log in with `demo@rampart.io`; Portal shows 2 customers, 10 completed runs, 2 Evidence Pack download links, 1 open escalation requiring approval.
4. `staging` — Demo reset: trigger the Lambda; wait 2 minutes; re-verify the same state.
5. `staging` — Grafana dashboard: `rampart_arr_inr` gauge visible; value matches manual DB count.
6. `staging` — Patent register: `/docs/patent-register.md` lists all 8 innovations; each has a `Filing Status` and `Priority Date`.
7. `staging` — Investor pack PDF: 10 pages; all 8 sections present (product, category, differentiation, moat, patents, GTM, traction, roadmap); reviewed and approved by Shiv.
8. `staging` — README.md: architecture diagram renders correctly on GitHub; quick-start `helm install` command tested successfully on a clean cluster.
