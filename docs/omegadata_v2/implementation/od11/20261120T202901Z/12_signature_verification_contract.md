# Signature verification refusal contract

The abstract receipt distinguishes required/not-required, present/invalid, untrusted signer, wrong manifest scope, expiry/revocation and blocked verification. A receipt string claiming SIGNATURE_VALID is insufficient: no trusted financial verifier is configured. Missing or invalid signatures block required profiles. The canary profile explicitly declares NOT_REQUIRED; this is not authentic signature validation.

No custom cryptography, signing key generation, _ensure_gpg_key, actual production signing or key access occurred. The accepted worker denies child exec, and no permitted trusted public-key evidence bundle was supplied. Actual signature positive-path validation is BLOCKED_INPUT. A future established verifier must bind exact manifest bytes, signer trust, scope and current revocation without conferring source rights.
