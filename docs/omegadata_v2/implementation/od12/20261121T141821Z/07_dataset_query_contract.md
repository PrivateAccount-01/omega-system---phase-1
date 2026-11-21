# Typed observation query

ObservationRequest requires exact version/schema, explicit half-open valid dates, historical cutoff, price/volume basis and page size. Date span <=3660days; stable security/listing filters and exchange are supported. Reported ticker is metadata only. NONE explicitly denotes absent volume basis. Manifest and row bases must match; no transformation is invented in a request.

OD10 Query remains AUDIT. DERIVED data require exact raw/adjustment/action/parameter lineage previously admitted using bound OD07 v2 proof. The consumer does not accept a standalone adjusted scalar or compute a new adjustment. Canonical observation semantics remain explicit; numerical equality does not authenticate a close/open/volume label. No adjusted history is required solely to establish membership.
