"""OD12 NON_MARKET_STRUCTURAL_CONTROL; literal scalar/state expectations only."""

import hashlib
import importlib
import json
import sys
from dataclasses import asdict, replace
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from test_od10_canonical_storage import D, K, commit, database, record

TOKEN = "EXPLICIT_NON_MARKET_TEST_CAPABILITY_NOT_A_PRODUCTION_KEY"


def build(root, rows=None, universe=None):
    from fastapi.testclient import TestClient

    from omegadata.canonical_storage.store import CanonicalStore
    from omegadata.consumer.api import create_consumer_app
    from omegadata.consumer.authority import StaticCapabilities
    from omegadata.consumer.contracts import Capability, RuntimePolicy
    from omegadata.consumer.service import PinnedUniverses
    from omegadata.publication import contracts as p
    from omegadata.publication.repository import PublicationRepository

    rows = rows or tuple(
        record(
            observation_id="control-" + str(i),
            observation_revision_id="revision-" + str(i),
            source_record_identity="row-" + str(i),
            known_from=K - timedelta(hours=1)
            if i == 0
            else K + timedelta(hours=1)
            if i == 3
            else K,
            value=Decimal("0")
            if i == 0
            else Decimal("1.2500")
            if i == 1
            else None
            if i == 2
            else Decimal("2.0001"),
            value_state="UNAVAILABLE" if i == 2 else "PRESENT",
        )
        for i in range(4)
    )
    store = database(root)
    from omegadata.canonical_storage.contracts import DatasetDefinition

    definition = DatasetDefinition(
        "control-dataset",
        "source_observations",
        "RAW",
        "canonical/v1",
        "RAW_UNADJUSTED",
        "AUDIT",
        ("control-source",),
        "COMPLETE_FOR_DECLARED_NON_MARKET_SCOPE",
        volume_basis="RAW",
    )
    version = store.commit(
        definition,
        rows,
        operation_id="operation-1",
        expected_partitions=tuple(
            sorted({r.exchange + "/" + r.trade_date.strftime("%Y-%m") for r in rows})
        ),
    )
    pub = PublicationRepository(root / "publication", storage=store, disposable_root=root)
    profile = replace(
        p.control_profile(K),
        profile_version="od12-control-v1",
        required_datasets=(replace(p.control_profile(K).required_datasets[0], volume_basis="RAW"),),
    )
    scope = pub.capture_scope(
        "scope", version, rows[0].trade_date, rows[0].trade_date + timedelta(days=1), K
    )
    pins = (pub.dataset_pin(version, scope.scope_id),)
    bindings = ()
    if universe is not None:
        x, up = universe
        from omegadata.universe.snapshots import get_universe_as_of

        snap = get_universe_as_of(
            x, x.definition.valid_from, x.definition.known_from, up, x.source_snapshot_id
        )
        ref = store.pin_domain(
            "universe_snapshots", snap.universe_snapshot_id, snap, snap.known_at, context=(x, up)
        )
        pin = pub.metadata_pin(ref, "universe-scope", K)
        pins += (pin,)
        profile = replace(
            profile,
            required_datasets=profile.required_datasets
            + (
                p.DomainRule(
                    "universe_snapshots",
                    ("logical:UniverseSnapshot/v1",),
                    price_basis="NOT_APPLICABLE",
                ),
            ),
        )
        bindings = ((snap.universe_snapshot_id, x, up, ref),)
    pub.register_profile(profile)
    candidate = p.ReleaseCandidate(
        profile.profile_id,
        profile.profile_version,
        profile.digest,
        rows[0].trade_date,
        K,
        K,
        pins,
        namespace="NON_MARKET_TEST",
    )
    pub.create_candidate(candidate)
    pub.add_evidence(p.control_evidence(candidate, profile, K))
    ev = pub.evaluate(candidate.candidate_id, K)
    m = pub.build_manifest(candidate.candidate_id, ev.digest, K)
    grant = pub.authorize_control(candidate.candidate_id, ev.digest, m.digest, K)
    rid = pub.promote_release(
        candidate.candidate_id,
        candidate.digest,
        ev.digest,
        grant.approval_id,
        profile.profile_version,
        None,
        "publish",
        K + timedelta(seconds=1),
    )
    readonly = CanonicalStore(store.root, disposable_root=root, read_only=True)
    releases = PublicationRepository(
        pub.root, storage=readonly, disposable_root=root, read_only=True
    )
    capability = Capability(
        "control-client",
        "NON_MARKET_CONTROL",
        "NON_MARKET_TEST",
        (rid,),
        ((profile.profile_id, profile.profile_version),),
        ("control-dataset", "universe_snapshots"),
        K,
        K + timedelta(hours=1),
        allow_payload=True,
        allow_export=True,
    )
    provider = StaticCapabilities(((hashlib.sha256(TOKEN.encode()).hexdigest(), capability),))
    runtime = RuntimePolicy(
        clock=lambda: K + timedelta(seconds=30), maximum_page_size=100, maximum_export_rows=100
    )
    dependency = PinnedUniverses(readonly, bindings) if bindings else None
    app = create_consumer_app(releases, readonly, dependency, provider, runtime)
    e = SimpleNamespace(
        pub=pub,
        store=store,
        readonly=readonly,
        releases=releases,
        profile=profile,
        candidate=candidate,
        manifest=m,
        release=rid,
        version=version,
        app=app,
        client=TestClient(app),
        capability=capability,
        provider=provider,
        runtime=runtime,
        dependency=dependency,
        rows=rows,
        headers={"Authorization": "Bearer " + TOKEN},
    )
    e.access = {
        "release_profile_id": profile.profile_id,
        "release_profile_version": profile.profile_version,
        "release_manifest_digest": m.digest,
        "access_at": (K + timedelta(seconds=10)).isoformat(),
    }
    e.query = {
        **e.access,
        "dataset_version_id": version,
        "schema_version": "canonical/v1",
        "decision_known_at": K.isoformat(),
        "valid_from": rows[0].trade_date.isoformat(),
        "valid_to": (rows[0].trade_date + timedelta(days=1)).isoformat(),
        "price_basis": "RAW_UNADJUSTED",
        "volume_basis": "RAW",
        "page_size": 10,
    }
    return e


