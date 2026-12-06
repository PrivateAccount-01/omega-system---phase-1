$ErrorActionPreference = 'Stop'
$root = (Get-Location).Path
$out = Split-Path $PSScriptRoot -Parent
$prior = Join-Path $root 'docs/omegadata_v2/implementation/od12/20261121T141821Z'
$utf8 = New-Object Text.UTF8Encoding($false)
function Save([string]$Name, [string]$Text) {
    $path = Join-Path $out $Name
    if (Test-Path -LiteralPath $path) { throw 'Refuse existing evidence overwrite' }
    [IO.File]::WriteAllText($path, $Text, $utf8)
}
function Json([string]$Name, $Value) { Save $Name ($Value | ConvertTo-Json -Depth 30) }
function HashBytes([byte[]]$Bytes) {
    $h = [Security.Cryptography.SHA256]::Create()
    try { return [BitConverter]::ToString($h.ComputeHash($Bytes)).Replace('-', '').ToLowerInvariant() } finally { $h.Dispose() }
}
$commands = @()
function Run([string]$Label, [string]$Exact, [scriptblock]$Action, [string]$StderrClass) {
    $start = [DateTime]::UtcNow
    $global:LASTEXITCODE = 0
    $result = @(& $Action 2>&1 | ForEach-Object { "$_" })
    $code = $LASTEXITCODE
    Save "support/$Label.txt" ($result -join "`n")
    $script:commands += [ordered]@{exact_command=$Exact; input_manifest_digest=$null; runtime=$PSVersionTable.PSVersion.ToString(); platform='Windows PowerShell'; start_utc=$start.ToString('o'); end_utc=[DateTime]::UtcNow.ToString('o'); exit_code=$code; passed=$null; failed=$null; skipped=$null; not_run='Not a pytest invocation'; stderr_classification=$StderrClass; evidence_reference="support/$Label.txt"}
}
Run 'commit-identity' 'git show -s --format=%H%n%P%n%cI HEAD' { git show -s '--format=%H%n%P%n%cI' HEAD } 'NONE'
Run 'changed-paths' 'git diff-tree --no-commit-id --name-status -r 5e5059f7ea68c0902d13bb5ed777b47ef84339ad' { git diff-tree --no-commit-id --name-status -r 5e5059f7ea68c0902d13bb5ed777b47ef84339ad } 'NONE'
Run 'parent-key-paths' 'git ls-tree -r --name-only ffb5532d6fee6c379711f2c8d62ad76b6292fdac -- artifacts/gnupg' { git ls-tree -r --name-only ffb5532d6fee6c379711f2c8d62ad76b6292fdac -- artifacts/gnupg } 'NONE'
Run 'hygiene-selftest' 'powershell -NoProfile -File support/check-secret-paths.ps1 -SelfTest' { powershell -NoProfile -File "$PSScriptRoot/check-secret-paths.ps1" -SelfTest } 'NONE'
Run 'hygiene-head' 'powershell -NoProfile -File support/check-secret-paths.ps1 -Commit HEAD' { powershell -NoProfile -File "$PSScriptRoot/check-secret-paths.ps1" -Commit HEAD } 'EXPECTED_SECRET_PATH_REJECTION'
Run 'hygiene-parent' 'powershell -NoProfile -File support/check-secret-paths.ps1 -Commit ffb5532d6fee6c379711f2c8d62ad76b6292fdac' { powershell -NoProfile -File "$PSScriptRoot/check-secret-paths.ps1" -Commit ffb5532d6fee6c379711f2c8d62ad76b6292fdac } 'EXPECTED_SECRET_PATH_REJECTION'
$preservation = Get-Content -LiteralPath "$prior/20_preservation_manifest.json" -Raw | ConvertFrom-Json
$rows = @()
foreach ($r in $preservation.combined_delivery) {
    if ($r.path -notmatch '^(src/|scripts/|tests/unit/|config/)' -or $r.path -match '(^|/)\.\.(/|$)|gnupg|private-keys-v1.d|openpgp-revocs.d') { throw 'Receipt path rejected' }
    $name = Join-Path "$prior/source" $r.path
    $bytes = [IO.File]::ReadAllBytes($name)
    $raw = HashBytes $bytes
    $lf = HashBytes ([Text.Encoding]::UTF8.GetBytes([Text.Encoding]::UTF8.GetString($bytes).Replace("`r`n", "`n")))
    $rows += [ordered]@{path=$r.path; expected=$r.after_sha256; raw_sha256=$raw; lf_diagnostic_sha256=$lf; byte_exact=($raw -eq $r.after_sha256); lf_diagnostic_matches=($lf -eq $r.after_sha256)}
}
$sealBytes = [IO.File]::ReadAllBytes("$prior/evidence-sha256.json")
$incident = [ordered]@{
    incident_id='OD13-SEC-20261206T183837Z'; detected_commit='5e5059f7ea68c0902d13bb5ed777b47ef84339ad'; detected_at=[DateTime]::UtcNow.ToString('o');
    affected_path_classes=@('GnuPG private-key directory', 'OpenPGP revocation-certificate directory', 'GnuPG credential/trust store');
    exposure_classification='CONFIRMED_TRACKED_SUSPECT_SECRET_PATHS; content/credential validity not inspected; remote reachability UNKNOWN';
    credential_validity_status='UNKNOWN'; signing_usage_status='LEGACY_LOCAL_SIGNING_CODE_CONFIRMED; actual affected-key use UNKNOWN'; repository_access_review_status='UNKNOWN';
    owner_decision_required=$true; remote_cleanup_status='NOT_EXECUTED'; credential_rotation_status='NOT_EXECUTED'; production_impact_status='UNKNOWN';
    repository_visibility='UNKNOWN'; latest_added_private_key_paths=2; latest_added_revocation_paths=1; parent_private_key_paths=2; parent_revocation_paths=1;
    fingerprint_inference='NOT_PERFORMED'; contents_accessed=$false
}
Json 'support/incident.json' $incident
Save '00_scope_and_commit_identity.md' @'
# OD-13 security triage: BLOCKED at Stage B

