import hashlib,json,zipfile,re,platform
from pathlib import Path
from datetime import UTC,datetime
B=Path(__file__).parent;S=B/'staged/repo';RUN='20261121T141821Z';HEAD='840b23f61e5be61ebda3a5948bda5ab300d1c36f';D11=Path('/home/parilrupani/omega-od11-20261120T202901Z/delivery/docs/omegadata_v2/implementation/od11/20261120T202901Z')
def load(p):return json.loads(p.read_bytes())
def sha(raw):return hashlib.sha256(raw).hexdigest()
rp=max((B/'logs').glob('report-*-command.json'),key=lambda p:p.stat().st_mtime);report=load(rp);assert report['exit_code']==0
pkg=B/'delivery-final/docs/omegadata_v2/implementation/od12'/RUN;pkg.mkdir(parents=True);outputs=[]
def copy(p,name):
 raw=p.read_bytes();out=pkg/name;out.parent.mkdir(parents=True,exist_ok=True)
 with out.open('xb') as f:f.write(raw)
 assert out.read_bytes()==raw;outputs.append(name)
def save(name,v):
 out=pkg/name;out.parent.mkdir(parents=True,exist_ok=True)
 with out.open('x') as f:json.dump(v,f,indent=2)
 outputs.append(name)
render=Path(report['argv'][-1])/'final-report'
for p in sorted(render.iterdir()):
 assert p.suffix in ('.md','.json') and p.is_file() and not p.is_symlink();copy(p,p.name)
assert len(outputs)==25
pres=load(B/'preservation-final.json')
for row in pres['combined_delivery']:
 p=S/row['path'];assert sha(p.read_bytes())==row['after_sha256'];copy(p,'source/'+row['path'])
for name in ('implementation.patch','od12-only.patch','patch-replay.json','upstream-adoption.json','upstream-pins.json','runtime-inventory.json','runtime-inventory-final.json','acceptance-freeze.json','negative-first-freeze.json','adversarial-test-freeze.json','temporal-pagination-freeze.json','disclosure-test-freeze.json','final-test-freeze.json','bootstrap-command.json','audit-inventory.json','runtime-platform.json'):
 copy(B/name,'support/'+name)
for name in ('manifest.json','summary.json'):copy(B/'report-inputs-final'/name,'support/report-inputs-final/'+name)
chron=[]
for p in sorted((B/'logs').glob('*.json')):
 copy(p,'support/commands/'+p.name)
 if p.name.endswith('-command.json'):
  record=load(p);out=Path(record['argv'][-1]);assert out.is_relative_to(B)
  for name in ('native-probes.json','launcher-result.json'):
   if (out/name).exists():copy(out/name,'support/jobs/'+out.parent.name+'/'+name)
  test=out/'repo/tests/unit/test_od12_consumer.py';w=record.get('worker_result') or {}
  if w.get('job') in {'consumer','consumercritical','A','diagnostic'} and test.exists():
   copy(test,'support/frozen-tests/'+out.parent.name+'.py');chron.append({'command':p.name,'exit_code':record['exit_code'],'counts':w.get('counts'),'test_sha256':sha(test.read_bytes()),'source_manifest_digest':record['source_manifest_sha256']})
  if (out/'job/coverage.json').exists():copy(out/'job/coverage.json','support/jobs/'+out.parent.name+'/coverage.json')
  if w.get('job')=='consumerperf':
   for leaf in ('openapi-10.json','openapi-100.json','openapi-1000.json'):
    copy(out/'job'/leaf,'support/openapi/'+out.parent.name+'/'+leaf)
save('support/negative-chronology.json',chron)
for name in ('bootstrap.py','run.py','run_final.py','worker.py','format_od12.py','static_ruff.py','prepare_delivery.py','build_dossier.py','run_report.py','seal_delivery.py'):
 copy(B/name,'support/controller/'+name)
# Reuse exactly the sealed owner packet; no new payload/source-policy inspection.
seal=load(D11/'evidence-sha256.json');assert sha((D11/'evidence-sha256.json').read_bytes())=='93520a052fc8e7ae3e15aa261d83011aab3fab83e6da8f60d0b78dcdf50f1c1f'
for name in ('26_consolidated_external_dependencies.json','27_owner_action_package.md','28_first_authentic_validation_plan.md'):
 raw=(D11/name).read_bytes();assert sha(raw)==seal['files'][name]['sha256'];copy(D11/name,'support/od11-owner/'+name)
for row in load(B/'audit-inventory.json')['audit']:copy(S/row['source_path'],'support/audited-source/'+row['source_path'])
application=load(B/'upstream-pins.json')
for row in pres['changes']:application[row['path']]=row['after_sha256']
assert len(application)==3880
for n,h in application.items():assert sha((S/n).read_bytes())==h,n
save('support/final-source-pins.json',application)
save('support/source-identity.json',{'reviewed_head':HEAD,'application_files':len(application),'snapshot_digest':sha(json.dumps(application,sort_keys=True,separators=(',',':')).encode()),'runtime_overrides':{'scripts/od05x_worker_jobs.py':sha((B/'worker.py').read_bytes()),'od05x_inputs/runtime-inventory.json':sha((B/'runtime-inventory-final.json').read_bytes())},'exact_per_command_input_manifests':'commands/*-manifest.json','original_worktree_integrated':False,'prior_evidence_changed':False})
save('support/independent-expected-responses.json',{'classification':'NON_MARKET_STRUCTURAL_CONTROL','independent_literal_fields':{'publication_namespace':'NON_MARKET_TEST','financial_eligible':False,'observation_revision_ids':['revision-0','revision-1','revision-2'],'decimal_values':['0','1.2500',None],'third_value_state':'UNAVAILABLE','future_value_absent':'2.0001','multiple_revision_before':'3.1250','multiple_revision_after':'6.2500'},'immutable_id_assertions':'Actual release/dataset/manifest must equal exact OD10/OD11 fixture identities, not invented constant release IDs','source':'tests/unit/test_od12_consumer.py literal assertions','authentic_financial_validation':False})
for name in outputs[:25]:
 if name.endswith('.md'):
  for target in re.findall(r'\]\(([^)]+)\)',(pkg/name).read_text()):
   if not target.startswith(('http:','https:','#')):assert (pkg/target.split('#')[0]).exists(),(name,target)
evidence={'schema':'od12.evidence-seal/v1','created_utc':datetime.now(UTC).isoformat(),'files':{n:{'bytes':(pkg/n).stat().st_size,'sha256':sha((pkg/n).read_bytes())} for n in sorted(outputs)},'scope':'Approved code and metadata only; no original financial payload'}
(pkg/'evidence-sha256.json').write_text(json.dumps(evidence,indent=2))
for name,pin in evidence['files'].items():
 raw=(pkg/name).read_bytes();assert len(raw)==pin['bytes'] and sha(raw)==pin['sha256']
archive=B/('OmegaData-OD12-'+RUN+'-final.zip')
with zipfile.ZipFile(archive,'x',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
 for name in sorted(outputs)+['evidence-sha256.json']:z.write(pkg/name,arcname='od12/'+RUN+'/'+name)
receipt={'dossier':str(pkg),'files_sealed':len(outputs),'seal_sha256':sha((pkg/'evidence-sha256.json').read_bytes()),'zip':str(archive),'zip_sha256':sha(archive.read_bytes()),'zip_bytes':archive.stat().st_size,'application_source_files':len(application),'combined_delivery_files':79,'relative_report_links_verified':True};(B/'delivery-receipt-final.json').write_text(json.dumps(receipt,indent=2));print(json.dumps(receipt))
