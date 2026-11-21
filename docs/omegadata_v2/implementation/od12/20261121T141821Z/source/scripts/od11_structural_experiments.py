"""Bounded non-market release controls; never production publication."""

from __future__ import annotations

import json
import sys
import time
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any


def process(config: dict[str, Any]) -> int:
    import od05x_isolated_runner as boundary

    proof = boundary.assert_boundary()
    import importlib

    controls = importlib.import_module("test_od11_publication")
    setup_control, authorized, K = controls.setup_control, controls.authorized, controls.K

    from omegadata.canonical_storage.store import CanonicalStore
    from omegadata.publication import contracts as c
    from omegadata.publication.repository import PublicationRepository

    root = Path("/work/shared")
    role = config["od11_role"]
    mode = role["mode"]
    out = Path("/work/job")
    out.mkdir()

    def save(path: Path, value: Any) -> None:
        path.write_text(json.dumps(value))

    def wait(path: Path) -> None:
        end = time.monotonic() + 35
        while not path.exists():
            if time.monotonic() > end:
                raise TimeoutError("CONTROL_BARRIER")
            time.sleep(0.01)

    if mode == "initial":
        repo, store, p, candidate, evidence = setup_control(root)
        ev, m, g = authorized(repo, candidate, p)
        old = repo.promote_release(
            candidate.candidate_id,
            candidate.digest,
            ev.digest,
            g.approval_id,
            p.profile_version,
            None,
            "initial",
            K,
        )
        newer = replace(candidate, created_at=K + timedelta(seconds=1), parent_release_id=old)
        repo.create_candidate(newer)
        repo.add_evidence(c.control_evidence(newer, p, K + timedelta(seconds=1)))
        nev, nm, ng = authorized(repo, newer, p, K + timedelta(seconds=1))
        state = {
            "candidate": newer.candidate_id,
            "digest": newer.digest,
            "evaluation": nev.digest,
            "approval": ng.approval_id,
            "profile": p.profile_version,
            "old": old,
            "new": nm.release_id,
            "old_digest": repo.read_manifest(old).digest,
            "original_old": old,
        }
        # Two independently pinned successors, plus exact action authorities.
        alternative = replace(newer, created_at=K + timedelta(seconds=2))
        repo.create_candidate(alternative)
        repo.add_evidence(c.control_evidence(alternative, p, K + timedelta(seconds=2)))
        aev, am, ag = authorized(repo, alternative, p, K + timedelta(seconds=2))
        state["alternative"] = {
            "candidate": alternative.candidate_id,
            "digest": alternative.digest,
            "evaluation": aev.digest,
            "approval": ag.approval_id,
            "new": am.release_id,
        }
        if role.get("scenario") in {"revocation", "rollback"}:
            repo.promote_release(
                newer.candidate_id,
                newer.digest,
                nev.digest,
                ng.approval_id,
                p.profile_version,
                old,
                "successor",
                K + timedelta(seconds=1),
            )
            state["old"] = nm.release_id
            state["revoke"] = repo.control_action_authority(
                nm.release_id, "REVOKE", K + timedelta(seconds=2)
            ).approval_id
            state["rollback"] = repo.control_action_authority(
                old, "ROLLBACK", K + timedelta(seconds=2)
            ).approval_id
            state["rollback_target"] = old
        save(root / "state.json", state)
        result = {"outcome": "INITIALIZED"}
    else:
        state = json.loads((root / "state.json").read_text())
        store = CanonicalStore(root / "store", disposable_root=root)
        repo = PublicationRepository(
            root / "publication", storage=store, disposable_root=root, read_only=mode == "reader"
        )

        def promote(hook: Any = None) -> str:
            chosen = state["alternative"] if role.get("alternate") else state
            return repo.promote_release(
                chosen["candidate"],
                chosen["digest"],
                chosen["evaluation"],
                chosen["approval"],
                state["profile"],
                state["old"],
                role.get("operation", "successor"),
                K + timedelta(seconds=2 if role.get("alternate") or role.get("action") else 1),
                hook=hook,
            )

        def checkpoint(phase: str) -> None:
            if phase == role.get("phase"):
                save(root / "reached.json", {"phase": phase})
                wait(root / "never.json")

        if mode == "reader":
            resolved = repo.resolve(
                "non-market-control", "NON_MARKET_TEST", K + timedelta(seconds=1), purpose="CONTROL"
            )
            result = {
                "selected": resolved.release_id,
                "new_visible": resolved.release_id == state["new"],
            }
        elif mode == "attempt":
            promote(checkpoint)
            result = {"outcome": "UNEXPECTED_ACK"}
        elif mode == "recover":
            release = promote()
            assert release == state["new"]
            result = {
                "outcome": "RECOVERED",
                "old_preserved": repo.read_manifest(state["original_old"]).digest
                == state["old_digest"],
            }
        elif mode == "race":
            save(root / ("ready-" + role["name"] + ".json"), {})
            wait(root / "go.json")
            try:
                if role.get("action") == "revoke":
                    release = repo.revoke(
                        state["old"],
                        "CONTROL_REVOKED",
                        "control-evidence",
                        state["revoke"],
                        K + timedelta(seconds=2),
                    )
                    outcome = "REVOKED"
                elif role.get("action") == "rollback":
                    release = repo.rollback(
                        state["rollback_target"],
                        state["old"],
                        state["rollback"],
                        "rollback-race",
                        K + timedelta(seconds=2),
                    )
                    outcome = "ROLLED_BACK"
                else:
                    release = promote()
                    outcome = "PROMOTED"
                result = {"outcome": outcome, "release": release}
            except c.PublicationError as error:
                result = {"outcome": "REFUSED", "reason": error.reason_code}
        else:
            raise ValueError("ROLE")
        assert repo.read_manifest(state["original_old"]).digest == state["old_digest"]
    repo.close()
    store.close()
    save(
        out / "result.json",
        {
            "job": "od11proc",
            "exit_code": 0,
            "counts": {},
            "boundary": proof,
            "python": sys.version,
            "financial_rows": 0,
            **result,
        },
    )
    return 0


