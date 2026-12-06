"""Verify only the newly owned, data-free delivery and produce an unsigned hash seal."""
import hashlib,json,re,subprocess
from datetime import UTC,datetime
from pathlib import Path
D=Path(__file__).resolve().parent.parent
B=Path('/home/parilrupani/omega-od13-20261206T185836Z-r1')
R=Path('/mnt/e/omega system - phase 1')
C=R/'docs/omegadata_v2/benchmarks'
def load(p):return json.loads(p.read_bytes())
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def save(p,v):
 p.parent.mkdir(parents=True,exist_ok=True)
 with p.open('x') as f:f.write(v if isinstance(v,str) else json.dumps(v,indent=2)+'\n')
start=datetime.now(UTC).isoformat()
required=[p for p in D.iterdir() if p.is_file() and re.match(r'^\d\d_',p.name)]
assert {int(p.name[:2]) for p in required}==set(range(28)) and len(required)==28
for p in required:
 if p.suffix=='.json':load(p)
base=load(D/'03_clean_baseline_verification.json')
assert base['combined_files']==79 and all(base[f'B{i:02}']=='PASS' for i in range(1,9))
assert all(sha(C/n)==v for n,v in load(C/'preregistration-seal.v1.json')['files'].items())
source=load(D/'support/delivery-source-pins.json')
assert len(source)==13 and all(sha(D/'source'/n)==v==sha(B/'development/repo'/n)==sha(B/'patch-replay-before'/n) for n,v in source.items())
assert all(sha(B/'patch-replay-before'/n)==v for n,v in load(B/'approved-source-pins.json').items())
assert load(D/'support/patch-replay.json')['byte_exact']
matrix=load(D/'19_full_engineering_matrix.json')
assert matrix['actual_full_A']['passed']==1684 and matrix['actual_full_A']['failed']==0
assert matrix['unchanged_diagnostic']['failed']==4 and matrix['C_executed']==0
assert load(D/'18_focused_test_results.json')['count']['passed']==66
assert len(load(D/'11_crash_recovery_results.json')['crash_points'])==7
assert all(x['executable_AST_equal'] for x in load(D/'support/final-matrix-equivalence.json'))
gate=load(D/'25_final_gatekeeper.json')
assert gate['OD13_ENGINEERING_OVERALL']=='PASS' and gate['OD13_PRODUCTION_INTEGRATION']=='BLOCKED'
score=load(C/'benchmark_scorecard.json')
assert len(score['benchmarks'])==16 and not score['benchmark_certified']
assert all(not r['acceptance_status'].startswith('PASS') for r in score['benchmarks'])
for p in required:
 if p.suffix=='.md':
  for dest in re.findall(r'\]\(([^)]+)\)',p.read_text()):
   if not dest.startswith(('http:','https:','#')):assert (p.parent/dest.split('#')[0]).exists(),(p.name,dest)
