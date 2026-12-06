# Preventative hygiene proposal

After separately approved repository maintenance, add these narrow patterns to the root ignore file:

```gitignore
/artifacts/gnupg/
**/private-keys-v1.d/
**/openpgp-revocs.d/
/.env
/.env.local
/.env.production
```

The configured credential store is release_gpg_home. The config also supports a database password; ignore real local environment files while retaining .env.example. No actual environment or credential-file contents were inspected. Do not globally ignore source/test fixture trees or all PEM files. No root ignore-file change was applied while Stage B is blocked.

[check-secret-paths.ps1](support/check-secret-paths.ps1) is an offline commit-tree filename detector. Run it against an exact candidate commit before publication. It exits 1 for GnuPG/private/revocation stores, common credential stores, private-key formats and unexpected environment credentials. It prints only an aggregate count. Public certificates sharing a sensitive extension require explicit review rather than automatic acceptance. The detector is deliberately structural: disguised secret contents require a separately approved content scanner; it does not claim complete secret detection.

Self-test uses 19 harmless strings only; no fixture key files exist. Both the current and parent trees must be rejected. It is not wired into CI/hooks in this blocked run. Existing tracked objects remain untouched.