# Candidates and required datasets

Candidate content identifies exact immutable profile, financial date, explicit knowledge cutoff, creation time, required/optional dataset pins, independent observation scopes, source/authority identities, upstream proof references, parent and exclusions. Changed content gets a different candidate ID. Same-date releases coexist.

For Parquet domains, OD10 verifies exact bytes/schema/manifest first. Required observation scope is captured from the verified dataset and independently reconciled against visible revisions; matching counts cannot substitute for matching identities/digests. Competing revisions and missing/unknown supersession parents refuse. Typed transactional metadata pins preserve logical schema, class fingerprint, exact payload and domain identity. Optional missing domains remain visible. Empty data are not a verified absence.
