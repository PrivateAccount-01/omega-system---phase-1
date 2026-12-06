"""Verify only the authorized native OD12 sealed receipt; never inspect mixed payloads."""
import hashlib
import json
import os
import stat
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

P = Path('/home/parilrupani/omega-od12-20261121T141821Z')
D = P / 'delivery-final/docs/omegadata_v2/implementation/od12/20261121T141821Z'
S = P / 'staged/repo'
B = Path('/home/parilrupani/omega-od13-20261206T185836Z-r1')
RT = '/home/parilrupani/omega-od02v-37b3vimd/venv312'

def digest(raw):
    return hashlib.sha256(raw).hexdigest()

def read(p):
    info = p.lstat()
    assert stat.S_ISREG(info.st_mode) and info.st_nlink == 1, str(p)
    assert not any(x.lower() in {'gnupg', 'private-keys-v1.d', 'openpgp-revocs.d'} for x in p.parts)
    assert p.suffix.lower() not in {'.key', '.rev', '.pem', '.p12', '.pfx'}
    return p.read_bytes()

def save(name, value):
    p = B / name
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open('x') as f:
        json.dump(value, f, indent=2)

def launch(rows, job, label):
    spec = {'schema_version': 'od05x.inputs/v1', 'file_count':len(rows), 'files':rows}
    save(label+'-inputs.json', spec)
    save(label+'-policy.json', {'runtime':RT, 'job':job, 'outside_canary':str(B/'NON_MARKET_CANARY'),
         'parent_namespaces':{n:os.readlink('/proc/self/ns/'+n) for n in ('mnt','net','pid','user')}})
    argv=[RT+'/bin/python','-B',str(S/'scripts/od05x_isolated_runner.py'),'launch',
          '--manifest',str(B/(label+'-inputs.json')),'--manifest-sha256',digest(read(B/(label+'-inputs.json'))),
          '--policy',str(B/(label+'-policy.json')),'--output',str(B/label)]
    start=datetime.now(UTC).isoformat(); tick=time.monotonic()
    r=subprocess.run(argv,capture_output=True,text=True,timeout=600)
    result=B/label/'job/result.json'
    record={'exact_command':argv,'input_manifest_digest':digest(read(B/(label+'-inputs.json'))),
        'start_utc':start,'end_utc':datetime.now(UTC).isoformat(),'seconds':time.monotonic()-tick,
        'exit_code':r.returncode,'stdout':r.stdout,'stderr':r.stderr,
        'result':json.loads(read(result)) if result.exists() else None}
    save(label+'-command.json',record)
    assert r.returncode == 0, record
    return record

