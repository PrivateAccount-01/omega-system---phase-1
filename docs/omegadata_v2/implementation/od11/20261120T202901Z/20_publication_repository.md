# Persistent publication catalog

Additive SQLAlchemy/SQLite tables cover profile versions, independently pinned scopes, candidates, evidence, evaluations/checks, manifests, approval references, events, selectors/history, operations, revocations, rollbacks and current critical facts. Foreign keys, BEGIN IMMEDIATE, synchronous FULL, exact canonical serialization and immutable UPDATE/DELETE triggers protect accepted metadata. Selectors are the explicitly mutable coordination state; selection history remains immutable.

Insert, exact retry, changed duplicate, independent evaluation/manifest admission, restart, rollback, FK refusal, immutable row updates and competing operations were exercised in owned file-backed disposable databases. Read-only readers use query_only and skip writer initialization. Empty disposable rollback/recreation passes; any accepted fact/manifest refuses destructive rollback. No operational migration or same-process hostile-code tamper resistance is claimed.