def get(e, params=None, suffix="observations", headers=None):
    return e.client.get(
        "/v1/control/releases/" + e.release + "/datasets/control-dataset/" + suffix,
        params=e.query if params is None else params,
        headers=e.headers if headers is None else headers,
    )


@pytest.mark.parametrize("case", [f"C{i:02}" for i in range(1, 36)])
def test_contract(case, tmp_path, monkeypatch):
    from omegadata.consumer.contracts import ConsumerError

    e = build(tmp_path)
    if case == "C01":
        r = e.client.get("/v1/control/releases/" + e.release, params=e.access, headers=e.headers)
        assert r.status_code == 200
        assert (
            r.json()["release_id"] == e.release
            and r.json()["publication_namespace"] == "NON_MARKET_TEST"
            and not r.json()["financial_eligible"]
        )
    elif case == "C02":
        r = e.client.get(
            "/v1/control/releases/release-" + "0" * 64, params=e.access, headers=e.headers
        )
        assert r.status_code == 404
    elif case == "C03":
        a = e.pub.control_action_authority(e.release, "REVOKE", K + timedelta(seconds=2))
        e.pub.revoke(
            e.release, "CONTROL_ONLY", "control-proof", a.approval_id, K + timedelta(seconds=2)
        )
        r = get(e)
        assert r.status_code == 409 and r.json()["reason_code"] == "REVOKED_RELEASE"
    elif case == "C04":
        assert get(e, {**e.query, "release_profile_id": "wrong"}).status_code in (403, 404)
    elif case == "C05":
        assert get(e, {**e.query, "purpose": "RESEARCH"}).status_code == 422
    elif case in ("C06", "C34"):
        from fastapi.testclient import TestClient

        from omegadata.consumer.api import create_consumer_app
        from omegadata.consumer.authority import StaticCapabilities

        cap = replace(e.capability, purpose="RESEARCH")
        provider = StaticCapabilities(((hashlib.sha256(TOKEN.encode()).hexdigest(), cap),))
        e.client = TestClient(
            create_consumer_app(e.releases, e.readonly, None, provider, e.runtime)
        )
        assert get(e).status_code == 503
    elif case == "C07":
        r = e.client.get(
            "/v1/control/releases/" + e.release + "/datasets/not-authorized/observations",
            params=e.query,
            headers=e.headers,
        )
        assert r.status_code == 404
    elif case == "C08":
        entry = e.store.manifest(e.version)["file_entries"][0]
        path = e.store.root / entry["relative_path"]
        raw = path.read_bytes()
        path.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
        assert get(e).status_code == 409
    elif case == "C09":
        r = get(e)
        assert r.status_code == 200
        body = r.json()
        assert (
            body["dataset_version_id"] == e.version
            and body["release_manifest_digest"] == e.manifest.digest
            and [v["observation_revision_id"] for v in body["records"]]
            == ["revision-0", "revision-1", "revision-2"]
        )
    elif case == "C10":
        assert (
            get(
                e,
                {
                    **e.query,
                    "valid_from": (D + timedelta(days=1)).isoformat(),
                    "valid_to": (D + timedelta(days=2)).isoformat(),
                },
            ).json()["records"]
            == []
        )
    elif case == "C11":
        assert (
            get(e, {**e.query, "listing_ids": ["00001"]}).json()["records"][0]["listing_id"]
            == "00001"
        )
    elif case == "C12":
        assert get(e, {**e.query, "exchange": "CANARY-Y"}).json()["records"] == []
    elif case == "C13":
        assert get(e, {**e.query, "price_basis": "BACKWARD_ADJUSTED"}).status_code == 409
    elif case == "C14":
        assert get(e, {**e.query, "volume_basis": "NONE"}).status_code == 409
    elif case == "C15":
        b = get(e).json()
        assert len(b["records"]) == 3 and b["exclusion_summary"]["FUTURE_INFORMATION"] == 1
        assert "2.0001" not in json.dumps(b)
    elif case == "C16":
        before = get(e).json()
        new = replace(
            e.rows[1],
            observation_revision_id="correction",
            supersedes_revision_id="revision-1",
            known_from=K + timedelta(seconds=2),
            value=Decimal("7"),
        )
        commit(e.store, (new,), "later-correction", e.version, definition={"volume_basis": "RAW"})
        assert get(e).json()["records"] == before["records"]
    elif case == "C17":
        assert (
            get(
                e,
                {
                    **e.query,
                    "universe_snapshot_id": "absent",
                    "universe_id": "CONTROL_SCOPE",
                    "membership_policy_version": "membership-v1",
                    "membership_knowledge_cutoff": K.isoformat(),
                    "identity_granularity": "SECURITY",
                },
            ).status_code
            == 404
        )
    elif case == "C18":
        from omegadata.consumer.service import PinnedUniverses

        with pytest.raises(ConsumerError) as error:
            PinnedUniverses(e.readonly, ()).resolve(
                e.manifest,
                "missing",
                "CONTROL_SCOPE",
                "membership-v1",
                D,
                K,
                "SECURITY",
                "MEMBERSHIP_VIEW",
            )
        assert error.value.reason_code == "UNIVERSE_SNAPSHOT_UNAVAILABLE"
    elif case == "C19":
        params = {**e.query, "page_size": 1}
        values = []
        while True:
            r = get(e, params)
            assert r.status_code == 200
            r = r.json()
            values.extend(v["observation_revision_id"] for v in r["records"])
            cursor = r["pagination"]["next_cursor"]
            if cursor is None:
                break
            params = {**params, "cursor": cursor}
        assert values == ["revision-0", "revision-1", "revision-2"]
    elif case in ("C20", "C21", "C22"):
        params = {**e.query, "page_size": 1}
        cursor = get(e, params).json()["pagination"]["next_cursor"]
        if case == "C20":
            params["cursor"] = cursor[:-1] + ("A" if cursor[-1] != "A" else "B")
        elif case == "C21":
            params.update(cursor=cursor, dataset_version_id="other-version")
        else:
            params.update(cursor=cursor, decision_known_at=(K - timedelta(minutes=1)).isoformat())
        assert get(e, params).status_code in (409, 422)
    elif case == "C23":
        b = get(e).json()
        assert b["records"][0]["value"] == {
            "numeric_type": "DECIMAL",
            "decimal": "0",
            "numerator": None,
            "denominator": None,
            "state": "PRESENT",
        }
        assert b["records"][1]["value"]["decimal"] == "1.2500"
    elif case == "C24":
        values = [r["value"] for r in get(e).json()["records"]]
        assert (
            values[0]["decimal"] == "0"
            and values[2]["decimal"] is None
            and values[2]["state"] == "UNAVAILABLE"
        )
    elif case == "C25":
        b = get(e).json()
        assert (
            b["records"][0]["source_artifact_reference"] == "control-artifact"
            and b["provenance_summary"]["dataset_manifest_digest"]
            == e.candidate.datasets[0].manifest_digest
        )
    elif case == "C26":
        assert "NON_MARKET_CONTROL" in get(e).json()["records"][0]["hard_block_reasons"]
    elif case == "C27":
        from omegadata.canonical_storage.contracts import QueryResult

        bad = asdict(replace(e.rows[0], source_rights_state="DENIED"))
        monkeypatch.setattr(e.readonly, "query", lambda q: QueryResult((bad,), (), 1, 1, e.version))
        r = get(e)
        assert r.status_code == 403 and "decimal" not in r.text
    elif case == "C28":
        b = get(e).json()
        r = get(e, {**e.query, "format": "JSON"}, "export")
        assert r.status_code == 200 and r.json()["records"] == b["records"]
        assert "x-od12-export-receipt" in r.headers
    elif case == "C29":
        assert get(e, {**e.query, "page_size": 100001}, "export").status_code == 422
    elif case == "C30":
        import builtins

        from omegadata.canonical_storage.store import CanonicalStore
        from omegadata.consumer import api
        from omegadata.publication.repository import PublicationRepository

        original_import = builtins.__import__
        legacy_before = sys.modules.get("omegadata.api.main")

        def import_guard(name, *args, **kwargs):
            assert name not in {
                "omegadata.api.main",
                "omegadata.config",
                "omegadata.db.session",
                "omegadata.track_b.release_manager",
            }
            return original_import(name, *args, **kwargs)

        def no_service(*args, **kwargs):
            raise AssertionError("IMPORT_TIME_OPERATIONAL_SERVICE")

        monkeypatch.setattr(builtins, "__import__", import_guard)
        monkeypatch.setattr(CanonicalStore, "__init__", no_service)
        monkeypatch.setattr(PublicationRepository, "__init__", no_service)

        monkeypatch.setattr(
            e.readonly, "transaction", lambda: (_ for _ in ()).throw(AssertionError("WRITE"))
        )
        spec = importlib.util.spec_from_file_location("od12_import_probe", api.__file__)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        assert sys.modules.get("omegadata.api.main") is legacy_before
    elif case == "C31":
        before = (e.pub.root / "catalog.sqlite").read_bytes()
        for path in ("promote", "approve", "release", "trade", "reprocess-complete"):
            assert e.client.post("/" + path, headers=e.headers).status_code in (404, 405)
        assert get(e).status_code == 200 and (e.pub.root / "catalog.sqlite").read_bytes() == before
    elif case == "C32":
        import inspect

        import omegadata.consumer.api as api

        assert not hasattr(api, "app")
        source = inspect.getsource(api)
        assert all(
            forbidden not in source
            for forbidden in (
                "omegadata.api.main",
                "get_latest_release_record",
                "_read_release_dataset",
                "pd.read_parquet",
            )
        )
        assert not any(
            r.path.startswith("/prices") or r.path == "/releases/latest" for r in e.app.routes
        )
    elif case == "C33":
        r = get(e, {**e.query, "sql": "SELECT secret FROM arbitrary_path"})
        assert r.status_code == 422
        assert not any(x in r.text for x in ("/home/", "Traceback", "E:\\"))
    else:
        assert get(e, headers={}).status_code == 401
        assert get(e, headers={"Authorization": "Bearer change-me"}).status_code == 401


