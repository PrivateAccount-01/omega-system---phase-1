"""Legacy compatibility is opt-in metadata translation, never release execution."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from omegadata.domain import ReleaseProfile
from omegadata.publication import contracts as c


def legacy_profile(profile: ReleaseProfile, known_from: datetime) -> c.ReleaseProfilePolicy:
    # Load only receipt-pinned static policy, without constructing ReleaseManager,
    # source readers, key providers, warehouse clients or latest-pointer writers.
    path = Path(__file__).resolve().parents[3] / "config/release_readiness_policy.json"
    raw = json.loads(path.read_bytes())
    rule = raw.get("profiles", {}).get(profile.value)
    if not isinstance(rule, dict) or not rule.get("required_datasets"):
        raise c.PublicationError("LEGACY_PROFILE_REQUIREMENTS_UNKNOWN")
    required = tuple(
        c.DomainRule(str(n), ("LEGACY_SCHEMA_UNVERIFIED",), consumer_profile="RESEARCH")
        for n in rule["required_datasets"]
    )
    return c.ReleaseProfilePolicy(
        profile.value,
        "legacy-proposal-v1",
        ("RESEARCH",),
        required,
        (),
        known_from,
        warehouse_policy="REQUIRED" if rule.get("require_warehouse_sync") else "OPTIONAL",
    )


def strict_profile_names() -> tuple[str, ...]:
    return tuple(p.value for p in ReleaseProfile)
