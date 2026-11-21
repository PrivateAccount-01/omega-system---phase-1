# Exact release and dataset binding

Requests pin release ID, profile/version, manifest digest and explicit access_at. Queries also pin dataset/schema. After authentication, OD11 resolves the exact release at requested access time and trusted current time, checking publication, revocation, exact manifest and current obligations. A past access_at cannot bypass current revocation. Dataset pins must belong to that exact manifest and match OD10 manifest/schema fingerprints.

No latest pointer, storage selected_version, current security master, deterministic release path or directory enumeration supplies authority. Query/export repeat checks and recheck before returning. Capability-filtered dataset listing declares its visibility scope. Supported consistency is immutable pinned data plus current refusal checks in local repositories; no distributed atomic authorization claim is made.
