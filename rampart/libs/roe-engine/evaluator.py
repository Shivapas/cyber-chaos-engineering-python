from __future__ import annotations

from datetime import datetime, timezone


class RoEViolationError(Exception):
    """Raised when an action violates the Rules of Engagement."""

    def __init__(self, message: str, clause: str) -> None:
        super().__init__(message)
        self.clause = clause


class RoEEvaluator:
    """Stub RoE evaluator — full implementation in Sprint 5."""

    def is_action_permitted(self, action_type: str, permitted_actions: list[str]) -> bool:
        return action_type in permitted_actions

    def is_target_in_scope(self, target: str, target_scope: list[str]) -> bool:
        return any(target == s or target.endswith(f".{s}") for s in target_scope)

    def is_window_open(self, run_window_end: datetime) -> bool:
        now = datetime.now(tz=timezone.utc)
        if run_window_end.tzinfo is None:
            run_window_end = run_window_end.replace(tzinfo=timezone.utc)
        return now < run_window_end