def test_upstream_production_refusal_unchanged(tmp_path):
    from test_od11_publication import setup_control

    from omegadata.publication.contracts import PublicationError

    repo, store, p, c, e = setup_control(tmp_path)
    with pytest.raises(PublicationError, match="PRODUCTION_CONSUMER_CAPABILITY_DISABLED"):
        repo.resolve(p.profile_id, "PRODUCTION", K, purpose="RESEARCH")


def reconfigure(e, capability=None, runtime=None):
    from fastapi.testclient import TestClient

    from omegadata.consumer.api import create_consumer_app
    from omegadata.consumer.authority import StaticCapabilities

    capability = capability or e.capability
    runtime = runtime or e.runtime
    provider = StaticCapabilities(((hashlib.sha256(TOKEN.encode()).hexdigest(), capability),))
    e.client = TestClient(
        create_consumer_app(e.releases, e.readonly, e.dependency, provider, runtime)
    )


@pytest.mark.parametrize(
    "case",
    [
        "historical-replay",
        "cutoff-limit",
        "naive-cutoff",
        "future-access",
        "expired-capability",
        "revoked-capability",
        "metadata-only",
        "cursor-expiry",
        "arrow-values",
        "export-byte-budget",
        "redacted-errors",
        "cache-policy",
        "revocation-mid-query",
    ],
)
def test_adversarial_boundaries(case, tmp_path, monkeypatch):
    e = build(tmp_path)
    if case == "historical-replay":
        r = get(e, {**e.query, "decision_known_at": (K - timedelta(minutes=30)).isoformat()})
        assert r.status_code == 200
        assert [v["observation_revision_id"] for v in r.json()["records"]] == ["revision-0"]
        assert (
            r.json()["historical_information_replay"]
            and not r.json()["actual_historical_publication_availability"]
        )
    elif case == "cutoff-limit":
        assert (
            get(
                e, {**e.query, "decision_known_at": (K + timedelta(seconds=1)).isoformat()}
            ).status_code
            == 409
        )
    elif case == "naive-cutoff":
        assert (
            get(e, {**e.query, "decision_known_at": K.replace(tzinfo=None).isoformat()}).status_code
            == 422
        )
    elif case == "future-access":
        assert (
            get(e, {**e.query, "access_at": (K + timedelta(hours=2)).isoformat()}).status_code
            == 409
        )
    elif case == "expired-capability":
        reconfigure(e, replace(e.capability, expires_at=K + timedelta(seconds=20)))
        assert get(e).status_code == 401
    elif case == "revoked-capability":
        reconfigure(e, replace(e.capability, revoked=True))
        assert get(e).status_code == 401
    elif case == "metadata-only":
        reconfigure(e, replace(e.capability, allow_payload=False))
        assert get(e).status_code == 403
        assert (
            e.client.get(
                "/v1/control/releases/" + e.release, params=e.access, headers=e.headers
            ).status_code
            == 200
        )
    elif case == "cursor-expiry":
        clock = [K + timedelta(seconds=30)]
        reconfigure(
            e, runtime=replace(e.runtime, clock=lambda: clock[0], cursor_lifetime_seconds=1)
        )
        q = {**e.query, "page_size": 1}
        cursor = get(e, q).json()["pagination"]["next_cursor"]
        clock[0] += timedelta(seconds=2)
        assert get(e, {**q, "cursor": cursor}).status_code == 422
    elif case == "arrow-values":
        import pyarrow as pa

        r = get(e, {**e.query, "format": "ARROW"}, "export")
        assert r.status_code == 200
        table = pa.ipc.open_stream(r.content).read_all()
        assert table["value_decimal"].to_pylist() == ["0", "1.2500", None]
        assert (
            table["listing_id"].to_pylist() == ["00001"] * 3
            and table.schema.field("known_from").type.tz == "UTC"
        )
        receipt = json.loads(r.headers["x-od12-export-receipt"])
        assert receipt["export_digest"] == hashlib.sha256(r.content).hexdigest()
    elif case == "export-byte-budget":
        reconfigure(e, runtime=replace(e.runtime, maximum_export_bytes=1024))
        assert get(e, {**e.query, "format": "JSON"}, "export").status_code == 422
    elif case == "redacted-errors":
        from omegadata.canonical_storage.contracts import StorageError

        def failed(q):
            raise StorageError("/home/private-owner/signing/PRIVATE_SECRET")

        monkeypatch.setattr(e.readonly, "query", failed)
        r = get(e)
        assert r.status_code == 503 and "PRIVATE_SECRET" not in r.text and "/home" not in r.text
    elif case == "cache-policy":
        r = get(e)
        assert (
            r.headers.get("cache-control") == "no-store"
            and "authorization" in r.headers.get("vary", "").lower()
        )
    else:
        original = e.readonly.query
        grant = e.pub.control_action_authority(e.release, "REVOKE", K + timedelta(seconds=30))

        def revoked(q):
            result = original(q)
            e.pub.revoke(
                e.release,
                "CONTROL_REVOKED",
                "control-proof",
                grant.approval_id,
                K + timedelta(seconds=30),
            )
            return result

        monkeypatch.setattr(e.readonly, "query", revoked)
        r = get(e)
        assert r.status_code == 409 and r.json()["reason_code"] == "REVOKED_RELEASE"