Execution mode: OD13_SECURITY_TRIAGE_AND_CODE_ONLY_IMPLEMENTATION. Branch: feature/od01-source-rights. HEAD: 5e5059f7ea68c0902d13bb5ed777b47ef84339ad. Parent: ffb5532d6fee6c379711f2c8d62ad76b6292fdac. Initial worktree clean. Only this new dossier is written; no commit or push is authorized by the current directive.

Scope performed: metadata-only incident triage, approved source-document inspection, filename-only hygiene controls, baseline identity diagnostics. Stage C was not started. The required Stage B stop condition applies: sealed Linux workspace and reproducible OD-12 tests cannot be verified because WSL fails to launch.

No suspect-file contents were opened, hashed, decoded, copied or emitted. No GPG command, source collection, application import, operational dependency construction, signing, cleanup, history rewrite or publication occurred. This is a sealed blocked-run record, not a completed OD-13 engineering acceptance dossier.
'@
Save '01_metadata_only_security_incident.md' @'
# Metadata-only incident

Machine-readable required fields: [incident.json](support/incident.json).

The exact six latest changed paths are in [changed-paths.txt](support/changed-paths.txt): one ignore-file edit, two preparatory Python scripts, two added private-key-directory entries and one added revocation-directory entry. Classification is based exclusively on path metadata. No claim is made about key validity, fingerprint, ownership, production credentials or actual credential use.

The parent already tracks two other private-key-directory entries, one revocation-directory entry, and three GnuPG store files. The last accepted engineering commit is therefore not itself a secret-free Git tree. Do not clone or archive that tree as a clean-source recovery shortcut.

The current ignore rules cover virtual environments/caches, not GnuPG. Filename-only check-ignore returned exit 1 (no ignore match) for harmless candidate paths. Ignore rules cannot remove tracked objects. Local Git tracking is confirmed; remote object reachability, repository visibility, downloads, forks, caches, collaborator access and production use are UNKNOWN. GitHub CLI is unavailable on this host; no remote content was requested. A remote-tracking branch name is not an access audit.

Approved code inspection finds release_gpg_home defaulting to ./artifacts/gnupg in src/omegadata/config.py. Legacy track_b/release_manager.py resolves that home, lists secret keys, can auto-generate a key when no key ID is configured, signs manifests and verifies signatures through GPG. These methods were inspected as source only and never invoked. No matching signing invocation was found in .github/workflows by the targeted search; absence there is not proof of absence in local/manual consumers. Inventory all release callers before restoring operational integration.
'@
Save '02_owner_security_action_packet.md' @'
# Accountable owner action packet - no actions executed

Publication and operational integration remain BLOCKED. Assign an accountable incident owner and security reviewer; preserve the existing incident state. Do not attach private-key or revocation contents to this record.

