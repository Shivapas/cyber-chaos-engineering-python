"""Stack configuration - Python port of the root ``variables.tf``."""

from __future__ import annotations

from dataclasses import dataclass

import pulumi

# Same list the ECR module defaulted to and the IAM module held in `locals`.
DEFAULT_SERVICES: tuple[str, ...] = (
    "executor",
    "judge",
    "control-plane",
    "discovery",
    "credential-proxy",
    "evidence-ledger",
)

# Value of the `ManagedBy` tag. The Terraform code tagged resources
# "terraform"; change this back if tag parity with existing resources matters.
MANAGED_BY = "pulumi"


@dataclass(frozen=True)
class StackConfig:
    """Root input variables."""

    aws_account_id: str
    """AWS account ID (required)."""

    vault_addr: str
    """HashiCorp Vault server address (required)."""

    environment: str = "staging"
    """Deployment environment (staging, prod-poc)."""

    aws_region: str = "ap-south-1"
    """AWS region (ap-south-1 for data residency)."""

    evidence_db_endpoint: str = ""
    """Postgres endpoint for the Evidence Ledger."""

    @classmethod
    def from_pulumi(cls) -> StackConfig:
        """Read values from ``pulumi config`` (see ``Pulumi.<stack>.yaml``)."""
        cfg = pulumi.Config()
        return cls(
            aws_account_id=cfg.require("aws_account_id"),
            vault_addr=cfg.require("vault_addr"),
            environment=cfg.get("environment") or "staging",
            aws_region=cfg.get("aws_region") or "ap-south-1",
            evidence_db_endpoint=cfg.get("evidence_db_endpoint") or "",
        )