def test_future_lineage_is_not_historical_provenance(tmp_path):
    rows = (
        record(observation_id="known", observation_revision_id="known"),
        record(
            observation_id="future",
            observation_revision_id="future",
            known_from=K + timedelta(hours=1),
            lineage=(("parameter_availability", "future-private-id", "a" * 64),),
        ),
    )
    e = build(tmp_path, rows)
    r = get(e)
    assert r.status_code == 200 and "future-private-id" not in r.text


@pytest.mark.parametrize("case", ["exact-membership", "unknown-coverage", "universe-capability"])
def test_pinned_od08_consumer_boundary(case, tmp_path):
    from test_od06_contracts import D as UD
    from test_od06_contracts import K as UK
    from test_od08_universe import setup_case

    c, x, m, coverage, policy, run = setup_case()
    if case == "unknown-coverage":
        x = replace(x, coverage=(replace(coverage, state="UNKNOWN"),))
    e = build(
        tmp_path,
        (
            record(
                trade_date=UD,
                session_date=UD,
                economic_valid_from=UD,
                known_from=UK,
                security_id="security-a",
                listing_id="listing-a",
            ),
        ),
        (x, policy),
    )
    snap = run(x, UD, UK, policy, x.source_snapshot_id)
    binding = {
        "universe_id": snap.universe_id,
        "universe_snapshot_id": snap.universe_snapshot_id,
        "membership_policy_version": snap.policy_version,
        "membership_knowledge_cutoff": UK.isoformat(),
        "identity_granularity": "SECURITY",
    }
    if case == "universe-capability":
        reconfigure(e, replace(e.capability, dataset_ids=("control-dataset",)))
    r = get(e, {**e.query, **binding, "decision_known_at": UK.isoformat()})
    if case == "unknown-coverage":
        assert r.status_code == 409 and r.json()["reason_code"] == "UNIVERSE_COVERAGE_UNKNOWN"
    elif case == "universe-capability":
        assert r.status_code == 404
    else:
        assert r.status_code == 200 and [v["security_id"] for v in r.json()["records"]] == [
            "security-a"
        ]
        assert (
            r.json()["provenance_summary"]["universe_snapshot_id"] == snap.universe_snapshot_id
            and not r.json()["financial_eligible"]
        )


