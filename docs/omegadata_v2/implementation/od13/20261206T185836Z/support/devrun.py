"""Exact verified-source development staging and bounded isolated jobs."""
import hashlib
import json
import os
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

B=Path('/home/parilrupani/omega-od13-20261206T185836Z-r1')
S=B/'development/repo'
BEFORE=B/'staged/repo'
D=Path(__file__).resolve().parent.parent
PRIOR=Path('/home/parilrupani/omega-od12-20261121T141821Z/delivery-final/docs/omegadata_v2/implementation/od12/20261121T141821Z')
RT='/home/parilrupani/omega-od02v-37b3vimd/venv312'
def sha(raw):return hashlib.sha256(raw).hexdigest()
def save(p,v):
    p.parent.mkdir(parents=True,exist_ok=True)
    with p.open('x') as f:json.dump(v,f,indent=2)

def prepare():
    gate=json.loads((B/'clean-baseline-verification.json').read_bytes());assert gate['status']=='PASS'
    pins=json.loads((B/'approved-source-pins.json').read_bytes())
    if not S.exists():
        S.mkdir(parents=True)
        for n,pin in pins.items():
            raw=(BEFORE/n).read_bytes();assert sha(raw)==pin,n
            p=S/n;p.parent.mkdir(parents=True,exist_ok=True)
            with p.open('xb') as f:f.write(raw)
    own={p.relative_to(D/'source').as_posix():p for p in (D/'source').rglob('*.py')}
    for n,pin in pins.items():
        assert n not in own,'No original source modification authorized in initial implementation'
        assert sha((S/n).read_bytes())==pin,n
    for n,p in own.items():
        assert n.startswith(('src/omegadata/orchestration/','tests/unit/test_od13_','scripts/od13_'))
        dest=S/n;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(p.read_bytes())
    return pins,own

def main():
    pins,own=prepare()
    previous_inventory=json.loads((PRIOR/'support/runtime-inventory-final.json').read_bytes())
    for prior in sorted((B/'logs').glob('od13-*-command.json')) if (B/'logs').exists() else []:
        record=json.loads(prior.read_bytes())
        result=record.get('result') or {}
        for node in result.get('collected',[]):
            assert node.startswith('tests/unit/test_od13_orchestration.py::')
            previous_inventory[node]='A'
    for job in sys.argv[1:]:
        tag=job+'-'+uuid.uuid4().hex[:8]
        out=B/'runs'/tag;out.parent.mkdir(exist_ok=True)
        inventory=B/'logs'/(tag+'-inventory.json');save(inventory,previous_inventory)
        original=json.loads((B/'baseline-consumer-inputs.json').read_bytes())
        classes={r['path']:r['class'] for r in original['files']}
        selection={n:(S/n,classes[n]) for n in pins}
        selection.update({n:(S/n,'CODE') for n in own})
        selection['scripts/od05x_worker_jobs.py']=(D/'support/worker.py','CODE')
        selection['scripts/od13_upstream_worker.py']=(PRIOR/'support/controller/worker.py','CODE')
        selection['od05x_inputs/runtime-inventory.json']=(inventory,'STATIC_CONFIG')
        rows=[]
        # Development root contains ONLY pinned upstream and explicitly owned OD13 source.
        actual={p.relative_to(S).as_posix() for p in S.rglob('*') if not p.is_dir()}
        assert actual==set(pins)|set(own),'Unreviewed development path'
        for n,(p,kind) in selection.items():
            assert not p.is_symlink() and p.stat().st_nlink==1
            raw=p.read_bytes();row=dict(path=n,host=str(p),device=p.stat().st_dev,sha256=sha(raw),bytes=len(raw),**{'class':kind})
            if p==S/n and n!='scripts/od05x_isolated_runner.py':row.update(chunk_root=str(S),sandbox_source='/chunks/0/'+n)
            rows.append(row)
        manifest=B/'logs'/(tag+'-manifest.json');policy=B/'logs'/(tag+'-policy.json')
        save(manifest,dict(schema_version='od05x.inputs/v1',file_count=len(rows),files=rows))
        save(policy,dict(runtime=RT,job=job,outside_canary=str(B/'NON_MARKET_CANARY'),parent_namespaces={n:os.readlink('/proc/self/ns/'+n) for n in ('mnt','net','pid','user')}))
        argv=[RT+'/bin/python','-B',str(S/'scripts/od05x_isolated_runner.py'),'launch','--manifest',str(manifest),'--manifest-sha256',sha(manifest.read_bytes()),'--policy',str(policy),'--output',str(out)]
        start=datetime.now(UTC).isoformat();tick=time.monotonic()
        r=subprocess.run(argv,capture_output=True,text=True,timeout=900)
        result=out/'job/result.json';data=json.loads(result.read_bytes()) if result.exists() else None
        record=dict(exact_command=argv,input_manifest_digest=sha(manifest.read_bytes()),runtime=RT,platform=os.uname(),start_utc=start,end_utc=datetime.now(UTC).isoformat(),seconds=time.monotonic()-tick,exit_code=r.returncode,result=data,stdout=r.stdout,stderr=r.stderr,not_run='C:4 realdata tests',evidence_reference=str(out))
        save(B/'logs'/(tag+'-command.json'),record)
        print(json.dumps(dict(job=job,tag=tag,exit_code=r.returncode,counts=data.get('counts') if data else None,tail=data.get('stdout_stderr','')[-12000:] if data and r.returncode else r.stderr[-2000:])),flush=True)

if __name__=='__main__':main()
