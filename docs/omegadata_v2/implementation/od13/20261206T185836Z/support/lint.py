"""Static-only Ruff in a data-free mount; no application execution or original mounts."""
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

B=Path('/home/parilrupani/omega-od13-20261206T185836Z-r1')
D=Path(__file__).resolve().parent.parent
RT='/home/parilrupani/omega-od02v-37b3vimd/venv312'
fix='--fix' in sys.argv
full='--full' in sys.argv
assert not (full and fix)
base=['/usr/bin/bwrap','--unshare-all','--die-with-parent','--new-session','--cap-drop','ALL','--clearenv','--ro-bind','/usr','/usr','--symlink','usr/lib','/lib','--symlink','usr/lib64','/lib64','--ro-bind',RT,RT,'--proc','/proc','--dev','/dev','--tmpfs','/tmp','--bind' if fix else '--ro-bind',str(B/'development/repo' if full else D/'source'),'/repo','--ro-bind',str(B/'staged/repo/pyproject.toml'),'/repo/pyproject.toml','--chdir','/repo']
commands=[]
if fix:commands.append([RT+'/bin/ruff','format','--no-cache','.'])
commands.append([RT+'/bin/ruff','check','--no-cache',*(['--fix'] if fix else []),*(['src/omegadata','scripts','tests'] if full else ['.'])])
for command in commands:
    start=datetime.now(UTC).isoformat();r=subprocess.run(base+command,capture_output=True,text=True,timeout=60)
    p=B/'logs'/('ruff-'+datetime.now(UTC).strftime('%H%M%S%f')+'.json')
    p.write_text(json.dumps({'exact_command':base+command,'start_utc':start,'end_utc':datetime.now(UTC).isoformat(),'exit_code':r.returncode,'stdout':r.stdout,'stderr':r.stderr,'scope':'static-only owned OD13 source','application_execution':False},indent=2))
    print(json.dumps({'exit_code':r.returncode,'stdout':r.stdout,'stderr':r.stderr}))