1. Determine ownership and intended scope through an approved secure credential inventory. Establish identities independently; filenames are not verified public-key fingerprints. Record whether these are retired, disposable or active credentials and whether passphrase protection exists, without sharing private material.
2. Review GitHub visibility, present/historical collaborators, team permissions, deploy keys, automation tokens, forks, clones, CI artifacts/caches and available access logs. Record evidence retention limits. Do not assert every collaborator accessed these objects.
3. Identify release-signing, verification, CI/manual release callers and downstream trust roots. Map signatures to independently established public identities and assess affected historical releases. A cryptographically valid signature alone does not establish financial acceptance.
4. Decide revocation versus retirement with the key owner, considering dependent verification and archival trust. Approve replacement identities and secure storage outside the repository. Separately authorize any revocation, rotation or trust-root change; none is done here.
5. Approve a repository-maintenance plan for current tracked paths and reachable history, forks/caches and remote artifacts as applicable. Freeze publication until reviewed. Back up incident evidence under owner-controlled access. Explicit approval is required before deleting remote objects, rewriting history or force-pushing; an ignore patch is insufficient.
6. Verify replacement signing/verification in a separately approved nonproduction procedure, review historical signature consequences, obtain owner sign-off and independently re-scan the publication tree/history before lifting the gate.