assert not any(p.suffix.lower() in {'.key','.rev','.pem','.pfx','.p12','.gpg','.asc','.kbx'} for p in D.rglob('*') if p.is_file())
head=subprocess.check_output(['git','rev-parse','HEAD'],cwd=R,text=True).strip()
assert head=='5e5059f7ea68c0902d13bb5ed777b47ef84339ad'
checks={
'T01':'test_task_digest_independent_literal_serialization','T02':'test_schedule_idempotent_restart_and_operation_conflict','T03':'test_semantic_revisions_change_identity','T04':'test_explicit_calendar_holiday_special_timezone','T05':'test_unknown_and_later_calendar_correction','T06':'test_all_pending_source_permissions_remain_blocked','T07':'test_hard_denial_not_retried','T08':'test_invalid_graph_refused','T09':'test_dependency_output_digest_schema_future_and_status','T10':'test_concurrent_claim_single_winner','T11':'test_expired_lease_stale_worker_fenced_at_commit_and_ack','T12':'test_expired_lease_stale_worker_fenced_at_commit_and_ack','T13':'test_bounded_retry_survives_restart_preserves_failed_attempts','T14':'test_retry_deadline_and_policy_identity','T15':'test_bounded_retry_survives_restart_preserves_failed_attempts','T16':'11_crash_recovery_results.json','T17':'test_postcommit_recovery_never_reinvokes_executor','T18':'test_backfill_every_session_counted_and_restart','T19':'test_semantic_revisions_change_identity; test_unknown_and_later_calendar_correction','T20':'test_local_alert_dedup_review_no_webhook','T21':'test_local_alert_dedup_review_no_webhook','T22':'test_resource_backpressure_worker_and_output_limits; test_batch_budget_refuses_before_any_schedule','T23':'test_exact_od10_commit_reference_verified; test_canonical_scheduled_commit_checks_actual_knowledge_and_validity','T24':'test_no_automatic_operational_construction_and_publication','T25':'test_no_automatic_operational_construction_and_publication','T26':'57 consumer regression tests; OD12 source hashes unchanged','T27':'support/hygiene-expanded-selftest.json; support/hygiene-head.txt','T28':'03_clean_baseline_verification.json; native containment before every run','T29':'test_no_automatic_operational_construction_and_publication','T30':'19_full_engineering_matrix.json'}
save(D/'support/test-requirement-map.json',{'scope':'Anonymous controls; no authentic financial acceptance','requirements':checks,'focused_test_file':'source/tests/unit/test_od13_orchestration.py'})
perf=load(D/'20_performance_results.json')['final_structural']
large=[r for r in perf['scheduler'] if r['tasks_planned']==10000]
save(D/'support/performance-summary.json',{'scope':'STRUCTURAL_ONLY','task_queue_sizes':[100,1000,10000],'record_sizes':sorted({r['records'] for r in perf['records']}),'repetitions':3,'ten_thousand_task_planning_rate_range':[min(r['planning_tasks_per_second'] for r in large),max(r['planning_tasks_per_second'] for r in large)],'peak_memory_KiB':perf['peak_memory_KiB'],'physical_bytes':perf['total_physical_bytes'],'total_structural_sweep_seconds':perf['total_seconds'],'all_ten_thousand_tasks_processed':False,'authentic_B13_B14':'BLOCKED'})
save(D/'support/evidence-assembly-notes.md','''# Assembly notes

The first dossier assembly copied redundant authorized LOCAL_META manifests from a crash worker staged tree. It was interrupted using SIGINT on only the identified assembly helper; partial metadata copies are retained. Resumption verified existing bytes and copied only top-level crash command/policy receipts. No test or implementation result was altered.

The filename-only checker was strengthened after copying the prior incident record. Its 25 harmless structural controls pass; existing 19-control results remain historical. No suspect file contents were read.

The host hardware helper failed JSON serialization; its empty output is retained as failed evidence. A primitive-value replacement records actual CPU topology and explicitly identifies previously observed RAM/storage details. WSL resource failures arose again under host commit exhaustion; the four-GiB VM cap does not prevent other Windows applications exhausting host commit. The guarded launcher refuses insufficient headroom; no guarantee of future host availability is claimed.

This seal is an unsigned SHA256 integrity manifest, not a production GnuPG signature or independent human acceptance.
''')
receipt={'start_utc':start,'end_utc':datetime.now(UTC).isoformat(),'required_documents':28,'source_files':13,'approved_before_state_files':3880,'source_byte_equality':True,'unchanged_frozen_benchmark_hashes':10,'relative_links_valid':True,'no_secret_format_files_in_delivery':True,'HEAD_unchanged':head,'seal_kind':'UNSIGNED_SHA256_NO_KEY_USAGE','financial_certification':False,'production_integration':False}
save(D/'support/delivery-verification.json',receipt)
files={p.relative_to(D).as_posix():sha(p) for p in sorted(D.rglob('*')) if p.is_file() and p.name!='evidence-sha256.json'}
seal={'schema_version':'od13.evidence-seal/v1','created_utc':datetime.now(UTC).isoformat(),'kind':'UNSIGNED_SHA256','files':files,'external_benchmark_files':{p.relative_to(C).as_posix():sha(p) for p in sorted(C.rglob('*')) if p.is_file()}}
save(D/'evidence-sha256.json',seal)
assert all(sha(D/n)==v for n,v in load(D/'evidence-sha256.json')['files'].items())
assert all(sha(C/n)==v for n,v in seal['external_benchmark_files'].items())
print(json.dumps({'status':'VERIFIED_AND_SEALED','files':len(files),'bytes':sum((D/n).stat().st_size for n in files),'seal_sha256':sha(D/'evidence-sha256.json'),'engineering':'PASS','security_financial_production':'BLOCKED'}))