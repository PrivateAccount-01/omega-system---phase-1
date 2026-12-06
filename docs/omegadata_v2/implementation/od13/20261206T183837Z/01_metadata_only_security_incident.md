# Metadata-only incident

Machine-readable required fields: [incident.json](support/incident.json).

The exact six latest changed paths are in [changed-paths.txt](support/changed-paths.txt): one ignore-file edit, two preparatory Python scripts, two added private-key-directory entries and one added revocation-directory entry. Classification is based exclusively on path metadata. No claim is made about key validity, fingerprint, ownership, production credentials or actual credential use.

The parent already tracks two other private-key-directory entries, one revocation-directory entry, and three GnuPG store files. The last accepted engineering commit is therefore not itself a secret-free Git tree. Do not clone or archive that tree as a clean-source recovery shortcut.

The current ignore rules cover virtual environments/caches, not GnuPG. Filename-only check-ignore returned exit 1 (no ignore match) for harmless candidate paths. Ignore rules cannot remove tracked objects. Local Git tracking is confirmed; remote object reachability, repository visibility, downloads, forks, caches, collaborator access and production use are UNKNOWN. GitHub CLI is unavailable on this host; no remote content was requested. A remote-tracking branch name is not an access audit.

Approved code inspection finds release_gpg_home defaulting to ./artifacts/gnupg in src/omegadata/config.py. Legacy track_b/release_manager.py resolves that home, lists secret keys, can auto-generate a key when no key ID is configured, signs manifests and verifies signatures through GPG. These methods were inspected as source only and never invoked. No matching signing invocation was found in .github/workflows by the targeted search; absence there is not proof of absence in local/manual consumers. Inventory all release callers before restoring operational integration.