"""Pure OD06 calendar plans and current OD01 source-operation checks."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from zoneinfo import ZoneInfo

from omegadata.orchestration.contracts import JobDefinition, canonical, digest
from omegadata.session_calendar import VerifiedCalendar
from omegadata.track_a.source_rights import (
    PolicyRequest,
    SourceOperation,
    SourcePolicyRegister,
    SourceTransport,
)


@dataclass(frozen=True)
class Plan:
    state: str
    calendar_status: str
    technically_scheduleable: bool
    source_authorized: bool
    execution_allowed: bool
    exchange_local_open: datetime | None = None
    utc_open: datetime | None = None


class Planner:
    def __init__(
        self,
        calendar: VerifiedCalendar,
        policies: SourcePolicyRegister,
        *,
        control_calendar: bool = False,
    ):
        self.calendar, self.policies = calendar, policies
        self.control_calendar = control_calendar

    def source_allowed(self, job: JobDefinition, at: datetime) -> bool:
        if job.source_operation == "NON_MARKET_CONTROL":
            return (
                job.source_id == "ANONYMOUS_CONTROL"
                and job.execution_namespace == "OD13_NON_MARKET"
            )
        try:
            result = self.policies.evaluate(
                PolicyRequest(
                    source_key=job.source_id,
                    operation=SourceOperation(job.source_operation),
                    decision_at=at,
                    requested_transport=SourceTransport.CACHE,
                )
            )
            return result.allowed and result.revision_hash == job.source_policy_revision
        except ValueError:
            return False

    def plan(self, job: JobDefinition, at: datetime) -> Plan:
        if job.knowledge_cutoff > at:
            return Plan("BLOCKED_DEPENDENCY", "UNKNOWN_CALENDAR_COVERAGE", False, False, False)
        control = job.source_operation == "NON_MARKET_CONTROL" and self.control_calendar
        policy: Literal["CANARY_ONLY", "STRICT"] = "CANARY_ONLY" if control else "STRICT"
        resolved = self.calendar.query(
            job.exchange,
            job.session_date_or_window[0],
            job.knowledge_cutoff,
            policy,
            calendar_version=job.calendar_version,
        )
        statuses = {
            "AUTHORITATIVE_SESSION": "VERIFIED_SESSION",
            "VERIFIED_SPECIAL_SESSION": "VERIFIED_SPECIAL_SESSION",
            "KNOWN_CLOSURE": "VERIFIED_CLOSED_SESSION",
        }
        status = statuses.get(resolved.status, "UNKNOWN_CALENDAR_COVERAGE")
        snapshot = digest(resolved.claims)
        if not self.source_allowed(job, at):
            return Plan(
                "BLOCKED_SOURCE_RIGHTS",
                status,
                status != "UNKNOWN_CALENDAR_COVERAGE" and snapshot == job.calendar_snapshot_digest,
                False,
                False,
            )
        if status == "UNKNOWN_CALENDAR_COVERAGE" or snapshot != job.calendar_snapshot_digest:
            return Plan("BLOCKED_CALENDAR", "UNKNOWN_CALENDAR_COVERAGE", False, False, False)
        if (job.session_date_or_window[1] - job.session_date_or_window[0]).days != 1:
            return Plan("BLOCKED_CALENDAR", "UNKNOWN_CALENDAR_COVERAGE", False, True, False)
        # Source permission does not authorize an authentic executor in this phase.
        if job.source_operation != "NON_MARKET_CONTROL":
            return Plan("WAITING_FOR_REVIEW", status, True, True, False)
        if status == "VERIFIED_CLOSED_SESSION":
            return Plan("WAITING_FOR_REVIEW", status, False, True, False)
        claim = resolved.claims[0]
        from datetime import UTC

        local = claim.opens_at.astimezone(ZoneInfo(claim.timezone)) if claim.opens_at else None
        return Plan(
            "ELIGIBLE", status, True, True, True, local, local.astimezone(UTC) if local else None
        )

    @staticmethod
    def snapshot_json(plan: Plan) -> str:
        return canonical(plan)
