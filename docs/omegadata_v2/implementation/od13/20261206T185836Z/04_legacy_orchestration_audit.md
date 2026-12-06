# Existing-component audit

Applied/tested data-free Linux snapshot only; original application integration false. No authentic financial or production acceptance.

- `src/omegadata/track_a/orchestration.py`: **LEGACY_RISK_RETAINED** — Constructs DownloadManager; no scheduling graph may instantiate it. SHA256 `74585a1c94e1599b743dadf4b86f60ad2b180416f58886b38e97fbda0bb4038a`.
- `src/omegadata/track_a/download_manager.py`: **LEGACY_RISK_RETAINED** — Operational transport/cache; keep out of code-only execution. SHA256 `342bc2528d5ab31a4f951faf7fd8b22e288fa758d90aed40e4d5b83aabecbf91`.
- `src/omegadata/track_a/source_rights.py`: **REUSE** — Exact source operation and revision evaluated before execution. SHA256 `7f0e74800b4e148f5e2926c0e414983bde5591b93d81a47be07f619b28287fbd`.
- `src/omegadata/track_a/trading_calendar.py`: **LEGACY_RISK_RETAINED** — Config/weekday convenience is not verified OD06 authority. SHA256 `468719b7f9f8be6f384d11b31a91c882cc78a1c5f7a88611319db69b4706ba68`.
- `src/omegadata/track_a/monitoring.py`: **WRAP** — Reuse concepts only; bounded local stage counters implemented separately. SHA256 `17c08ed57fbc6b6bc26c204139f06c69fa2b7304b41449d72def4fe98853d1d9`.
- `src/omegadata/track_a/alerting.py`: **LEGACY_RISK_RETAINED** — External transport not invoked; append-only local alerts used. SHA256 `8e6013e17f528e6cf7d45953dedbec6fa895d11c44d88b71c0f5ccd3dcd3d020`.
- `src/omegadata/track_a/slo.py`: **WRAP** — SLO concept retained; authentic timing remains independently evidenced. SHA256 `662ca27802a6ee4f67606728a641066a13286ba3df56eff9d7c974570d14f67a`.
- `src/omegadata/session_calendar.py`: **REUSE** — Versioned bitemporal VerifiedCalendar, no guessed session facts. SHA256 `779141af68899f346e159c4e65a6463de4cdc6f478b72eaf226055ec7ab5436d`.
- `src/omegadata/reconciliation/reviews.py`: **WRAP** — Immutable completion and human-authority contracts stay separate. SHA256 `35d8f6703a8b1548aaedc03012aa1c3b7879b028537c466607cb8ffd290bd8f0`.
- `src/omegadata/reconciliation/dependencies.py`: **REUSE** — Replay proof validation remains required. SHA256 `f7c3d1d5ff1a2a034dfe71434ddff985275f4c9b88b983a0214f710253c5453f`.
- `src/omegadata/reconciliation/repository.py`: **WRAP** — Existing append-only contract, no status-string self-certification. SHA256 `ac47fa7d7ddc2e7d733d5f783309fc9a84a9628a3301627c5cd5550d7fd3d37b`.
- `src/omegadata/canonical_storage/store.py`: **WRAP** — Verify exact operation/version/manifest and actual files on each acknowledgement. SHA256 `1164dc212e8761bc531f969a5411a80a574e57102036797bcd799293bc820070`.
- `src/omegadata/publication/repository.py`: **WRAP** — Scheduler never grants production promotion. SHA256 `3e8af7af650469faa8d67ba43bdc76de37654743aedde0d6ae1dcdf4c6fcc8cc`.
- `src/omegadata/consumer/api.py`: **REUSE** — Read-only routes untouched; no scheduler mutation endpoints. SHA256 `ba5c41d80c67506dbf4e57623528a4ab24a94723202ff0f7e980c0399a098a61`.

The static component audit invoked no legacy ingestion, download or alerting method. Guarded/mocked legacy paths remain exercised by unchanged isolated regression tests. Pure legacy rights-factor arithmetic was probed in an isolated anonymous numerical control, reproducing both defects. The OD07 opt-in verified-session/missing-parameter path is retained; legacy retirement or separate remediation remains a production gate.
