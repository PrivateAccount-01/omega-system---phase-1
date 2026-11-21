import hashlib,json,os,subprocess,time
from pathlib import Path
from datetime import UTC,datetime
B=Path(__file__).parent;P=Path('/home/parilrupani/omega-od10-20261120T184851Z');S=P/'staged/repo';D=P/'delivery/docs/omegadata_v2/implementation/od10/20261120T184851Z'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def save(n,v):
 if (B/n).exists():
  assert json.loads((B/n).read_bytes())==v;return
 with (B/n).open('x') as f:json.dump(v,f,indent=2)
seal=D/'evidence-sha256.json';assert sha(seal)=='a9fa0dc9e23408961249aa0eacc874c18814a0286c8574f52dbcdb47c70f1509'
sealed=json.loads(seal.read_bytes())['files']
for n,r in sealed.items():
 p=D/n;assert not p.is_symlink() and p.stat().st_nlink==1 and p.stat().st_size==r['bytes'] and sha(p)==r['sha256'],n
pres=json.loads((D/'23_preservation_manifest.json').read_bytes());assert len(pres['combined_delivery'])==60
base=Path('/home/parilrupani/omega-od05xr1-r1-afb1e01c18/output/repo')
for r in pres['combined_delivery']:
 assert sha(S/r['path'])==r['after_sha256']
 if r['before_sha256'] is None:assert not (base/r['path']).exists()
 else:assert sha(base/r['path'])==r['before_sha256']
pins=json.loads((D/'support/final-source-pins.json').read_bytes());assert len(pins)==3861
receipt=json.loads(next((P/'staged').glob('receipt-*.json')).read_bytes());classes={r['path']:r['class'] for r in receipt['files']}
rows=[]
for n,h in pins.items():
 p=S/n;st=p.lstat();assert not p.is_symlink() and st.st_nlink==1 and sha(p)==h
 row={'path':n,'class':classes.get(n,'CODE'),'host':str(p),'device':st.st_dev,'sha256':h,'bytes':st.st_size,'chunk_root':str(S),'sandbox_source':'/chunks/0/'+n}
 if n=='scripts/od05x_isolated_runner.py':row.pop('chunk_root');row.pop('sandbox_source')
 rows.append(row)
save('upstream-pins.json',pins);save('upstream-adoption.json',{'reviewed_head':'5ffa115bc976f462a1a9b3dadae135af55887eb0','branch':'feature/od01-source-rights','seal_sha256':sha(seal),'sealed_files_verified':len(sealed),'combined_files':pres['combined_delivery'],'snapshot_files':len(pins),'nested_instructions':[n for n in pins if n.endswith('AGENTS.md')],'original_checkout_accessed':False,'patch_sha256':sha(D/'support/implementation.patch')})
save('inputs.json',{'schema_version':'od05x.inputs/v1','file_count':len(rows),'files':rows})
(B/'NON_MARKET_CANARY').write_text('NON_MARKET_CANARY')
rt='/home/parilrupani/omega-od02v-37b3vimd/venv312'
save('policy.json',{'runtime':rt,'job':'stage_only','outside_canary':str(B/'NON_MARKET_CANARY'),'parent_namespaces':{n:os.readlink('/proc/self/ns/'+n) for n in ('mnt','net','pid','user')}})
argv=[rt+'/bin/python','-B',str(S/'scripts/od05x_isolated_runner.py'),'launch','--manifest',str(B/'inputs.json'),'--manifest-sha256',sha(B/'inputs.json'),'--policy',str(B/'policy.json'),'--output',str(B/'staged')]
start=datetime.now(UTC).isoformat();tick=time.monotonic();r=subprocess.run(argv,capture_output=True,text=True,timeout=180)
save('bootstrap-command.json',{'argv':argv,'start_utc':start,'end_utc':datetime.now(UTC).isoformat(),'seconds':time.monotonic()-tick,'exit_code':r.returncode,'stdout':r.stdout,'stderr':r.stderr});assert r.returncode==0,r.stderr
print(json.dumps({'workspace':str(B),'adopted':60,'files':len(rows),'exit':r.returncode}))