def test_calendar_date_is_not_silently_a_timestamp(tmp_path):
    e = build(tmp_path)
    r = get(e, {**e.query, "valid_from": D.isoformat() + "T00:00:00Z"})
    assert r.status_code == 422


def test_cursor_binds_actual_release_and_preserves_old_selection(tmp_path):
    from omegadata.publication import contracts as p

    e = build(tmp_path)
    candidate = replace(
        e.candidate, created_at=K + timedelta(seconds=2), parent_release_id=e.release
    )
    e.pub.create_candidate(candidate)
    e.pub.add_evidence(p.control_evidence(candidate, e.profile, K + timedelta(seconds=2)))
    ev = e.pub.evaluate(candidate.candidate_id, K + timedelta(seconds=2))
    manifest = e.pub.build_manifest(candidate.candidate_id, ev.digest, K + timedelta(seconds=2))
    grant = e.pub.authorize_control(
        candidate.candidate_id, ev.digest, manifest.digest, K + timedelta(seconds=2)
    )
    old = e.release
    reconfigure(e, replace(e.capability, release_ids=(old, manifest.release_id)))
    params = {**e.query, "page_size": 1}
    cursor = get(e, params).json()["pagination"]["next_cursor"]
    e.pub.promote_release(
        candidate.candidate_id,
        candidate.digest,
        ev.digest,
        grant.approval_id,
        e.profile.profile_version,
        old,
        "later-promotion",
        K + timedelta(seconds=2),
    )
    assert (
        get(e, {**params, "cursor": cursor}).json()["records"][0]["observation_revision_id"]
        == "revision-1"
    )
    e.release = manifest.release_id
    assert (
        get(e, {**params, "release_manifest_digest": manifest.digest, "cursor": cursor}).status_code
        == 422
    )


