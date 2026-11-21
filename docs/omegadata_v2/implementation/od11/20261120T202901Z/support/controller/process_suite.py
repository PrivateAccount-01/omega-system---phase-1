import importlib.util,json,hashlib,os,signal,time,traceback
from pathlib import Path
from datetime import datetime,UTC
B=Path(__file__).parent
spec=importlib.util.spec_from_file_location('launcher',B/'staged/repo/scripts/od11_isolated_jobs.py');mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
commands=sorted((B/'logs').glob('stage_only-*-command.json'),key=lambda p:p.stat().st_mtime)
r=json.loads(commands[-1].read_bytes());assert r['exit_code']==0
T=Path(r['argv'][-1])/'launcher-result.json';H=hashlib.sha256(T.read_bytes()).hexdigest();P=Path(r['argv'][r['argv'].index('--policy')+1])
O=B/('process-experiments-'+datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ'));O.mkdir();records=[]
def save(p,v):p.write_text(json.dumps(v,indent=2))
def launch(root,name,role):
 out=root/name;p,record=mod.start_worker(T,H,P,out,root/'shared',O,role);record['start_utc']=datetime.now(UTC).isoformat();return p,record,out

def finish(job,kill=False):
 p,r,out=job
 if kill:os.killpg(p.pid,signal.SIGKILL)
 stdout,stderr=p.communicate(timeout=60);r.update(exit_code=p.returncode,stdout=stdout,stderr=stderr,end_utc=datetime.now(UTC).isoformat())
 f=out/'job/result.json';r['result']=json.loads(f.read_bytes()) if f.exists() else None
 probes=out/'native-probes.json';r['native_probes']=json.loads(probes.read_bytes()) if probes.exists() else None
 records.append(r);save(out.parent/(out.name+'-completion.json'),r)
 if not kill and (p.returncode!=0 or r['result'] is None):raise RuntimeError(str(out)+': '+stderr[-1500:])
 return r

def waitpaths(paths,jobs):
 deadline=time.monotonic()+40
 while not all(p.exists() for p in paths):
  for j in jobs:
   if j[0].poll() is not None:finish(j);raise RuntimeError('WORKER_EXITED_BEFORE_BARRIER')
  if time.monotonic()>deadline:
   for j in jobs:
    if j[0].poll() is None:finish(j,kill=True)
   raise TimeoutError(str(paths))
  time.sleep(.02)
def root(name,scenario=None):
 p=O/name;p.mkdir();(p/'shared').mkdir();(p/'shared/NON_MARKET_SHARED.json').write_text('{"class":"OD11_NON_MARKET_SHARED/v1"}');finish(launch(p,'initial',{'mode':'initial','scenario':scenario}));return p
try:
 for phase in ['before_candidate_verification','after_candidate_verification','after_manifest_installation','before_catalog_transaction','during_catalog_transaction','after_catalog_commit_before_acknowledgement']:
  p=root(phase);attempt=launch(p,'attempt',{'mode':'attempt','phase':phase});waitpaths([p/'shared/reached.json'],[attempt])
  reader=finish(launch(p,'reader',{'mode':'reader'}))
  assert bool(reader['result']['new_visible'])==(phase=='after_catalog_commit_before_acknowledgement')
  finish(attempt,kill=True);recovery=finish(launch(p,'recovery',{'mode':'recover'}));assert recovery['result']['old_preserved']
  print('KILL_RECOVER_PASS',phase,flush=True)
 for name,same_op in [('identical',True),('competing_successor',False)]:
  p=root(name);a=launch(p,'writer-a',{'mode':'race','name':'a','operation':'successor'})
  b=launch(p,'writer-b',{'mode':'race','name':'b','operation':'successor' if same_op else 'other'})
  waitpaths([p/'shared/ready-a.json',p/'shared/ready-b.json'],[a,b]);(p/'shared/go.json').write_text('{}')
  ar=finish(a)['result'];br=finish(b)['result'];outcomes=sorted([ar['outcome'],br['outcome']])
  assert outcomes==(['PROMOTED','PROMOTED'] if same_op else ['PROMOTED','REFUSED'])
  if same_op:assert ar['release']==br['release']
  print('PROCESS_RACE_PASS',name,flush=True)
 for name,scenario,extra_a,extra_b,expected in [
  ('distinct_successors',None,{}, {'alternate':True,'operation':'other'}, ['PROMOTED','REFUSED']),
  ('changed_operation',None,{}, {'alternate':True}, ['PROMOTED','REFUSED']),
  ('revocation','revocation',{'action':'renew'}, {'action':'revoke'}, ['REFUSED','REVOKED']),
  ('rollback','rollback',{'alternate':True}, {'action':'rollback'}, ['PROMOTED_OR_ROLLED_BACK','REFUSED'])]:
  p=root(name,scenario)
  a=launch(p,'writer-a',{'mode':'race','name':'a','operation':'successor-race',**extra_a})
  b=launch(p,'writer-b',{'mode':'race','name':'b','operation':'successor-race',**extra_b})
  waitpaths([p/'shared/ready-a.json',p/'shared/ready-b.json'],[a,b]);(p/'shared/go.json').write_text('{}')
  ar=finish(a)['result'];br=finish(b)['result'];outcomes=sorted([ar['outcome'],br['outcome']])
  if scenario=='rollback':assert outcomes in (['PROMOTED','REFUSED'],['REFUSED','ROLLED_BACK']),outcomes
  else:assert outcomes==expected,(name,outcomes,ar,br)
  print('PROCESS_RACE_PASS',name,flush=True)
 save(O/'summary.json',{'status':'PASS','records':records,'killed_phases':6,'races':6,'certification':'PROCESS_TERMINATION_NOT_HARDWARE_POWER_LOSS','financial_observations':0})
except BaseException:
 save(O/'summary.json',{'status':'FAIL','records':records,'traceback':traceback.format_exc()});raise