def performance(config: dict[str, Any]) -> int:
    import od05x_isolated_runner as boundary

    from omegadata.publication import contracts as c

    proof = boundary.assert_boundary()
    import importlib

    controls = importlib.import_module("test_od11_publication")
    setup_control, authorized, K = controls.setup_control, controls.authorized, controls.K

    out = Path("/work/job")
    out.mkdir()
    rows = []
    for size in (1, 4, 8):
        root = Path("/work/performance-" + str(size))
        root.mkdir()
        tick = time.perf_counter()
        repo, store, p, candidate, evidence = setup_control(root)
        created = time.perf_counter() - tick
        from omegadata.identity import Issuer

        if size > 1:
            payload = Issuer("anonymous-performance-issuer")
            reference = store.pin_domain(
                "instrument_identity_revisions", "anonymous-performance-issuer", payload, K
            )
            pin = repo.metadata_pin(reference, "performance-metadata", K)
            rule = c.DomainRule(
                "instrument_identity_revisions",
                ("logical:Issuer/v1",),
                price_basis="NOT_APPLICABLE",
            )
            p = replace(
                p,
                profile_version="control-performance-" + str(size),
                required_datasets=p.required_datasets + (rule,),
                required_evidence_types=tuple("quality-" + str(i) for i in range(size)),
            )
            repo.register_profile(p)
            candidate = replace(
                candidate,
                profile_version=p.profile_version,
                profile_digest=p.digest,
                datasets=candidate.datasets + (pin,),
            )
            repo.create_candidate(candidate)
            for i in range(size):
                item = c.control_evidence(
                    candidate, p, K, suffix=str(i), omit=c.CHECKS if i else ()
                )
                repo.add_evidence(replace(item, evidence_type="quality-" + str(i)))
        tick = time.perf_counter()
        for _ in range(size):
            ev = repo.evaluate(candidate.candidate_id, K)
        elapsed = time.perf_counter() - tick
        ev, m, g = authorized(repo, candidate, p)
        tick = time.perf_counter()
        release = repo.promote_release(
            candidate.candidate_id,
            candidate.digest,
            ev.digest,
            g.approval_id,
            p.profile_version,
            None,
            "performance",
            K,
        )
        promotion = time.perf_counter() - tick
        tick = time.perf_counter()
        resolved = repo.resolve(p.profile_id, p.namespace, K, purpose="CONTROL")
        resolution = time.perf_counter() - tick
        assert resolved.release_id == release and not resolved.financial_eligible
        with repo.engine.connect() as con:
            plan = [
                tuple(r)
                for r in con.exec_driver_sql(
                    'EXPLAIN QUERY PLAN SELECT id FROM release_evidence WHERE candidate="none" ORDER BY id'
                )
            ]
        rows.append(
            {
                "evaluations": size,
                "datasets": len(candidate.datasets),
                "required_evidence_records": len(p.required_evidence_types),
                "files": 1,
                "creation_seconds": created,
                "evaluation_seconds": elapsed,
                "promotion_seconds": promotion,
                "resolution_seconds": resolution,
                "query_plan": plan,
                "manifest_bytes": len(m.canonical_bytes),
                "catalog_bytes": (repo.root / "catalog.sqlite").stat().st_size,
            }
        )
        repo.close()
        store.close()
    (out / "result.json").write_text(
        json.dumps(
            {
                "job": "od11perf",
                "exit_code": 0,
                "counts": {},
                "boundary": proof,
                "python": sys.version,
                "rows": rows,
                "financial_rows": 0,
                "limitations": "One/two required datasets, one/four/eight evidence records, repeated evaluations 1/4/8; one Parquet file per candidate; no exchange-scale claim",
            }
        )
    )
    return 0