def main():
    B.mkdir(mode=0o700, exist_ok=True)
    assert not any(B.iterdir()), 'Refuse populated workspace'
    raw=read(D/'evidence-sha256.json')
    assert digest(raw)=='3bf1f12e97f699efec635f6037b4ab3208e8dafa1d59af74d06061ad01151dce'
    seal=json.loads(raw)['files']
    # Validate all selected paths before any sealed content reads.
    for n in seal:
        assert not Path(n).is_absolute() and '..' not in Path(n).parts
        assert not any(x.lower() in {'gnupg','private-keys-v1.d','openpgp-revocs.d'} for x in Path(n).parts)
        assert Path(n).suffix.lower() not in {'.key','.rev','.pem','.p12','.pfx'}
    for n,r in seal.items():
        body=read(D/n)
        assert len(body)==r['bytes'] and digest(body)==r['sha256'], n
    pins=json.loads(read(D/'support/final-source-pins.json'))
    receipt=json.loads(read(next((P/'staged').glob('receipt-*.json'))))
    classes={r['path']:r['class'] for r in receipt['files']}
    preservation=json.loads(read(D/'20_preservation_manifest.json'))
    combined=preservation['combined_delivery']
    assert len(combined)==79
    assert preservation['original_checkout_integrated'] is False and preservation['original_payload_access'] is False
    for n in pins:
        assert '..' not in Path(n).parts and not Path(n).is_absolute()
        assert not any(x.lower() in {'artifacts','gnupg','private-keys-v1.d','openpgp-revocs.d'} for x in Path(n).parts)
        assert 'data' not in Path(n).parts or (classes.get(n)=='LOCAL_META' and n.endswith('.manifest.json'))
        assert Path(n).suffix.lower() not in {'.key','.rev','.pem','.p12','.pfx','.csv','.parquet','.zip','.db'}
    # Only this already authorized data-free staged root is enumerated.
    actual={p.relative_to(S).as_posix() for p in S.rglob('*') if not p.is_dir()}
    assert set(pins)<=actual, 'Missing sealed source files'
    # Existing unpinned tool caches are NOT copied, read or mounted. Bind exact
    # receipt entries individually rather than mounting their parent tree.
    rows=[]
    for n,pin in pins.items():
        p=S/n; body=read(p)
        assert digest(body)==pin,n
        rows.append({'path':n,'host':str(p),'device':p.stat().st_dev,'bytes':len(body),'sha256':pin,'class':classes.get(n,'CODE')})
    for r in combined:
        assert pins[r['path']]==r['after_sha256'],r['path']
    save('approved-source-pins.json',pins)
    save('excluded-unpinned-paths.json',sorted(actual-set(pins)))
    (B/'NON_MARKET_CANARY').write_text('NON_MARKET_CANARY')
    pieces=[]
    for offset in range(0,len(rows),1200):
        batch=rows[offset:offset+1200]
        # The boundary needs its trusted launcher in every independently staged batch.
        runner=next(r for r in rows if r['path']=='scripts/od05x_isolated_runner.py')
        if runner not in batch:batch=[runner,*batch]
        label='stage-piece-'+str(offset)
        launch(batch,'stage_only',label)
        pieces.append((batch,B/label/'repo'))
    clean=B/'staged/repo'
    clean.mkdir(parents=True)
    copied=set()
    for batch,root in pieces:
        for row in batch:
            n=row['path']
            if n in copied:continue
            body=read(root/n)
            assert digest(body)==pins[n]
            dest=clean/n;dest.parent.mkdir(parents=True,exist_ok=True)
            with dest.open('xb') as f:f.write(body)
            copied.add(n)
    assert copied==set(pins)
    for row in rows:
        n=row['path'];p=clean/n
        row.update(host=str(p),device=p.stat().st_dev)
        if n!='scripts/od05x_isolated_runner.py':
            row.update(chunk_root=str(clean),sandbox_source='/chunks/0/'+n)
    # Use exact sealed final OD12 worker/runtime metadata overrides, as in its accepted run.
    for row in rows:
        n=row['path']
        if n in {'scripts/od05x_worker_jobs.py','od05x_inputs/runtime-inventory.json'}:
            override=D/('support/controller/worker.py' if n.startswith('scripts/') else 'support/runtime-inventory-final.json')
            body=read(override)
            for key in ('chunk_root','sandbox_source'):row.pop(key,None)
            row.update(host=str(override),device=override.stat().st_dev,bytes=len(body),sha256=digest(body))
    tested=launch(rows,'consumer','baseline-consumer')
    assert tested['result']['counts']=={'passed':57},tested['result']['counts']
    save('clean-baseline-verification.json',{'status':'PASS','source_commit':'ffb5532d6fee6c379711f2c8d62ad76b6292fdac',
        'seal_sha256':digest(raw),'sealed_entries':len(seal),'verified_source_files':len(pins),'combined_files':79,
        'B01':'PASS','B02':'PASS','B03':'PASS','B04':'PASS','B05':'PASS','B06':'PASS','B07':'PASS','B08':'PASS',
        'approved_workspace':str(B/'staged/repo'),'baseline_consumer_passed':57,
        'original_payload_access':False,'OD05XR1_path_used':False,'original_checkout_integrated':False,
        'publication_security_clearance':'BLOCKED_OWNER_ACTION_REQUIRED'})
    print(json.dumps({'gate':'PASS','workspace':str(B),'source_files':len(pins),'sealed_entries':len(seal),'baseline_consumer':57}))

if __name__=='__main__':
    main()