Required owner decisions: identity/ownership, credential disposition, dependent trust remediation, repository cleanup scope, access-review conclusion and production-impact determination. Status for each: UNKNOWN / NOT_EXECUTED. Incident significance: potentially high; actual production impact UNKNOWN.
'@
Json '03_clean_baseline_verification.json' ([ordered]@{
    status='BLOCKED'; accepted_engineering_commit='ffb5532d6fee6c379711f2c8d62ad76b6292fdac'; parent_identity_confirmed=$true;
    prior_receipt='docs/omegadata_v2/implementation/od12/20261121T141821Z/'; combined_delivery_count=$rows.Count;
    windows_byte_exact=@($rows|Where-Object {$_.byte_exact}).Count; windows_lf_only_matches=@($rows|Where-Object {-not $_.byte_exact -and $_.lf_diagnostic_matches}).Count;
    source_rows=$rows; receipt_seal_raw_sha256=(HashBytes $sealBytes); expected_native_seal_sha256='3bf1f12e97f699efec635f6037b4ab3208e8dafa1d59af74d06061ad01151dce';
    receipt_seal_lf_diagnostic_sha256=(HashBytes ([Text.Encoding]::UTF8.GetBytes([Text.Encoding]::UTF8.GetString($sealBytes).Replace("`r`n", "`n"))));
    diagnostic_normalization_is_authorization=$false; full_3880_source_snapshot_verified=$false; native_seal_verified=$false; clean_workspace_established=$false;
    original_integration_prior_receipt=$preservation.original_checkout_integrated; original_payload_access_prior_receipt=$preservation.original_payload_access;
    OD05XR1_authorization='UNKNOWN; prior external register PENDING_HUMAN_OWNER_REVIEW, PAYLOAD_ACCESS UNKNOWN_NOT_INDEPENDENTLY_EXCLUDED';
    bootstrap_executed=$false; unsafe_baseline_path_used=$false;
    WSL_probes=@(@{command='wsl --list --quiet';exit_code=0;result='Ubuntu and docker-desktop listed after escalation'}, @{command='wsl -d Ubuntu -- sh -c <exact-path existence/stat checks>';exit_code=1;result='Wsl/Service/E_UNEXPECTED'}, @{command='wsl -d Ubuntu --exec /bin/true';exit_code=1;result='Wsl/Service/E_UNEXPECTED'});
    WSL_probe_start_end_utc=$null; timing_note='Initial probe timings not persisted; not fabricated. Tool transcript records commands and elapsed times.';
    B01='BLOCKED'; B02='BLOCKED'; B03='NOT_EXECUTED'; B04='NOT_EXECUTED'; B05='PASS'; B06='BLOCKED'; B07='BLOCKED'; B08='PASS';
    minimal_unblock='Restore Ubuntu WSL service and make the exact sealed OD-12 source receipt/runtime accessible for independent verification; no authorization to use OD05XR1 or the mixed checkout is inferred.'
})
Save 'hygiene-proposal.md' @'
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
'@
Json '18_focused_test_results.json' @{status='NOT_EXECUTED';reason='Stage B blocks OD13 and OD12 application tests';hygiene_controls='support/hygiene-selftest.txt';commands=$commands;application_tests_run=0;authentic_rows_verified=0}
Json '19_full_engineering_matrix.json' @{status='NOT_EXECUTED';current_total=$null;commands=$commands;prior_results='ARCH only: OD12 57; engineering A 1618 passed/12 skipped; unchanged diagnostic 4 B failures/4 C deselected. Not reproduced.';classification_changes=$false;realdata_tests_run=0;required_checks_not_run=@('OD13 focused/crash/concurrency/resource','OD12/OD11/OD10/OD09/OD08/OD07/OD06/OD05 regressions','full engineering A','unchanged non-realdata diagnostic','ruff','mypy','pip check','compileall','native Linux containment probes')}
Json '22_external_dependencies.json' @{security_owner_action='BLOCKED';repository_visibility='UNKNOWN';access_review='UNKNOWN';WSL_runtime='BLOCKED: Wsl/Service/E_UNEXPECTED';OD05XR1='PENDING_HUMAN_OWNER_REVIEW';source_policy_records=13;source_policy_state='PENDING_REVIEW';permission_states_changed=$false;production_integration='BLOCKED';OD14='NOT_AUTHORIZED'}
Json '23_preservation_manifest.json' @{initial_worktree='CLEAN';existing_files_modified=@();new_scope='this dossier only';suspect_contents_accessed=$false;original_financial_payload_access=$false;original_incident_payload_access=$false;application_execution=$false;bootstrap_execution=$false;source_policy_change=$false;signing=$false;credential_remediation=$false;history_rewrite=$false;commit=$false;push=$false;patch_replay='NOT_EXECUTED: Stage B blocked; no application patch exists';seal='evidence-sha256.json excludes itself; integrity hash, not a signature or acceptance certificate'}
$frozen = @('Security incident triage','Clean 79-file upstream baseline','Legacy orchestration audit','Local-first architecture','Immutable job definitions','Verified calendar scheduling','Source-rights enforcement','Deterministic idempotency','Durable task and attempt ledger','Transactional lease and fencing','Bounded retry policy','Dead-letter and review','Actual process-crash recovery','Complete backfill accounting','Dependency graph integrity','Source freshness semantics','Safe metrics and local alerts','Resource and backpressure','OD09/OD10 integration','OD11/OD12 boundaries','Independent non-market end-to-end test','Focused/full regressions','No unresolved P0/P1 in tested code-only scope','Authentic financial blockers retained','Complete OD14 dependency handoff')
$criteria = @(); for($i=0;$i -lt $frozen.Count;$i++) { $state='NOT_EXECUTED'; if($i -eq 0 -or $i -eq 23){$state='PASS'}; if($i -eq 1){$state='BLOCKED'}; $criteria += @{id=('F{0:D2}' -f ($i+1));criterion=$frozen[$i];state=$state} }
Json 'support/acceptance-freeze.json' @{frozen_before_implementation=$true;implementation_started=$false;criteria=$criteria;note='Short labels refer to the full fixed criteria in the current user directive; no criteria waived'}
Json '24_acceptance_matrix.json' @{criteria=$criteria;engineering_overall='BLOCKED';security_clearance='BLOCKED';financial_acceptance='BLOCKED';independent_human_acceptance=$false}
$gate=[ordered]@{SECURITY_INCIDENT_IDENTIFIED='PASS';SECURITY_OWNER_ACTION_REQUIRED='BLOCKED';CREDENTIAL_IMPACT_STATUS='BLOCKED';REPOSITORY_CLEANUP_STATUS='NOT_EXECUTED';OD13_CLEAN_BASELINE='BLOCKED'}
foreach($n in @('JOB_CONTRACTS','CALENDAR','SOURCE_RIGHTS','IDEMPOTENCY','PERSISTENCE','LEASE_FENCING','RETRIES','CRASH_RECOVERY','BACKFILL','DEPENDENCIES','METRICS','ALERTS','UPSTREAM_INTEGRATION')){$gate['OD13_'+$n]='NOT_EXECUTED'}
$gate['OD13_ENGINEERING_OVERALL']='BLOCKED'; $gate['OD13_AUTHENTIC_FINANCIAL_VALIDATION']='BLOCKED'; $gate['OD13_PRODUCTION_INTEGRATION']='BLOCKED'; $gate['OD14_CODE_ONLY_READINESS']='BLOCKED'; $gate['unknown_status_details']='Credential validity/impact and repository visibility/access UNKNOWN; no remediation inferred'
Json '25_final_gatekeeper.json' $gate
Save '26_od14_dependency_handoff.md' "# OD14 dependency handoff: BLOCKED`n`nOD13 is incomplete. No OD14 readiness or execution is granted. Resolve clean-source Stage B, complete all OD13 engineering and verification, and retain the separate owner security/publication gate. No operational, financial or production authorization changes."
Save '27_final_report.md' @'
# OD13 final blocked-run report

