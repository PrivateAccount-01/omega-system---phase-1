# Deterministic bounded cursor contract

Canonical key: trade_date,security_id,listing_id,observation_revision_id. Duplicate keys refuse. Opaque random server-side cursor binds full capability, release/dataset manifests, version, normalized filters/page size/cutoff, policy version and last key. Changed release/version/filter/cutoff, malformed/tampered/expired cursor and invalid continuation key refuse. Every page repeats authentication/publication/integrity checks.

Registry is locked, bounded256entries/300seconds by default, expiry capped by capability; process restart invalidates it. This is not a signed authorization token or distributed registry. Later promotion leaves older pinned pagination unchanged. Each page still verifies files and scans its bounded OD10 date/identity selection; no unsafe integrity or authorization cache. This correctness-first cost is measured explicitly.
