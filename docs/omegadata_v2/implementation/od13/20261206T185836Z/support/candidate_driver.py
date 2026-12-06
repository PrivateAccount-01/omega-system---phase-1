"""Read-only, hash-reviewed tool overlay inside the unchanged native boundary."""
import hashlib
import json
import os
import subprocess
import time
from datetime import UTC,datetime
from pathlib import Path

B=Path('/home/parilrupani/omega-od13-20261206T185836Z-r1')
tag=datetime.now(UTC).strftime('%Y%m%dT%H%M%S%fZ')
target=B/'candidate-tools'
files={}
for p in target.rglob('*'):
    if p.is_dir():continue
    assert not p.is_symlink() and p.stat().st_nlink==1
    assert not any(x.lower() in {'gnupg','private-keys-v1.d','openpgp-revocs.d'} for x in p.parts)
    assert p.suffix.lower() not in {'.key','.rev','.pem','.p12','.pfx'}
    h=hashlib.sha256()
    with p.open('rb') as f:
        while chunk:=f.read(65536):h.update(chunk)
    files[p.relative_to(target).as_posix()]={'sha256':h.hexdigest(),'bytes':p.stat().st_size}
tool_manifest=B/('candidate-tool-pins-'+tag+'.json')
with tool_manifest.open('x') as f:json.dump(files,f,indent=2)
commands=sorted((B/'logs').glob('od13-*-command.json'),key=lambda p:p.stat().st_mtime_ns)
selected=next(json.loads(p.read_bytes()) for p in reversed(commands) if json.loads(p.read_bytes())['exit_code']==0)
template=json.loads((Path(selected['evidence_reference'])/'launcher-result.json').read_bytes())
args=list(template['argv']);index=args.index('/policy/config.json');policy=json.loads(Path(args[index-1]).read_bytes())
policy['job']='od13candidate'
out=B/('candidate-comparison-'+tag);out.mkdir();pp=B/('candidate-policy-'+tag+'.json')
with pp.open('x') as f:json.dump(policy,f,indent=2)
args[index-1]=str(pp);index=args.index('--bind');assert args[index+2]=='/work';args[index+1]=str(out)
index=args.index('--remount-ro');args[index:index]=['--ro-bind',str(target),'/tools']
index=args.index('--chdir');args[index:index]=['--setenv','PYTHONPATH','/tools','--setenv','OPENBLAS_NUM_THREADS','2','--setenv','OMP_NUM_THREADS','2','--setenv','MKL_NUM_THREADS','2']
start=datetime.now(UTC).isoformat();tick=time.monotonic();result=subprocess.run(args,capture_output=True,text=True,timeout=300)
path=out/'job/result.json'
record={'exact_command':args,'start_utc':start,'end_utc':datetime.now(UTC).isoformat(),'seconds':time.monotonic()-tick,'exit_code':result.returncode,'stdout':result.stdout,'stderr':result.stderr,'tool_manifest_digest':hashlib.sha256(tool_manifest.read_bytes()).hexdigest(),'policy_digest':hashlib.sha256(pp.read_bytes()).hexdigest(),'source_input_manifest_digest':selected['input_manifest_digest'],'isolation_weakened':False,'original_mounts_added':False,'result':json.loads(path.read_bytes()) if path.exists() else None}
with (B/('candidate-command-'+tag+'.json')).open('x') as f:json.dump(record,f,indent=2)
print(json.dumps({k:v for k,v in record.items() if k not in {'exact_command','result'}}))
assert result.returncode==0
