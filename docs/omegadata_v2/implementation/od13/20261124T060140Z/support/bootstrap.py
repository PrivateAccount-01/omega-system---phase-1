"""Receipt-only OD13 controller; never enumerate the original checkout."""
import hashlib
import json
import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path

P = Path('/home/parilrupani/omega-od12-20261121T141821Z')
S = P / 'staged/repo'
D = P / 'delivery-final/docs/omegadata_v2/implementation/od12/20261121T141821Z'
B = Path('/home/parilrupani/omega-od13-20261124T060140Z')
RT = '/home/parilrupani/omega-od02v-37b3vimd/venv312'


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def save(p, value):
    with p.open('x') as stream:
        json.dump(value, stream, indent=2)


def main():
    B.mkdir(exist_ok=True)
    assert not any(B.iterdir()), 'Refuse reuse of populated OD13 workspace'
    seal = D / 'evidence-sha256.json'
    assert sha(seal) == '3bf1f12e97f699efec635f6037b4ab3208e8dafa1d59af74d06061ad01151dce'
    sealed = json.loads(seal.read_bytes())['files']
    for n, r in sealed.items():
        p = D / n
        assert not p.is_symlink() and p.stat().st_nlink == 1
        assert p.stat().st_size == r['bytes'] and sha(p) == r['sha256'], n
    preservation = json.loads((D / '20_preservation_manifest.json').read_bytes())
    combined = preservation['combined_delivery']
    assert len(combined) == 79
    base = Path('/home/parilrupani/omega-od05xr1-r1-afb1e01c18/output/repo')
    for r in combined:
        assert sha(S / r['path']) == r['after_sha256'], r['path']
        if r['before_sha256'] is None:
            assert not (base / r['path']).exists(), r['path']
        else:
            assert sha(base / r['path']) == r['before_sha256'], r['path']
    pins = json.loads((D / 'support/final-source-pins.json').read_bytes())
    receipt = json.loads(next((P / 'staged').glob('receipt-*.json')).read_bytes())
    classes = {r['path']: r['class'] for r in receipt['files']}
    rows = []
    for n, pin in pins.items():
        p = S / n
        st = p.lstat()
        assert not p.is_symlink() and st.st_nlink == 1 and sha(p) == pin, n
        row = dict(path=n, host=str(p), device=st.st_dev, sha256=pin,
                   bytes=st.st_size, **{'class': classes.get(n, 'CODE')})
        if n != 'scripts/od05x_isolated_runner.py':
            row.update(chunk_root=str(S), sandbox_source='/chunks/0/' + n)
        rows.append(row)
    save(B / 'upstream-pins.json', pins)
    save(B / 'upstream-adoption.json', dict(reviewed_head='ffb5532d6fee6c379711f2c8d62ad76b6292fdac',
         combined_files=combined, sealed_files_verified=len(sealed), source_files_verified=len(pins),
         nested_instructions=[n for n in pins if n.endswith('AGENTS.md')], seal_sha256=sha(seal),
         original_checkout_integrated=False, original_payload_access=False))
    save(B / 'inputs.json', dict(schema_version='od05x.inputs/v1', file_count=len(rows), files=rows))
    (B / 'NON_MARKET_CANARY').write_text('NON_MARKET_CANARY')
    save(B / 'policy.json', dict(runtime=RT, job='stage_only', outside_canary=str(B / 'NON_MARKET_CANARY'),
         parent_namespaces={n: os.readlink('/proc/self/ns/' + n) for n in ('mnt', 'net', 'pid', 'user')}))
    argv = [RT + '/bin/python', '-B', str(S / 'scripts/od05x_isolated_runner.py'), 'launch',
            '--manifest', str(B / 'inputs.json'), '--manifest-sha256', sha(B / 'inputs.json'),
            '--policy', str(B / 'policy.json'), '--output', str(B / 'staged')]
    start = datetime.now(UTC).isoformat()
    result = subprocess.run(argv, capture_output=True, text=True, timeout=180)
    save(B / 'bootstrap-command.json', dict(argv=argv, start_utc=start,
         end_utc=datetime.now(UTC).isoformat(), exit_code=result.returncode,
         stdout=result.stdout, stderr=result.stderr))
    assert result.returncode == 0, result.stderr
    print(json.dumps(dict(workspace=str(B), files=len(pins), adopted=79, exit_code=0)))


if __name__ == '__main__':
    main()
