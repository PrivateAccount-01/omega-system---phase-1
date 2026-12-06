param([switch]$SelfTest, [string]$Commit = 'HEAD')
$ErrorActionPreference = 'Stop'
# Filename-only screening: never open a candidate or print its content.
function Test-SecretPath([string]$Name) {
    $n = $Name.Replace('\', '/').ToLowerInvariant()
    if ($n -match '(^|/)\.env\.(example|sample|template)$') { return $false }
    return ($n -match '(^|/)(gnupg|\.gnupg|private-keys-v1\.d|openpgp-revocs\.d|\.ssh|\.aws|\.azure|\.kube)(/|$)' -or
        $n -match '(^|/)(\.env(\.[^/]+)?|credentials(\.json)?|secrets\.(json|ya?ml)|id_(rsa|dsa|ecdsa|ed25519)|\.netrc|\.npmrc|\.pypirc)$' -or
        $n -match '\.(key|p12|pfx|jks|keystore|rev|pem|asc|gpg|kbx)$')
}
if ($SelfTest) {
    $deny = @('artifacts/gnupg/pubring.kbx', 'a/private-keys-v1.d/CONTROL.key', 'openpgp-revocs.d/CONTROL.rev', '.env', '.env.production', 'keys/CONTROL.pem', '.aws/credentials', '.ssh/id_ed25519', 'a/CONTROL.p12', 'a/CONTROL.pfx', 'a/CONTROL.jks', 'a/CONTROL.keystore', '.kube/config', '.npmrc')
    $allow = @('.env.example', 'src/omegadata/config.py', 'tests/unit/test_keys.py', 'docs/security.md', 'config/source_rights.json')
    $deny += @('.env.staging', 'a/CONTROL.asc', 'a/CONTROL.gpg', 'a/CONTROL.kbx')
    $allow += @('.env.sample', '.env.template')
    foreach ($name in $deny) { if (-not (Test-SecretPath $name)) { throw 'Structural deny control failed' } }
    foreach ($name in $allow) { if (Test-SecretPath $name) { throw 'Structural allow control failed' } }
    Write-Output ('PASS filename-only structural controls: ' + ($deny.Count + $allow.Count))
    exit 0
}
if ($Commit -notmatch '^(HEAD|[0-9a-fA-F]{40})$') { throw 'Use HEAD or an exact commit SHA' }
$names = @(git ls-tree -r --name-only $Commit)
if ($LASTEXITCODE -ne 0) { throw 'Cannot enumerate commit paths' }
$count = @($names | Where-Object { Test-SecretPath $_ }).Count
if ($count -gt 0) { Write-Output "REJECT: $count prohibited paths; contents not accessed"; exit 1 }
Write-Output 'PASS: no prohibited paths in commit tree (filename-only; not a content scan)'
exit 0
