# Read-only application architecture

[create_consumer_app](source/src/omegadata/consumer/api.py) injects read-only publication/canonical repositories, optional pinned universe dependency, capability provider and runtime policy. No global app, settings, operational client, database initialization or legacy lifespan exists. ConsumerService centralizes authentication, exact approved-release resolution/recheck, dataset membership, time/universe validation, OD10 query, disclosure, pagination and serialization.

Six GET routes under /v1/control/releases/{release_id}: release, datasets, observations, provenance, export and universe. No mutation, arbitrary path/SQL/code/URL endpoint. TestClient invokes ASGI directly; no listener or deployment. Offline OpenAPI is retained in support/openapi. A factory-owned bounded cursor registry requires no new database, network service or dependency.
