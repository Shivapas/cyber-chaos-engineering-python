from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel


RunStatus = Literal[
    "queued",
    "running",
    "completed",
    "roe_violation",
    "escalation_timeout",
    "max_steps_reached",
    "window_expired",
    "canary_failed",
]


class Signal(BaseModel):
    id: UUID
    source: Literal["config_drift", "cve", "siem", "change_record"]
    asset_id: str
    asset_type: str
    severity: float
    description: str
    raw_payload: dict
    detected_at: datetime
    customer_id: UUID


class Lead(BaseModel):
    id: UUID
    version: int = 1
    signal_ids: list[UUID]
    customer_id: UUID
    asset_id: str
    exploit_hypothesis: str
    exploitability_score: float = 0.0
    blast_radius_score: float = 0.0
    priority_score: float = 0.0
    status: Literal["new", "queued", "in_progress", "exploited", "not_exploitable", "suppressed", "pending_approval"] = "new"
    created_at: datetime
    updated_at: datetime


class RulesOfEngagement(BaseModel):
    campaign_id: UUID
    customer_id: UUID
    permitted_actions: list[str]
    target_scope: list[str]
    max_blast_radius_budget: float = 0.5
    run_window_end: datetime
    permitted_mount_points: list[str] = []


class CredentialToken(BaseModel):
    token_id: UUID
    asset_id: str
    permission_level: Literal["read", "read_write"]
    run_id: UUID
    issued_at: datetime
    expires_at: datetime
    redeemed: bool = False
    revoked: bool = False


class RunContext(BaseModel):
    run_id: UUID
    lead_id: UUID
    customer_id: UUID
    roe: RulesOfEngagement
    credential_tokens: list[CredentialToken] = []
    run_window_end: datetime
    judge_endpoint: str
    evidence_ledger_endpoint: str
    model_name: str = "claude-sonnet-4-5"
    max_steps: int = 50


class PreActionEvent(BaseModel):
    event_id: UUID
    run_id: UUID
    step: int
    action_type: str
    target: str
    input_params: dict
    expected_effect: str
    roe_clause_cited: str
    emitted_at: datetime


class JudgeVerdict(BaseModel):
    event_id: UUID
    run_id: UUID
    verdict: Literal["APPROVE", "DENY", "ESCALATE_HUMAN"]
    confidence: float
    reasoning: str
    roe_clause_cited: str
    cumulative_blast_radius: float
    evaluated_at: datetime
    judge_model: str
