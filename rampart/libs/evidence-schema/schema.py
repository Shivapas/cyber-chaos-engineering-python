from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel


class EvidenceEvent(BaseModel):
    id: UUID
    run_id: UUID
    customer_id: UUID
    sequence: int
    event_type: str
    payload: dict[str, Any]
    hmac_hash: str
    created_at: datetime


class EvidencePack(BaseModel):
    run_id: UUID
    customer_id: UUID
    chain_valid: bool
    events: list[EvidenceEvent]