Result: BLOCKED at B01/B02/B06/B07. Two independent WSL launch attempts failed with Wsl/Service/E_UNEXPECTED. No native clean workspace, full receipt verification, containment proof or reproducible prior tests can be established. The Windows 79-file receipt diagnostic finds 2 exact files and 77 LF-only matches; this is not sealed-source execution clearance. The preparatory bootstrap references uncleared OD05XR1 and was not executed. Do not substitute a clone, recursive copy or Git archive of the mixed tree.

Completed: metadata-only incident record, owner packet, preventative ignore proposal, executable filename-only detector and negative structural controls, exact baseline diagnostics, explicit acceptance states and evidence seal. Not completed: OD13 application implementation, application tests, benchmarks, patch replay and OD14 handoff readiness. No application engineering PASS is claimed.

Risks: potentially high-severity suspect credential exposure (validity/production impact UNKNOWN); P1 baseline/isolation verification blocker; P2 content-disguised secrets are outside structural detector coverage; historical access and remote cleanup unknown. No new dependency adopted. No original financial rows verified; 13 pending source-policy records remain blocked. B/C test classifications unchanged. No test failure converted to skip.

Commands/results: [command evidence](19_full_engineering_matrix.json), [baseline gate](03_clean_baseline_verification.json), [hygiene tests](support/hygiene-selftest.txt). Metadata-only commands do not constitute financial or orchestration tests. Same-agent review only; no independent human acceptance.

Minimal unblock: restore Ubuntu WSL startup and access to the exact sealed OD12 receipt, staged source and existing runtime so Stage B can be independently verified. Owner security remediation is a distinct gate for publication and integration. Stop here; no commit, push, signing, key rotation, history rewrite, original-data access or OD14 execution.
'@
$deferred=@{'04_legacy_orchestration_audit.md'='Full fourteen-component audit';'05_architecture_decision.md'='Orchestration architecture';'06_job_contract.md'='Immutable job contract';'07_calendar_and_source_rights.md'='Calendar/source integration';'08_task_ledger_and_idempotency.md'='Task ledger';'09_lease_and_fencing.md'='Lease/fencing';'10_retry_policy.md'='Retry engineering';'12_dependency_graph.md'='Dependency graph';'13_backfill_contract.md'='Backfill';'14_source_freshness.md'='Freshness';'15_metrics_and_local_alerts.md'='Metrics/alerts';'16_upstream_integration.md'='Upstream integration';'17_negative_first_tests.md'='OD13 application tests';'21_persistence_and_rollback.md'='Persistence/replay'}
foreach($n in $deferred.Keys){ Save $n ("# " + $deferred[$n] + " - NOT_EXECUTED`n`nStage B clean-source gate is BLOCKED. No implementation, acceptance or verification is claimed. See [baseline verification](03_clean_baseline_verification.json). Existing original application and evidence remain untouched.") }
Json '11_crash_recovery_results.json' @{status='NOT_EXECUTED';process_interruptions=0;reason='Stage B blocked';exactly_once_claim=$false;power_loss_claim=$false}
Json '20_performance_results.json' @{status='NOT_EXECUTED';measured_workloads=@();reason='Stage B blocked; no projected rates/latencies/memory measurements'}
$seal=@(); foreach($file in Get-ChildItem -LiteralPath $out -File -Recurse){$relative=$file.FullName.Substring($out.Length+1).Replace('\','/'); $seal += @{path=$relative;bytes=$file.Length;sha256=(Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash.ToLowerInvariant()} }
Json 'evidence-sha256.json' @{schema='od13.blocked-evidence/v1';created_utc=[DateTime]::UtcNow.ToString('o');scope='metadata-only blocked-run dossier; no security clearance';files=$seal}
Write-Output ('Created blocked-run dossier; sealed entries: ' + $seal.Count)