def test_untrusted_reason_text_cannot_disclose_internal_paths(tmp_path):
    e = build(tmp_path, (record(hard_block_reasons=("/home/private-owner/secret-control",)),))
    r = get(e)
    assert r.status_code == 403 and "private-owner" not in r.text


def test_one_pinned_version_replays_multiple_knowledge_revisions(tmp_path):
    old = record(
        known_from=K - timedelta(hours=2), known_to=K - timedelta(hours=1), value=Decimal("3.1250")
    )
    corrected = replace(
        old,
        observation_revision_id="corrected-revision",
        supersedes_revision_id=old.observation_revision_id,
        known_from=K - timedelta(hours=1),
        known_to=None,
        value=Decimal("6.2500"),
    )
    e = build(tmp_path, (old, corrected))
    before = get(e, {**e.query, "decision_known_at": (K - timedelta(minutes=90)).isoformat()})
    after = get(e)
    assert before.status_code == 200 and after.status_code == 200
    assert [
        (r["observation_revision_id"], r["value"]["decimal"]) for r in before.json()["records"]
    ] == [(old.observation_revision_id, "3.1250")]
    assert [
        (r["observation_revision_id"], r["value"]["decimal"]) for r in after.json()["records"]
    ] == [("corrected-revision", "6.2500")]
    assert before.json()["dataset_version_id"] == after.json()["dataset_version_id"] == e.version
    assert not before.json()["actual_historical_publication_availability"]
