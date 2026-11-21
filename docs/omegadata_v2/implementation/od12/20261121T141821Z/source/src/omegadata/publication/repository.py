"""Append-only release metadata and transactional, test-only selectors.

Reuse SQLAlchemy/SQLite and OD10 verified-file operations. No financial payload
store, signing subprocess, network client, source-policy mutation or production
promotion capability exists here. Same-process hostile code is outside scope.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import is_dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, cast

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Connection

from omegadata.canonical_storage import schema
from omegadata.canonical_storage.contracts import token
from omegadata.canonical_storage.store import CanonicalStore, safe_ancestors
from omegadata.publication import contracts as c
from omegadata.publication.authority import approval_allowed
from omegadata.publication.gates import (
    evidence_claims,
    freshness,
    verify_signature,
    verify_warehouse,
)
from omegadata.universe.repository import TYPES, pack, unpack

for _value in vars(c).values():
    if isinstance(_value, type) and is_dataclass(_value):
        TYPES[_value.__name__] = _value
DDL = (
    "CREATE TABLE IF NOT EXISTS selector_history(sequence INTEGER PRIMARY KEY AUTOINCREMENT,namespace TEXT NOT NULL,profile TEXT NOT NULL,release TEXT NOT NULL REFERENCES release_manifest(id),at TEXT NOT NULL,operation TEXT NOT NULL REFERENCES promotion_operation(id))",
    "CREATE INDEX IF NOT EXISTS selector_asof ON selector_history(namespace,profile,at,sequence)",
    "CREATE TABLE IF NOT EXISTS publication_schema(version TEXT PRIMARY KEY)",
    "CREATE TABLE IF NOT EXISTS release_profile_version(id TEXT PRIMARY KEY,payload TEXT NOT NULL,digest TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS observation_scope(id TEXT PRIMARY KEY,payload TEXT NOT NULL,digest TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS release_candidate(id TEXT PRIMARY KEY,profile TEXT NOT NULL REFERENCES release_profile_version(id),payload TEXT NOT NULL,digest TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS release_evidence(id TEXT PRIMARY KEY,candidate TEXT NOT NULL REFERENCES release_candidate(id),payload TEXT NOT NULL,digest TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS readiness_evaluation(id TEXT PRIMARY KEY,candidate TEXT NOT NULL REFERENCES release_candidate(id),payload TEXT NOT NULL,digest TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS readiness_check(id TEXT PRIMARY KEY,evaluation TEXT NOT NULL REFERENCES readiness_evaluation(id),payload TEXT NOT NULL,digest TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS release_manifest(id TEXT PRIMARY KEY,candidate TEXT NOT NULL REFERENCES release_candidate(id),evaluation TEXT NOT NULL REFERENCES readiness_evaluation(id),path TEXT NOT NULL,payload TEXT NOT NULL,digest TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS approval_reference(id TEXT PRIMARY KEY,candidate TEXT NOT NULL REFERENCES release_candidate(id),evaluation TEXT NOT NULL REFERENCES readiness_evaluation(id),manifest TEXT NOT NULL REFERENCES release_manifest(id),payload TEXT NOT NULL,digest TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS release_event(id INTEGER PRIMARY KEY AUTOINCREMENT,candidate TEXT NOT NULL REFERENCES release_candidate(id),release TEXT REFERENCES release_manifest(id),state TEXT NOT NULL,payload TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS publication_selector(namespace TEXT NOT NULL,profile TEXT NOT NULL,release TEXT NOT NULL REFERENCES release_manifest(id),PRIMARY KEY(namespace,profile))",
    "CREATE TABLE IF NOT EXISTS promotion_operation(id TEXT PRIMARY KEY,input_digest TEXT NOT NULL,release TEXT NOT NULL REFERENCES release_manifest(id))",
    "CREATE TABLE IF NOT EXISTS revocation_record(id TEXT PRIMARY KEY,release TEXT NOT NULL REFERENCES release_manifest(id),approval TEXT NOT NULL REFERENCES approval_reference(id),at TEXT NOT NULL,payload TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS rollback_record(id TEXT PRIMARY KEY,operation TEXT NOT NULL REFERENCES promotion_operation(id),release TEXT NOT NULL REFERENCES release_manifest(id),payload TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS publication_block(id TEXT PRIMARY KEY,candidate TEXT NOT NULL REFERENCES release_candidate(id),at TEXT NOT NULL,payload TEXT NOT NULL)",
    "CREATE INDEX IF NOT EXISTS candidate_evidence ON release_evidence(candidate,id)",
    "CREATE INDEX IF NOT EXISTS release_revocations ON revocation_record(release,at)",
)
FACTS = (
    "selector_history",
    "release_profile_version",
    "observation_scope",
    "release_candidate",
    "release_evidence",
    "readiness_evaluation",
    "readiness_check",
    "release_manifest",
    "approval_reference",
    "release_event",
    "promotion_operation",
    "revocation_record",
    "rollback_record",
    "publication_block",
    "publication_schema",
)


class PublicationRepository:
    def __init__(
        self, root: Path, *, storage: CanonicalStore, disposable_root: Path, read_only: bool = False
    ) -> None:
        safe_ancestors(root)
        safe_ancestors(disposable_root)
        if (
            not root.is_absolute()
            or not root.is_relative_to(disposable_root)
            or not disposable_root.is_relative_to(Path("/work"))
        ):
            raise c.PublicationError("OWNED_DISPOSABLE_STORAGE_REQUIRED")
        self.root = root
        self.storage = storage
        self.read_only = read_only
        if not read_only:
            root.mkdir(parents=True, exist_ok=True, mode=0o700)
        owner = root / "owner.json"
        marker = '{"schema":"od11.disposable/v1"}'
        if not owner.exists():
            if read_only or any(root.iterdir()):
                raise c.PublicationError("PUBLICATION_OWNERSHIP_UNKNOWN")
            with owner.open("x") as f:
                f.write(marker)
        if owner.is_symlink() or owner.read_text() != marker:
            raise c.PublicationError("PUBLICATION_OWNERSHIP_MISMATCH")
        for n in ("objects", "manifests"):
            safe_ancestors(root / n)
            if not read_only:
                (root / n).mkdir(exist_ok=True, mode=0o700)
        safe_ancestors(root / "catalog.sqlite")
        self.engine = create_engine(
            "sqlite:///" + str(root / "catalog.sqlite"),
            connect_args={"check_same_thread": False, "timeout": 15},
        )

        @event.listens_for(self.engine, "connect")
        def setup(con: Any, record: Any) -> None:
            con.execute("PRAGMA foreign_keys=ON")
            con.execute("PRAGMA busy_timeout=15000")
            con.execute("PRAGMA synchronous=FULL")
            if read_only:
                con.execute("PRAGMA query_only=ON")

        if read_only:
            with self.engine.connect() as con:
                self._schema_check(con)
            return
        with self.transaction() as con:
            for ddl in DDL:
                con.exec_driver_sql(ddl)
            con.exec_driver_sql(
                "INSERT OR IGNORE INTO publication_schema VALUES ('od11.catalog/v1')"
            )
            self._schema_check(con)
            for table in FACTS:
                for op in ("UPDATE", "DELETE"):
                    con.exec_driver_sql(
                        f"CREATE TRIGGER IF NOT EXISTS immutable_{table}_{op} BEFORE {op} ON {table} BEGIN SELECT RAISE(ABORT,'IMMUTABLE_PUBLICATION_HISTORY'); END"
                    )

    def _schema_check(self, con: Connection) -> None:
        if list(con.exec_driver_sql("SELECT version FROM publication_schema").scalars()) != [
            "od11.catalog/v1"
        ]:
            raise c.PublicationError("PUBLICATION_SCHEMA_UNSUPPORTED")

    @contextmanager
    def transaction(self) -> Iterator[Connection]:
        if self.read_only:
            raise c.PublicationError("READ_ONLY_PUBLICATION")
        with self.engine.connect() as con:
            con.exec_driver_sql("BEGIN IMMEDIATE")
            try:
                yield con
                con.commit()
            except BaseException:
                con.rollback()
                raise

    def close(self) -> None:
        self.engine.dispose()

    def _put(self, con: Connection, table: str, identity: str, value: Any, **foreign: Any) -> None:
        if table not in FACTS:
            raise c.PublicationError("TABLE_NOT_ALLOWED")
        body = pack(value)
        h = c.digest(value)
        if len(body.encode()) > 32000000:
            raise c.PublicationError("PUBLICATION_RESOURCE_LIMIT")
        old = con.execute(
            text(f"SELECT payload,digest FROM {table} WHERE id=:id"), {"id": identity}
        ).first()
        if old:
            if old[0] != body or old[1] != h:
                raise c.PublicationError("IMMUTABLE_PUBLICATION_ID_REUSED")
            return
        names = ["id", "payload", "digest", *foreign]
        params = {"id": identity, "payload": body, "digest": h, **foreign}
        con.execute(
            text(
                f"INSERT INTO {table} ({','.join(names)}) VALUES ({','.join(':' + n for n in names)})"
            ),
            params,
        )

    def _get(self, table: str, identity: str, con: Connection | None = None) -> Any:
        if con is None:
            with self.engine.connect() as owned:
                return self._get(table, identity, owned)
        if table not in FACTS:
            raise c.PublicationError("TABLE_NOT_ALLOWED")
        row = con.execute(
            text(f"SELECT payload,digest FROM {table} WHERE id=:id"), {"id": identity}
        ).first()
        if row is None:
            raise c.PublicationError("PUBLICATION_REFERENCE_MISSING")
        value = unpack(row[0])
        if c.digest(value) != row[1]:
            raise c.PublicationError("PUBLICATION_METADATA_INTEGRITY_FAILURE")
        return value

    def _event(
        self, con: Connection, candidate: str, state: str, body: Any, release: str | None = None
    ) -> None:
        if state not in {
            "CANDIDATE_CREATED",
            "EVALUATION_PENDING",
            "EVALUATED_BLOCKED",
            "EVALUATED_FAILED",
            "TECHNICALLY_ELIGIBLE",
            "AWAITING_AUTHORIZATION",
            "AUTHORIZED",
            "PROMOTION_PENDING",
            "PUBLISHED",
            "PROMOTION_FAILED",
            "SUPERSEDED",
            "REVOKED",
            "ROLLED_BACK",
            "CANCELLED",
        }:
            raise c.PublicationError("INVALID_RELEASE_TRANSITION")
        con.execute(
            text("INSERT INTO release_event(candidate,release,state,payload) VALUES (:c,:r,:s,:p)"),
            {"c": candidate, "r": release, "s": state, "p": pack(body)},
        )

    def register_profile(self, policy: c.ReleaseProfilePolicy) -> None:
        if type(policy) is not c.ReleaseProfilePolicy:
            raise c.PublicationError("PROFILE_CONTRACT")
        with self.transaction() as con:
            for old in con.execute(text("SELECT payload FROM release_profile_version")).scalars():
                pinned = unpack(old)
                if (pinned.profile_id, pinned.profile_version) == (
                    policy.profile_id,
                    policy.profile_version,
                ) and pinned.digest != policy.digest:
                    raise c.PublicationError("IMMUTABLE_PROFILE_VERSION_CHANGED")
            self._put(con, "release_profile_version", policy.digest, policy)

    def capture_scope(
        self, identity: str, version: str, start: date, end: date, known_at: datetime
    ) -> c.ObservationScope:
        c.at(known_at)
        m, rows = self._capture_dataset(version)
        selected = tuple(
            sorted(
                (r.observation_revision_id, c.digest(r))
                for r in rows
                if start <= r.trade_date < end
                and r.known_from is not None
                and r.known_from <= known_at
                and (r.known_to is None or known_at < r.known_to)
            )
        )
        scope = c.ObservationScope(identity, version, m["domain"], start, end, known_at, selected)
        with self.transaction() as con:
            self._put(con, "observation_scope", identity, scope)
        return scope

    def _capture_dataset(self, version: str) -> tuple[dict[str, Any], tuple[Any, ...]]:
        captured: dict[str, bytes] = {}
        self.storage.verify(version, _captured=captured)
        m = self.storage.manifest(version)
        import importlib

        pa = importlib.import_module("pyarrow")
        pq = importlib.import_module("pyarrow.parquet")

        rows = tuple(
            r
            for e in m["file_entries"]
            for r in schema.from_table(pq.read_table(pa.BufferReader(captured[e["relative_path"]])))
        )
        return m, rows

    def dataset_pin(self, version: str, scope_id: str) -> c.DatasetPin:
        m = self.storage.manifest(version)
        scope = self._get("observation_scope", scope_id)
        if scope.dataset_version != version:
            raise c.PublicationError("OBSERVATION_SCOPE_VERSION_MISMATCH")
        return c.DatasetPin(m["domain"], version, c.digest(m), m["schema_fingerprint"], scope_id)

    def create_candidate(self, value: c.ReleaseCandidate) -> None:
        p = self._get("release_profile_version", value.profile_digest)
        if (p.profile_id, p.profile_version, p.namespace) != (
            value.profile_id,
            value.profile_version,
            value.namespace,
        ):
            raise c.PublicationError("CANDIDATE_PROFILE_MISMATCH")
        if len(value.exclusions) > p.maximum_permitted_exclusions or any(
            e.scope not in p.quarantine_policy for e in value.exclusions
        ):
            raise c.PublicationError("UNAUTHORIZED_PARTIAL_PROFILE")
        if value.exclusions:
            raise c.PublicationError("REDUCED_SCOPE_INDEPENDENT_COVERAGE_REQUIRED")
        with self.transaction() as con:
            exists = con.execute(
                text("SELECT id FROM release_candidate WHERE id=:id"), {"id": value.candidate_id}
            ).scalar()
            self._put(con, "release_candidate", value.candidate_id, value, profile=p.digest)
            if not exists:
                self._event(con, value.candidate_id, "CANDIDATE_CREATED", value.digest)

    def add_evidence(self, e: c.ReleaseEvidence) -> None:
        candidate = self._get("release_candidate", e.candidate_id)
        p = self._get("release_profile_version", candidate.profile_digest)
        evidence_claims(e, candidate, p)
        with self.transaction() as con:
            self._put(con, "release_evidence", e.evidence_id, e, candidate=candidate.candidate_id)

    def _dataset_checks(
        self, pin: c.DatasetPin, rule: c.DomainRule, value: c.ReleaseCandidate
    ) -> tuple[list[c.ReadinessCheck], str]:
        if pin.storage_kind == "TRANSACTIONAL_METADATA":
            try:
                scope = self._get("observation_scope", pin.scope_id)
                if (
                    type(scope) is not c.MetadataScope
                    or scope.known_at != value.knowledge_cutoff
                    or scope.domain != pin.domain
                ):
                    raise c.PublicationError("METADATA_SCOPE_MISMATCH")
                payload = self.storage.read_domain(scope.reference, value.knowledge_cutoff)
                if (
                    (scope.reference[1], scope.reference[2], scope.schema_fingerprint)
                    != (pin.dataset_version, pin.manifest_digest, pin.schema_fingerprint)
                    or c.digest(payload) != scope.payload_digest
                    or scope.schema_version not in rule.schema_versions
                    or rule.price_basis != "NOT_APPLICABLE"
                ):
                    raise c.PublicationError("METADATA_BINDING_MISMATCH")
                return [
                    c.ReadinessCheck("dataset:" + pin.domain, "EXACT_TYPED_METADATA_PIN", "PASS")
                ], c.digest((scope, payload))
            except ValueError as error:
                return [
                    c.ReadinessCheck(
                        "dataset:" + pin.domain,
                        getattr(error, "reason_code", "METADATA_INTEGRITY_FAILURE"),
                        "BLOCKED",
                    )
                ], ""
        if pin.storage_kind != "PARQUET":
            raise c.PublicationError("DATASET_STORAGE_KIND")

        def fail(reason: str) -> c.ReadinessCheck:
            return c.ReadinessCheck("dataset:" + pin.domain, reason, "FAIL", reason_codes=(reason,))

        try:
            m, rows = self._capture_dataset(pin.dataset_version)
            scope = self._get("observation_scope", pin.scope_id)
            if (c.digest(m), m["domain"], m["schema_fingerprint"]) != (
                pin.manifest_digest,
                pin.domain,
                pin.schema_fingerprint,
            ):
                return [fail("MANIFEST_BINDING_MISMATCH")], ""
            if m["schema_version"] not in rule.schema_versions or (
                m["price_basis"],
                m["volume_basis"],
                m["consumer_profile"],
            ) != (rule.price_basis, rule.volume_basis, rule.consumer_profile):
                return [fail("INCOMPATIBLE_SCHEMA_OR_BASIS")], ""
            if (
                scope.dataset_version != pin.dataset_version
                or scope.domain != pin.domain
                or scope.known_at != value.knowledge_cutoff
                or not scope.valid_from <= value.financial_as_of < scope.valid_to
            ):
                return [fail("REQUIRED_SCOPE_MISMATCH")], ""
            if not rows or any(
                r.trade_date < scope.valid_from or r.trade_date >= scope.valid_to for r in rows
            ):
                return [fail("DATE_SCOPE_OR_EMPTY_DATASET")], ""
            if any(r.known_from is None for r in rows):
                return [fail("UNKNOWN_AVAILABILITY")], ""
            selected = tuple(
                r
                for r in rows
                if r.known_from <= value.knowledge_cutoff
                and (r.known_to is None or value.knowledge_cutoff < r.known_to)
            )
            required = tuple(sorted((r.observation_revision_id, c.digest(r)) for r in selected))
            if not required or required != scope.required_revisions:
                return [fail("MISSING_OR_CHANGED_REQUIRED_OBSERVATION")], ""
            logical = [
                (r.observation_id, r.listing_id, r.field_semantics, r.session_date)
                for r in selected
            ]
            if len(set(logical)) != len(logical):
                return [fail("COMPETING_ACTIVE_OBSERVATION_REVISIONS")], ""
            history = {r.observation_revision_id: r for r in rows}
            parent = m["parent_dataset_version_id"]
            steps = 0
            while parent is not None:
                if steps >= 16:
                    raise c.PublicationError("REVISION_HISTORY_RESOURCE_LIMIT")
                old, oldrows = self._capture_dataset(parent)
                steps += 1
                for r in oldrows:
                    if (
                        r.observation_revision_id in history
                        and history[r.observation_revision_id] != r
                    ):
                        return [fail("REVISION_ID_REUSED_WITH_CHANGED_CONTENT")], ""
                    history[r.observation_revision_id] = r
                if len(history) > 100000:
                    raise c.PublicationError("REVISION_HISTORY_RESOURCE_LIMIT")
                parent = old["parent_dataset_version_id"]
            for r in selected:
                if r.supersedes_revision_id:
                    previous = history.get(r.supersedes_revision_id)
                    if (
                        previous is None
                        or previous.observation_id != r.observation_id
                        or previous.security_id != r.security_id
                        or previous.listing_id != r.listing_id
                        or previous.known_from is None
                        or previous.known_from >= r.known_from
                    ):
                        return [fail("UNKNOWN_OR_INVALID_SUPERSESSION_PARENT")], ""
                if (
                    r.source_rights_state != "NON_MARKET_CONTROL"
                    or r.observation_classification != "NON_MARKET_STRUCTURAL_CONTROL"
                ):
                    return [fail("SOURCE_RIGHTS_DENIED_OR_UNVERIFIED")], ""
            return [
                c.ReadinessCheck("dataset:" + pin.domain, "EXACT_NON_MARKET_SCOPE_VERIFIED", "PASS")
            ], c.digest((m, scope, required))
        except (ValueError, KeyError, OSError) as error:
            return [fail(getattr(error, "reason_code", "MANIFEST_INTEGRITY_FAILURE"))], ""

    def _compute(
        self,
        candidate: c.ReleaseCandidate,
        at: datetime,
        evidence_ids: tuple[str, ...],
        con: Connection | None = None,
    ) -> c.ReadinessEvaluation:
        c.at(at)
        p = self._get("release_profile_version", candidate.profile_digest, con)
        rules = {r.domain: r for r in p.required_datasets + p.optional_datasets}
        actual = {d.domain: d for d in candidate.datasets}
        required = {r.domain for r in p.required_datasets}
        optional = {r.domain for r in p.optional_datasets}
        accounting = c.DatasetAccounting(
            tuple(sorted(required & actual.keys())),
            tuple(sorted(required - actual.keys())),
            tuple(sorted(optional & actual.keys())),
            tuple(sorted(optional - actual.keys())),
            tuple(sorted(actual.keys() - rules.keys())),
        )
        checks = []
        receipts = []
        refs = []

        def check(
            key: str, state: str, ok: bool, reason: str = "", scope: c.BlockScope | None = None
        ) -> None:
            checks.append(
                c.ReadinessCheck(
                    key,
                    state,
                    "PASS" if ok else "BLOCKED",
                    scope or c.BlockScope(),
                    reason_codes=(reason,) if reason else (),
                )
            )

        check(
            "required_dataset_accounting",
            "COMPLETE" if not accounting.required_missing else "REQUIRED_MISSING",
            not accounting.required_missing and not accounting.unexpected,
        )
        check(
            "profile_interval",
            "VERSION_PINNED",
            p.profile_id == candidate.profile_id
            and p.profile_version == candidate.profile_version
            and p.namespace == candidate.namespace
            and c.halfopen(p.known_from, p.known_to, candidate.knowledge_cutoff)
            and p.valid_from <= candidate.financial_as_of
            and (p.valid_to is None or candidate.financial_as_of < p.valid_to)
            and candidate.created_at <= at,
        )
        for domain, pin in sorted(actual.items()):
            if domain in rules:
                result, receipt = self._dataset_checks(pin, rules[domain], candidate)
                checks.extend(result)
                receipts.append((domain, receipt))
        # Verify pinned upstream facts independently of producer check labels.
        c.bounded(candidate.upstream_references, 64)
        for reference in candidate.upstream_references:
            try:
                fact = self.storage.read_domain(reference, candidate.knowledge_cutoff)
                kind = type(fact).__name__
                receipts.append(("upstream:" + reference[0] + ":" + reference[1], c.digest(fact)))
                if kind == "ReviewRevision":
                    check(
                        "pinned_review:" + fact.revision_id,
                        fact.state,
                        fact.state in {"REJECTED", "CLOSED", "REPROCESS_VERIFIED"}
                        and fact.severity not in {"P0", "P1"},
                    )
                elif kind in {"CorrectionRevision", "ReprocessRequest", "ReprocessCompletion"}:
                    # The registered dependency graph is not independent impact coverage.
                    check(
                        "pinned_reprocess:" + reference[1],
                        "INDEPENDENT_IMPACT_COVERAGE_REQUIRED",
                        False,
                    )
                else:
                    check("pinned_upstream:" + reference[1], "UNSUPPORTED_UPSTREAM_PROOF", False)
            except (ValueError, KeyError, TypeError) as error:
                check(
                    "pinned_upstream:" + reference[1],
                    getattr(error, "reason_code", "UPSTREAM_PROOF_INVALID"),
                    False,
                )
        c.bounded(evidence_ids, 64)
        if len(set(evidence_ids)) != len(evidence_ids):
            raise c.PublicationError("DUPLICATE_EVIDENCE")
        evidence = tuple(self._get("release_evidence", eid, con) for eid in evidence_ids)
        check(
            "required_evidence_accounting",
            "PRESENT" if evidence else "MISSING",
            all(
                sum(e.evidence_type == t for e in evidence) == 1 for t in p.required_evidence_types
            ),
        )
        claims: dict[str, list[tuple[c.CheckClaim, str]]] = {}
        for e in evidence:
            refs.append((e.evidence_id, e.digest))
            good = (
                e.category == p.required_evidence_category
                and e.producer_identity == "NON_MARKET_TEST_RUNNER"
                and candidate.namespace == "NON_MARKET_TEST"
            )
            check(
                "evidence_category:" + e.evidence_id,
                e.category,
                good,
                "AUTHENTIC_AUTHORITY_NOT_ESTABLISHED" if not good else "",
            )
            check(
                "freshness:" + e.evidence_id,
                freshness(e.generated_at, at, p.maximum_evidence_age_seconds),
                freshness(e.generated_at, at, p.maximum_evidence_age_seconds) == "PASS"
                and e.evaluation_cutoff == candidate.knowledge_cutoff,
            )
            try:
                for claim in evidence_claims(e, candidate, p):
                    claims.setdefault(claim.check_id, []).append((claim, e.evidence_id))
            except ValueError:
                check("evidence_integrity:" + e.evidence_id, "INVALID", False)
                continue
        for key in p.required_checks:
            rows = claims.get(key, [])
            if len(rows) != 1:
                check(
                    key, "MISSING_OR_CONFLICTING", False, "MANDATORY_CHECK_MISSING_OR_CONFLICTING"
                )
                continue
            claim, eid = rows[0]
            if claim.state == "NOT_APPLICABLE" and key in p.not_applicable:
                checks.append(
                    c.ReadinessCheck(
                        key, claim.state, "NOT_APPLICABLE", claim.scope, evidence_references=(eid,)
                    )
                )
                continue
            ok = claim.state == "CONTROL_PASS" and candidate.namespace == "NON_MARKET_TEST"
            checks.append(
                c.ReadinessCheck(
                    key,
                    claim.state,
                    "PASS" if ok else "FAIL" if claim.state == "FAIL" else "BLOCKED",
                    claim.scope,
                    evidence_references=(eid,),
                    reason_codes=() if ok else ("HARD_BLOCK_" + key.upper(),),
                )
            )
        if con is None:
            with self.engine.connect() as conn:
                blocks = (
                    conn.execute(
                        text(
                            "SELECT payload FROM publication_block WHERE candidate=:id AND at<=:at"
                        ),
                        {"id": candidate.candidate_id, "at": at.astimezone(UTC).isoformat()},
                    )
                    .scalars()
                    .all()
                )
        else:
            blocks = (
                con.execute(
                    text("SELECT payload FROM publication_block WHERE candidate=:id AND at<=:at"),
                    {"id": candidate.candidate_id, "at": at.astimezone(UTC).isoformat()},
                )
                .scalars()
                .all()
            )
        for raw in blocks:
            claim = unpack(raw)
            check(claim.check_id, claim.state, False, "CURRENT_CRITICAL_BLOCK", claim.scope)
        if candidate.namespace == "PRODUCTION":
            check("production_capability", "DISABLED_REQUIRES_SEPARATE_AUTHORITY", False)
        if p.signature_policy == "NOT_REQUIRED":
            checks.append(
                c.ReadinessCheck("signature_status", "SIGNATURE_NOT_REQUIRED", "NOT_APPLICABLE")
            )
        else:
            check("signature_status", "SIGNATURE_VERIFICATION_BLOCKED", False)
        if p.warehouse_policy == "NOT_APPLICABLE":
            checks.append(c.ReadinessCheck("warehouse_status", "NOT_APPLICABLE", "NOT_APPLICABLE"))
        else:
            check("warehouse_status", "BLOCKED_EXTERNAL", p.warehouse_policy == "OPTIONAL")
        return c.ReadinessEvaluation(
            candidate.candidate_id,
            candidate.digest,
            p.digest,
            at,
            tuple(refs),
            tuple(receipts),
            tuple(checks),
            accounting,
            candidate.namespace,
        )

    def evaluate(
        self, candidate_id: str, at: datetime, *, evidence_ids: tuple[str, ...] | None = None
    ) -> c.ReadinessEvaluation:
        value = self._get("release_candidate", candidate_id)
        if evidence_ids is None:
            with self.engine.connect() as con:
                evidence_ids = tuple(
                    con.execute(
                        text(
                            "SELECT id FROM release_evidence WHERE candidate=:id ORDER BY id LIMIT 65"
                        ),
                        {"id": candidate_id},
                    ).scalars()
                )
        result = self._compute(value, at, evidence_ids)
        self.admit_evaluation(result)
        return result

    def admit_evaluation(self, result: c.ReadinessEvaluation) -> None:
        candidate = self._get("release_candidate", result.candidate_id)
        expected = self._compute(
            candidate, result.evaluation_at, tuple(e[0] for e in result.evidence_references)
        )
        if result != expected:
            raise c.PublicationError("READINESS_INDEPENDENT_RECONCILIATION_FAILED")
        with self.transaction() as con:
            old = con.execute(
                text("SELECT id FROM readiness_evaluation WHERE id=:id"), {"id": result.digest}
            ).scalar()
            self._put(
                con, "readiness_evaluation", result.digest, result, candidate=candidate.candidate_id
            )
            if not old:
                self._event(con, candidate.candidate_id, "EVALUATION_PENDING", result.digest)
                for i, check in enumerate(result.checks):
                    self._put(
                        con,
                        "readiness_check",
                        c.digest((result.digest, i)),
                        check,
                        evaluation=result.digest,
                    )
                self._event(
                    con,
                    candidate.candidate_id,
                    "TECHNICALLY_ELIGIBLE"
                    if result.eligible
                    else "EVALUATED_FAILED"
                    if any(k.outcome == "FAIL" for k in result.checks)
                    else "EVALUATED_BLOCKED",
                    result.digest,
                )

    def _manifest_model(
        self, candidate: c.ReleaseCandidate, ev: c.ReadinessEvaluation, at: datetime
    ) -> c.ReleaseManifest:
        return c.ReleaseManifest(
            candidate.candidate_id,
            candidate.digest,
            candidate.profile_id,
            candidate.profile_version,
            candidate.profile_digest,
            candidate.financial_as_of,
            candidate.knowledge_cutoff,
            candidate.datasets,
            ev.digest,
            c.digest(ev.evidence_references),
            c.digest((candidate.upstream_references, ev.dataset_receipts)),
            candidate.source_rights_policy_digest,
            candidate.source_authority_digest,
            c.digest(tuple(k for k in ev.checks if k.check_id == "review_status")),
            c.digest(tuple(k for k in ev.checks if k.check_id == "reprocess_status")),
            c.digest(candidate.dependency_coverage_state),
            candidate.exclusions,
            candidate.parent_release_id,
            at,
            candidate.namespace,
        )

    def build_manifest(
        self, candidate_id: str, evaluation_digest: str, at: datetime
    ) -> c.ReleaseManifest:
        c.at(at)
        candidate = self._get("release_candidate", candidate_id)
        ev = self._get("readiness_evaluation", evaluation_digest)
        if ev.candidate_id != candidate_id or not ev.eligible or ev.evaluation_at > at:
            raise c.PublicationError("CANDIDATE_NOT_TECHNICALLY_ELIGIBLE")
        value = self._manifest_model(candidate, ev, at)
        self.admit_manifest(value)
        return value

    def admit_manifest(self, value: c.ReleaseManifest) -> None:
        candidate = self._get("release_candidate", value.candidate_id)
        ev = self._get("readiness_evaluation", value.readiness_evaluation_digest)
        if (
            not ev.eligible
            or ev.candidate_id != candidate.candidate_id
            or self._manifest_model(candidate, ev, value.creation_timestamp) != value
        ):
            raise c.PublicationError("RELEASE_MANIFEST_RECONCILIATION_FAILED")
        with self.transaction() as con:
            old = con.execute(
                text("SELECT path FROM release_manifest WHERE id=:id"), {"id": value.release_id}
            ).scalar()
            if old is None:
                path = "manifests/" + uuid.uuid4().hex + ".json"
                CanonicalStore._install(cast(CanonicalStore, self), path, value.canonical_bytes)
            else:
                path = old
            self._put(
                con,
                "release_manifest",
                value.release_id,
                value,
                candidate=candidate.candidate_id,
                evaluation=ev.digest,
                path=path,
            )
        self.read_manifest(value.release_id)

    def read_manifest(self, release_id: str, con: Connection | None = None) -> c.ReleaseManifest:
        if con is None:
            with self.engine.connect() as conn:
                return self.read_manifest(release_id, conn)
        value = self._get("release_manifest", release_id, con)
        path = con.execute(
            text("SELECT path FROM release_manifest WHERE id=:id"), {"id": release_id}
        ).scalar()
        if (
            CanonicalStore._read(cast(CanonicalStore, self), str(path), 4000000)
            != value.canonical_bytes
        ):
            raise c.PublicationError("RELEASE_MANIFEST_INTEGRITY_FAILURE")
        return cast(c.ReleaseManifest, value)

    def authorize_control(
        self,
        candidate_id: str,
        evaluation_digest: str,
        manifest_digest: str,
        at: datetime,
        *,
        purpose: str = "PROMOTE",
        target_release: str | None = None,
    ) -> c.ReleaseApproval:
        c.at(at)
        candidate = self._get("release_candidate", candidate_id)
        p = self._get("release_profile_version", candidate.profile_digest)
        ev = self._get("readiness_evaluation", evaluation_digest)
        m = self.read_manifest("release-" + manifest_digest)
        if (
            purpose not in {"PROMOTE", "ROLLBACK", "REVOKE"}
            or candidate.namespace != "NON_MARKET_TEST"
            or p.namespace != "NON_MARKET_TEST"
        ):
            raise c.PublicationError("AUTHENTIC_RELEASE_AUTHORITY_NOT_CONFIGURED")
        if (
            ev.candidate_id != candidate_id
            or m.candidate_id != candidate_id
            or m.readiness_evaluation_digest != ev.digest
            or not ev.eligible
        ):
            raise c.PublicationError("APPROVAL_SCOPE_MISMATCH")
        if not self._compute(candidate, at, tuple(e[0] for e in ev.evidence_references)).eligible:
            raise c.PublicationError("APPROVAL_CURRENT_GATE_BLOCKED")
        identity = "approval-" + c.digest(
            (candidate_id, ev.digest, m.digest, at, purpose, target_release)
        )
        grant = c.ReleaseApproval(
            identity,
            candidate_id,
            candidate.digest,
            ev.digest,
            m.digest,
            p.digest,
            candidate.source_rights_policy_digest,
            candidate.source_authority_digest,
            at,
            purpose,
            "CONTROL_NOT_HUMAN",
            "NON_MARKET_CONTROL",
            at + timedelta(minutes=30),
            target_release,
        )
        with self.transaction() as con:
            if con.execute(
                text("SELECT id FROM approval_reference WHERE id=:id"), {"id": identity}
            ).first():
                return grant
            self._put(
                con,
                "approval_reference",
                identity,
                grant,
                candidate=candidate_id,
                evaluation=ev.digest,
                manifest=m.release_id,
            )
            self._event(con, candidate_id, "AWAITING_AUTHORIZATION", grant.digest)
            self._event(con, candidate_id, "AUTHORIZED", grant.digest)
        return grant

    def control_action_authority(
        self, release_id: str, purpose: str, at: datetime
    ) -> c.ReleaseApproval:
        m = self.read_manifest(release_id)
        if purpose not in {"REVOKE", "ROLLBACK"}:
            raise c.PublicationError("ACTION_AUTHORITY_PURPOSE")
        return self.authorize_control(
            m.candidate_id,
            m.readiness_evaluation_digest,
            m.digest,
            at,
            purpose=purpose,
            target_release=release_id,
        )

    def _current(self, con: Connection, profile: str, namespace: str) -> str | None:
        return con.execute(
            text("SELECT release FROM publication_selector WHERE namespace=:n AND profile=:p"),
            {"n": namespace, "p": profile},
        ).scalar()

    def _chronology(self, con: Connection, profile: str, namespace: str, at: datetime) -> None:
        latest = con.execute(
            text("SELECT max(at) FROM selector_history WHERE namespace=:n AND profile=:p"),
            {"n": namespace, "p": profile},
        ).scalar()
        if latest is not None and datetime.fromisoformat(latest) > at:
            raise c.PublicationError("BACKDATED_PUBLICATION_TRANSITION")

    def _revoked(self, con: Connection, release: str, at: datetime) -> bool:
        return (
            con.execute(
                text("SELECT id FROM revocation_record WHERE release=:r AND at<=:t LIMIT 1"),
                {"r": release, "t": at.astimezone(UTC).isoformat()},
            ).first()
            is not None
        )

    def _validate_promotion(
        self,
        candidate: c.ReleaseCandidate,
        ev: c.ReadinessEvaluation,
        grant: c.ReleaseApproval,
        m: c.ReleaseManifest,
        at: datetime,
        purpose: str,
        con: Connection | None = None,
    ) -> None:
        p = self._get("release_profile_version", candidate.profile_digest, con)
        if candidate.namespace != "NON_MARKET_TEST" or p.namespace != "NON_MARKET_TEST":
            raise c.PublicationError("PRODUCTION_PUBLICATION_DISABLED")
        if (
            not ev.eligible
            or ev.candidate_id != candidate.candidate_id
            or m.candidate_id != candidate.candidate_id
            or m.readiness_evaluation_digest != ev.digest
        ):
            raise c.PublicationError("CANDIDATE_EVALUATION_MANIFEST_MISMATCH")
        if not approval_allowed(grant, candidate, ev.digest, m.digest, p, at, purpose):
            raise c.PublicationError("APPROVAL_INVALID_OR_EXPIRED")
        if not self._compute(
            candidate, at, tuple(e[0] for e in ev.evidence_references), con
        ).eligible:
            raise c.PublicationError("PROMOTION_REVALIDATION_BLOCKED")
        if (
            verify_signature(None, m.canonical_bytes, p.signature_policy, at)
            != "SIGNATURE_NOT_REQUIRED"
        ):
            raise c.PublicationError("SIGNATURE_VERIFICATION_BLOCKED")
        if verify_warehouse(None, candidate, p.warehouse_policy, at) not in {
            "NOT_APPLICABLE",
            "OPTIONAL_MISSING",
        }:
            raise c.PublicationError("WAREHOUSE_VERIFICATION_BLOCKED")

    def _operation_retry(self, con: Connection, operation: str, h: str) -> str | None:
        old = con.execute(
            text("SELECT input_digest,release FROM promotion_operation WHERE id=:id"),
            {"id": operation},
        ).first()
        if old:
            if old[0] != h:
                raise c.PublicationError("OPERATION_ID_CONTENT_CHANGED")
            self.read_manifest(old[1], con)
            return str(old[1])
        return None

    def promote_release(
        self,
        candidate_id: str,
        expected_candidate_digest: str,
        expected_evaluation_digest: str,
        approval_reference: str,
        profile_version: str,
        expected_current_release_id: str | None,
        operation_id: str,
        promotion_at: datetime,
        *,
        hook: Callable[[str], None] | None = None,
    ) -> str:
        c.at(promotion_at)
        token(operation_id)
        request = c.digest(
            (
                candidate_id,
                expected_candidate_digest,
                expected_evaluation_digest,
                approval_reference,
                profile_version,
                expected_current_release_id,
                operation_id,
                promotion_at,
            )
        )
        with self.engine.connect() as con:
            old = self._operation_retry(con, operation_id, request)
            if old:
                return old

        def fault(phase: str) -> None:
            if hook:
                hook(phase)

        fault("before_candidate_verification")
        candidate = self._get("release_candidate", candidate_id)
        p = self._get("release_profile_version", candidate.profile_digest)
        if candidate.digest != expected_candidate_digest or p.profile_version != profile_version:
            raise c.PublicationError("PROMOTION_EXPECTATION_MISMATCH")
        ev = self._get("readiness_evaluation", expected_evaluation_digest)
        grant = self._get("approval_reference", approval_reference)
        m = self.read_manifest("release-" + grant.manifest_digest)
        self._validate_promotion(candidate, ev, grant, m, promotion_at, "PROMOTE")
        fault("after_candidate_verification")
        self.read_manifest(m.release_id)
        fault("after_manifest_installation")
        fault("before_catalog_transaction")
        with self.transaction() as con:
            old = self._operation_retry(con, operation_id, request)
            if old:
                return old
            if con.execute(
                text(
                    "SELECT id FROM release_event WHERE candidate=:c AND state='CANCELLED' LIMIT 1"
                ),
                {"c": candidate_id},
            ).first():
                raise c.PublicationError("CANDIDATE_CANCELLED")
            self._chronology(con, p.profile_id, p.namespace, promotion_at)
            if self._current(con, p.profile_id, p.namespace) != expected_current_release_id:
                raise c.PublicationError("COMPETING_PUBLICATION_SELECTOR")
            if self._revoked(con, m.release_id, promotion_at):
                raise c.PublicationError("RELEASE_REVOKED")
            if expected_current_release_id == m.release_id:
                raise c.PublicationError("ALREADY_PUBLISHED_USE_ORIGINAL_OPERATION")
            self.read_manifest(m.release_id, con)
            self._validate_promotion(candidate, ev, grant, m, promotion_at, "PROMOTE", con)
            self._event(con, candidate_id, "PROMOTION_PENDING", request, m.release_id)
            con.execute(
                text(
                    "INSERT INTO publication_selector VALUES (:n,:p,:r) ON CONFLICT(namespace,profile) DO UPDATE SET release=excluded.release"
                ),
                {"n": p.namespace, "p": p.profile_id, "r": m.release_id},
            )
            con.execute(
                text("INSERT INTO promotion_operation VALUES (:id,:h,:r)"),
                {"id": operation_id, "h": request, "r": m.release_id},
            )
            con.execute(
                text(
                    "INSERT INTO selector_history(namespace,profile,release,at,operation) VALUES (:n,:p,:r,:t,:op)"
                ),
                {
                    "n": p.namespace,
                    "p": p.profile_id,
                    "r": m.release_id,
                    "t": promotion_at.astimezone(UTC).isoformat(),
                    "op": operation_id,
                },
            )
            if expected_current_release_id:
                oldm = self.read_manifest(expected_current_release_id, con)
                self._event(con, oldm.candidate_id, "SUPERSEDED", m.release_id, oldm.release_id)
            self._event(
                con,
                candidate_id,
                "PUBLISHED",
                {
                    "evaluation": ev.digest,
                    "approval": grant.digest,
                    "rechecked_at": promotion_at,
                    "request": request,
                },
                m.release_id,
            )
            fault("during_catalog_transaction")
        fault("after_catalog_commit_before_acknowledgement")
        return m.release_id

    def resolve(
        self,
        profile_id: str,
        namespace: str,
        at: datetime,
        *,
        purpose: str,
        release_id: str | None = None,
    ) -> c.ApprovedRelease:
        c.at(at)
        if namespace != "NON_MARKET_TEST" or purpose != "CONTROL":
            raise c.PublicationError("PRODUCTION_CONSUMER_CAPABILITY_DISABLED")
        with self.engine.connect() as con:
            chosen = (
                release_id
                or con.execute(
                    text(
                        "SELECT release FROM selector_history WHERE namespace=:n AND profile=:p AND at<=:t ORDER BY at DESC,sequence DESC LIMIT 1"
                    ),
                    {"n": namespace, "p": profile_id, "t": at.astimezone(UTC).isoformat()},
                ).scalar()
            )
            if chosen is None:
                raise c.PublicationError("APPROVED_RELEASE_UNAVAILABLE")
            m = self.read_manifest(chosen, con)
            candidate = self._get("release_candidate", m.candidate_id, con)
            p = self._get("release_profile_version", m.profile_digest, con)
            if (m.profile_id, m.namespace) != (
                profile_id,
                namespace,
            ) or purpose not in p.consumer_scope:
                raise c.PublicationError("CONSUMER_PROFILE_PURPOSE_MISMATCH")
            published = con.execute(
                text(
                    "SELECT payload FROM release_event WHERE release=:r AND state='PUBLISHED' ORDER BY id DESC LIMIT 1"
                ),
                {"r": chosen},
            ).scalar()
            if published is None:
                raise c.PublicationError("UNPUBLISHED_CANDIDATE")
            if unpack(published)["rechecked_at"] > at:
                raise c.PublicationError("PUBLICATION_NOT_YET_KNOWN")
            if self._revoked(con, chosen, at):
                raise c.PublicationError("RELEASE_REVOKED")
            if not self._compute(
                candidate,
                at,
                tuple(
                    e[0]
                    for e in self._get(
                        "readiness_evaluation", m.readiness_evaluation_digest, con
                    ).evidence_references
                ),
                con,
            ).eligible:
                raise c.PublicationError("CURRENT_RELEASE_REQUIREMENTS_BLOCKED")
            return c.ApprovedRelease(
                chosen,
                m.digest,
                p.profile_id,
                p.profile_version,
                "PUBLISHED_NON_MARKET_TEST",
                m.financial_as_of,
                m.knowledge_cutoff,
                tuple(d.dataset_version for d in m.dataset_references),
                purpose,
                namespace,
            )

    def revoke(
        self,
        release_id: str,
        reason: str,
        evidence_reference: str,
        authority_reference: str,
        at: datetime,
    ) -> str:
        c.at(at)
        token(reason)
        token(evidence_reference)
        with self.transaction() as con:
            m = self.read_manifest(release_id, con)
            value = self._get("release_candidate", m.candidate_id, con)
            p = self._get("release_profile_version", value.profile_digest, con)
            grant = self._get("approval_reference", authority_reference, con)
            if grant.target_release != release_id or not approval_allowed(
                grant, value, m.readiness_evaluation_digest, m.digest, p, at, "REVOKE"
            ):
                raise c.PublicationError("REVOCATION_AUTHORITY_BLOCKED")
            if not con.execute(
                text("SELECT id FROM release_event WHERE release=:r AND state='PUBLISHED' LIMIT 1"),
                {"r": release_id},
            ).first():
                raise c.PublicationError("UNPUBLISHED_RELEASE_REVOCATION_REFUSED")
            key = c.digest((release_id, reason, evidence_reference, grant.digest, at))
            if con.execute(
                text("SELECT id FROM revocation_record WHERE id=:id"), {"id": key}
            ).first():
                return key
            con.execute(
                text("INSERT OR IGNORE INTO revocation_record VALUES (:id,:r,:a,:t,:p)"),
                {
                    "id": key,
                    "r": release_id,
                    "a": authority_reference,
                    "t": at.astimezone(UTC).isoformat(),
                    "p": pack((reason, evidence_reference, grant.digest, at)),
                },
            )
            self._event(con, value.candidate_id, "REVOKED", key, release_id)
            return key

    def rollback(
        self,
        release_id: str,
        expected_current_release_id: str,
        approval_reference: str,
        operation_id: str,
        at: datetime,
    ) -> str:
        c.at(at)
        token(operation_id)
        request = c.digest(
            (
                "ROLLBACK",
                release_id,
                expected_current_release_id,
                approval_reference,
                operation_id,
                at,
            )
        )
        with self.transaction() as con:
            old = self._operation_retry(con, operation_id, request)
            if old:
                return old
            m = self.read_manifest(release_id, con)
            value = self._get("release_candidate", m.candidate_id, con)
            p = self._get("release_profile_version", value.profile_digest, con)
            ev = self._get("readiness_evaluation", m.readiness_evaluation_digest, con)
            grant = self._get("approval_reference", approval_reference, con)
            self._chronology(con, p.profile_id, p.namespace, at)
            if self._current(con, p.profile_id, p.namespace) != expected_current_release_id:
                raise c.PublicationError("COMPETING_PUBLICATION_SELECTOR")
            if self._revoked(con, release_id, at):
                raise c.PublicationError("ROLLBACK_TARGET_REVOKED")
            if not con.execute(
                text("SELECT id FROM release_event WHERE release=:r AND state='PUBLISHED' LIMIT 1"),
                {"r": release_id},
            ).first():
                raise c.PublicationError("ROLLBACK_TARGET_NEVER_APPROVED")
            if grant.target_release != release_id:
                raise c.PublicationError("ROLLBACK_AUTHORITY_SCOPE")
            self._validate_promotion(value, ev, grant, m, at, "ROLLBACK", con)
            con.execute(
                text(
                    "UPDATE publication_selector SET release=:r WHERE namespace=:n AND profile=:p"
                ),
                {"r": release_id, "n": p.namespace, "p": p.profile_id},
            )
            con.execute(
                text("INSERT INTO promotion_operation VALUES (:id,:h,:r)"),
                {"id": operation_id, "h": request, "r": release_id},
            )
            con.execute(
                text("INSERT INTO rollback_record VALUES (:id,:op,:r,:p)"),
                {
                    "id": c.digest(request),
                    "op": operation_id,
                    "r": release_id,
                    "p": pack((expected_current_release_id, release_id, grant.digest, at)),
                },
            )
            con.execute(
                text(
                    "INSERT INTO selector_history(namespace,profile,release,at,operation) VALUES (:n,:p,:r,:t,:op)"
                ),
                {
                    "n": p.namespace,
                    "p": p.profile_id,
                    "r": release_id,
                    "t": at.astimezone(UTC).isoformat(),
                    "op": operation_id,
                },
            )
            self._event(con, value.candidate_id, "ROLLED_BACK", request, release_id)
            return release_id

    def block_candidate(self, candidate_id: str, claim: c.CheckClaim, at: datetime) -> None:
        c.at(at)
        value = self._get("release_candidate", candidate_id)
        if value.namespace != "NON_MARKET_TEST":
            raise c.PublicationError("AUTHENTIC_REVIEW_AUTHORITY_REQUIRED")
        with self.transaction() as con:
            con.execute(
                text("INSERT INTO publication_block VALUES (:id,:c,:t,:p)"),
                {
                    "id": c.digest((value.digest, claim, at)),
                    "c": candidate_id,
                    "t": at.astimezone(UTC).isoformat(),
                    "p": pack(claim),
                },
            )

    def transition(self, candidate_id: str, state: str, at: datetime) -> None:
        if state != "CANCELLED":
            raise c.PublicationError("USE_VERIFIED_LIFECYCLE_OPERATIONS")
        c.at(at)
        with self.transaction() as con:
            if con.execute(
                text(
                    "SELECT id FROM release_event WHERE candidate=:c AND state='PUBLISHED' LIMIT 1"
                ),
                {"c": candidate_id},
            ).first():
                raise c.PublicationError("PUBLISHED_RELEASE_REQUIRES_REVOCATION_OR_ROLLBACK")
            self._get("release_candidate", candidate_id, con)
            self._event(con, candidate_id, "CANCELLED", at)

    def rollback_empty(self) -> None:
        with self.transaction() as con:
            if any(
                con.exec_driver_sql("SELECT count(*) FROM " + t).scalar()
                for t in FACTS
                if t != "publication_schema"
            ) or any((self.root / "manifests").iterdir()):
                raise c.PublicationError("NONEMPTY_ROLLBACK_REFUSED")
            for table in (
                "selector_history",
                "rollback_record",
                "revocation_record",
                "publication_block",
                "promotion_operation",
                "publication_selector",
                "release_event",
                "approval_reference",
                "release_manifest",
                "readiness_check",
                "readiness_evaluation",
                "release_evidence",
                "release_candidate",
                "observation_scope",
                "release_profile_version",
                "publication_schema",
            ):
                con.exec_driver_sql("DROP TABLE " + table)

    def metadata_pin(
        self, reference: tuple[str, str, str], scope_id: str, known_at: datetime
    ) -> c.DatasetPin:
        from dataclasses import fields

        value = self.storage.read_domain(reference, known_at)
        schema_version = "logical:" + type(value).__name__ + "/v1"
        h = c.digest(
            (
                type(value).__module__,
                schema_version,
                tuple((f.name, str(f.type)) for f in fields(value)),
            )
        )
        scope = c.MetadataScope(
            scope_id, reference[0], reference, known_at, c.digest(value), schema_version, h
        )
        with self.transaction() as con:
            self._put(con, "observation_scope", scope_id, scope)
        return c.DatasetPin(
            reference[0], reference[1], reference[2], h, scope_id, "TRANSACTIONAL_METADATA"
        )
