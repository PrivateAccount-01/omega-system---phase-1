"""Lint owned files with full-project import discovery, all upstream files read-only."""
import json
import subprocess
from datetime import UTC,datetime
from pathlib import Path

B=Path('/home/parilrupani/omega-od13-20261206T185836Z-r1')
D=Path(__file__).resolve().parent.parent
RT='/home/parilrupani/omega-od02v-37b3vimd/venv312'
base=['/usr/bin/bwrap','--unshare-all','--die-with-parent','--new-session','--cap-drop','ALL','--clearenv','--ro-bind','/usr','/usr','--symlink','usr/lib','/lib','--symlink','usr/lib64','/lib64','--ro-bind',RT,RT,'--proc','/proc','--dev','/dev','--tmpfs','/tmp','--ro-bind',str(B/'development/repo'),'/repo','--chdir','/repo']
owned=[]
for p in (D/'source').rglob('*.py'):
    n=p.relative_to(D/'source').as_posix();owned.append(n)
    base+=['--bind',str(p),'/repo/'+n]
start=datetime.now(UTC).isoformat()
formatted=subprocess.run(base+[RT+'/bin/ruff','format','--no-cache',*owned],capture_output=True,text=True,timeout=60)
assert formatted.returncode==0,formatted.stderr
argv=base+[RT+'/bin/ruff','check','--no-cache','--fix',*owned]
r=subprocess.run(argv,capture_output=True,text=True,timeout=60)
record={'exact_command':argv,'start_utc':start,'end_utc':datetime.now(UTC).isoformat(),'exit_code':r.returncode,'stdout':r.stdout,'stderr':r.stderr,'scope':'Only owned files writable, full approved source context read-only','original_checkout_modified':False}
with (B/'logs'/('ruff-overlay-'+datetime.now(UTC).strftime('%H%M%S%f')+'.json')).open('x') as f:json.dump(record,f,indent=2)
print(json.dumps({'exit_code':r.returncode,'stdout':r.stdout,'stderr':r.stderr}))
