# Append-only release lifecycle

Public operations separate construction, evaluation, authority and promotion. Evaluations can coexist for one immutable candidate. Internal append-only events record CANDIDATE_CREATED, EVALUATION_PENDING, EVALUATED_BLOCKED/FAILED or TECHNICALLY_ELIGIBLE, AWAITING_AUTHORIZATION/AUTHORIZED, PROMOTION_PENDING/PUBLISHED, SUPERSEDED, REVOKED and ROLLED_BACK. Cancellation is the only direct caller transition; arbitrary state promotion refuses.

Each operation enforces its own exact predecessor/proof conditions rather than forcing concurrent evaluations into one mutable status row. Cancelled candidates cannot promote. Published releases require revocation/rollback, not cancellation. Repeated operation identities reconcile exact input digests and return the original result; changed retries refuse. No revoked release can be selected for current use.
