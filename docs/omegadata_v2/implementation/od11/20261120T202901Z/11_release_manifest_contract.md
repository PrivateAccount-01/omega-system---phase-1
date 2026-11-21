# Exact immutable release manifests

Manifest binds candidate/profile identities, financial and knowledge dates, exact dataset pins, evaluation/quality/lineage digests, source-rights and authority identities, review/reprocess/dependency scope, exclusion accounting, parent and creation time. Canonical bytes determine release identity; changed same-date content cannot overwrite an earlier release.

Admission reconstructs the expected manifest from persisted inputs and evaluation. O_EXCL no-replace installs and verified reads reuse OD10 descriptor-safe file operations. Publication state is append-only event history, not a rewrite of historical manifest bytes. Hashes identify bytes and are not digital signatures. Arbitrary same-process hostile access is outside the API trust boundary.
