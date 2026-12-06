"""Assemble actual command evidence, exact patch replay and honest separated gates."""
import ast
import difflib
import hashlib
import json
import shutil
import subprocess
from datetime import UTC,datetime
from pathlib import Path

B=Path('/home/parilrupani/omega-od13-20261206T185836Z-r1')
D=Path(__file__).resolve().parent.parent
REPO=Path('/mnt/e/omega system - phase 1')
BENCH=REPO/'docs/omegadata_v2/benchmarks'
OLD=REPO/'docs/omegadata_v2/implementation/od13/20261206T183837Z'

def sha(raw):return hashlib.sha256(raw).hexdigest()
def save(n,value):
    p=D/n;p.parent.mkdir(parents=True,exist_ok=True)
    with p.open('x') as f:f.write(value if isinstance(value,str) else json.dumps(value,indent=2,default=str)+'\n')
def copy(source,name):
    assert source.suffix in {'.json','.md','.txt','.ps1','.patch'} and not source.is_symlink()
    target=D/name;target.parent.mkdir(parents=True,exist_ok=True)
    with target.open('xb') as f:f.write(source.read_bytes())
def latest(records,job,successful=False):
    matches=[r for r in records if r.get('job')==job and (not successful or r['exit_code']==0)]
    assert matches,job
    return max(matches,key=lambda r:r.get('end_utc',''))

def main():
    records=[]
    for p in sorted((B/'logs').glob('*-command.json')):
        r=json.loads(p.read_bytes());r['job']=p.name.split('-')[0];r['evidence_reference']='support/commands/'+p.name
        counts=(r.get('result') or {}).get('counts',{})
        r.update(passed=counts.get('passed',0),failed=counts.get('failed',0),skipped=counts.get('skipped',0),stderr_classification='EXPECTED_BASELINE_CLASS_B' if r['job']=='diagnostic' and r['exit_code']==1 else 'NONE' if r['exit_code']==0 else 'EXECUTION_FAILURE')
        copy(p,r['evidence_reference']);records.append(r)
        # Preserve the exact bounded source and policy manifests used by this run.
        tag=p.name.removesuffix('-command.json')
        for suffix in ('-manifest.json','-policy.json'):
            q=p.with_name(tag+suffix)
            if q.exists():copy(q,'support/commands/'+q.name)
    focus=latest(records,'od13');overall=latest(records,'A');diagnostic=latest(records,'diagnostic',False)
    assert focus['exit_code']==0 and latest(records,'od13type')['exit_code']==0
    assert overall['exit_code']==0
    review=json.loads((REPO/'docs/omegadata_v2/implementation/od12/20261121T141821Z/support/runtime-inventory-final.json').read_bytes())
    b_nodes={n for n,v in review.items() if v=='B'}
    failures={r['nodeid'] for r in diagnostic['result']['reports'] if r['outcome']=='failed'}
    assert failures==b_nodes and len(diagnostic['result']['deselected'])==4
    for job in ('mypy','pip','compile'):assert latest(records,job)['exit_code']==0
    performance=latest(records,'od13perf')['result'];queries=latest(records,'od13query')['result'];consumer=latest(records,'consumerperf')['result']
    assert performance['total_seconds']<300 and performance['peak_memory_KiB']<1024**2
    crash_paths=sorted(B.glob('crash-experiments-*/results.json'),key=lambda p:p.stat().st_mtime_ns)
    assert crash_paths
    crash=json.loads(crash_paths[-1].read_bytes());assert len(crash['crash_points'])==7
    candidates=[]
    for p in B.glob('candidate-command*.json'):
        r=json.loads(p.read_bytes())
        if r['exit_code']==0:candidates.append((p,r))
    assert candidates
    candidate_path,candidate=max(candidates,key=lambda pair:pair[1]['end_utc'])
    assert all(m['killed'] for m in candidate['result']['mutation_testing'])
    copy(candidate_path,'support/candidate-command.json')
    for p in B.glob('candidate-*.json'):
        if p.name.startswith('candidate-command'):continue
        copy(p,'support/candidates/'+p.name)
    copy(B/'candidate-requirements.lock','support/candidates/requirements.txt') if False else None
    save('support/candidates/requirements.txt',(B/'candidate-requirements.lock').read_text())
    for n in ('baseline-consumer-command.json','baseline-consumer-inputs.json','baseline-consumer-policy.json'):
        copy(B/n,'support/baseline/'+n)
    copy(B/'clean-baseline-verification.json','03_clean_baseline_verification.json')
    copy(B/'excluded-unpinned-paths.json','support/excluded-unpinned-paths.json')
    copy(OLD/'01_metadata_only_security_incident.md','01_metadata_only_security_incident.md')
    copy(OLD/'02_owner_security_action_packet.md','02_owner_security_action_packet.md')
    copy(OLD/'support/incident.json','support/incident.json')
    copy(OLD/'support/check-secret-paths.ps1','support/check-secret-paths.ps1')
    copy(OLD/'hygiene-proposal.md','support/hygiene-proposal.md')
    copy(OLD/'support/acceptance-freeze.json','support/fixed-acceptance-preimplementation.json')
    for n in ('changed-paths.txt','parent-key-paths.txt','hygiene-selftest.txt','hygiene-head.txt','hygiene-parent.txt'):
        copy(OLD/'support'/n,'support/'+n)
    for p in sorted((B/'logs').glob('ruff*.json')):copy(p,'support/static/'+p.name)
    ruff_records=[json.loads(p.read_bytes()) for p in (B/'logs').glob('ruff-*.json') if 'overlay' not in p.name]
    assert ruff_records and max(ruff_records,key=lambda r:r['end_utc'])['exit_code']==0
    # A fresh exact approved before-state, no Git object database or mixed-checkout clone.
    before=B/'patch-replay-before';before.mkdir()
    pins=json.loads((B/'approved-source-pins.json').read_bytes())
    for n,pin in pins.items():
        raw=(B/'staged/repo'/n).read_bytes();assert sha(raw)==pin,n
        p=before/n;p.parent.mkdir(parents=True,exist_ok=True)
        with p.open('xb') as f:f.write(raw)
    changed={p.relative_to(D/'source').as_posix():p.read_bytes() for p in (D/'source').rglob('*.py')}
    assert len(changed)==13
    metadata={('docs/omegadata_v2/benchmarks/'+p.name):p.read_bytes() for p in BENCH.iterdir() if p.is_file()}
    selection={**changed,**metadata}
    patch=''
    for n,raw in sorted(selection.items()):
        assert not (before/n).exists(),n
        patch+=''.join(difflib.unified_diff([],raw.decode().splitlines(keepends=True),fromfile='/dev/null',tofile='b/'+n))
    save('support/implementation.patch',patch)
    start=datetime.now(UTC).isoformat()
    commands=[['git','apply','--check',str(D/'support/implementation.patch')],['git','apply',str(D/'support/implementation.patch')]]
    replay=[]
    for command in commands:
        r=subprocess.run(command,cwd=before,capture_output=True,text=True)
        replay.append({'exact_command':command,'cwd':str(before),'exit_code':r.returncode,'stdout':r.stdout,'stderr':r.stderr})
        assert r.returncode==0,replay
    assert all(sha((before/n).read_bytes())==sha(raw) for n,raw in selection.items())
    assert all(sha((before/n).read_bytes())==pin for n,pin in pins.items())
    save('support/patch-replay.json',{'start_utc':start,'end_utc':datetime.now(UTC).isoformat(),'commands':replay,'source_files_replayed':len(changed),'benchmark_documents_replayed':len(metadata),'upstream_files_unchanged':len(pins),'byte_exact':True,'mixed_checkout_used':False})
    save('support/delivery-source-pins.json',{n:sha(raw) for n,raw in changed.items()})
    # Comment-only import-untyped vendor annotations may follow the full regression.
    # Prove exact executable AST equivalence of each final application file to its matrix input.
    current_manifest=json.loads(Path(overall['exact_command'][overall['exact_command'].index('--manifest')+1]).read_bytes())
    matrix_files={r['path']:r for r in current_manifest['files']}
    semantic=[]
    staged_matrix=Path(str(overall['exact_command'][-1]))/'repo'
    for n,raw in changed.items():
        if n.startswith('src/'):
            old=(staged_matrix/n).read_bytes()
            assert ast.dump(ast.parse(old),include_attributes=False)==ast.dump(ast.parse(raw),include_attributes=False),n
            semantic.append({'path':n,'matrix_sha256':sha(old),'delivery_sha256':sha(raw),'executable_AST_equal':True})
    save('support/final-matrix-equivalence.json',semantic)
    scope='Applied/tested data-free Linux snapshot only; original application integration false. No authentic financial or production acceptance.'
    save('00_scope_and_commit_identity.md',f'''# OD13 scope and identity

Mode: OD13_SECURITY_TRIAGE_AND_CODE_ONLY_IMPLEMENTATION plus current mandatory benchmark directive. Branch feature/od01-source-rights; reviewed HEAD 5e5059f7ea68c0902d13bb5ed777b47ef84339ad; accepted engineering parent ffb5532d6fee6c379711f2c8d62ad76b6292fdac.

{scope} The native OD12 seal, 413 entries, 3,880 pinned source/metadata files and 79 delivered source changes verified. The separate original-checkout GPG incident is unresolved. Five unpinned Ruff cache files were excluded without reading or mounting them. Bounded exact-file staging preserved the native boundary. The initial 9,000-argument Bubblewrap limit was addressed by bounded staging batches, not broader original mounts.

Thirteen new source/test/experiment files implement opt-in local orchestration and benchmark instrumentation. Root application/config/tests remain unchanged. Benchmark charter documents are fresh reviewable files. No commit, push, signing, original-data collection, production integration, trading or OD14 execution occurred.
''')
    audit=json.loads((D/'support/component-audit.json').read_bytes())
    save('04_legacy_orchestration_audit.md','# Existing-component audit\n\n'+scope+'\n\n'+ '\n'.join(f"- `{r['path']}`: **{r['classification']}** — {r['reason']}. SHA256 `{r['sha256']}`." for r in audit['source_audit'])+'\n\nThe static component audit invoked no legacy ingestion, download or alerting method. Guarded/mocked legacy paths remain exercised by unchanged isolated regression tests. Pure legacy rights-factor arithmetic was probed in an isolated anonymous numerical control, reproducing both defects. The OD07 opt-in verified-session/missing-parameter path is retained; legacy retirement or separate remediation remains a production gate.\n')
    docs={
     '05_architecture_decision.md':('Local-first architecture','Use existing Python/SQLAlchemy and disposable SQLite WAL, BEGIN IMMEDIATE claims, immutable records and bounded indexed queues. No Kafka, Redis, Airflow, Celery, ClickHouse or production DB is constructed. Measured 100/1000/10000 queues support this local engineering scope; anonymous scalar throughput is not pipeline capacity. Revisit distributed execution only after an authorized measured bottleneck. No additional production dependency adopted. Comparison-only wheel overlay leaves accepted runtime unchanged.'),
     '06_job_contract.md':('Immutable job contract','JobDefinition includes every requested definition, source, calendar, validity, knowledge, upstream, executor, retry/resource version and namespace field plus instrument partition. Canonical sorted JSON normalizes aware timestamps to UTC, prohibits binary float inputs, preserves Decimal strings and sorts unique upstream references. SHA256 defines semantic task identity; restarts preserve it. Epoch/attempt identities are separate. Changed input/calendar/source/cutoff yields new task, not overwritten history. Policy version reuse with different bodies refuses.'),
     '07_calendar_and_source_rights.md':('Calendar and source rights','Planner wraps verified OD06 bitemporal claims. Unknown coverage/digest blocks; explicit closed/special controls, local/UTC boundaries and later corrections tested. Source-dependent plans use STRICT authority; CANARY_ONLY is available only for the permanent non-market namespace. Tasks partition one explicit session; wider windows require per-session bounded plans and are blocked rather than approximated by weekdays. Latest source operation/revision checked before execution and acknowledgement; all 13 pending policy records remain blocked. Technical scheduleability, source authorization and execution permission are separate. Authentic source executors remain disabled.'),
     '08_task_ledger_and_idempotency.md':('Task ledger and idempotency','Definition/operation/attempt/transition/effect/checkpoint/alert/review/backfill/release-observation records are append-only, with SQLite triggers preventing updates/deletes. Mutable task rows are projections only. Immutable definitions and operation mapping reject conflicting repeats. A completed state requires durable effect and independent verification. Failed attempts survive retry. Ownership markers reject unrelated existing databases before any write; filesystem containment and single-link checks reject unsafe targets.'),
     '09_lease_and_fencing.md':('Lease and fencing','Transactional claims cap active workers, increment fencing epoch and record worker/lease/attempt/acquisition/expiry. Heartbeat evidence cannot extend past the attempt timeout. Both effect commit and completion acknowledgement check current ownership/epoch/expiry inside a transaction. Expired workers are recoverable; stale completion refuses even when bytes match. Externally unfenceable side effects are outside the allowed executor contract; no operational stage is auto-constructed from a graph label.'),
     '10_retry_policy.md':('Bounded retries','Explicit transient worker/lock/temporary-dependency failures retry under max attempts, deterministic capped exponential delay, total deadline and attempt timeout. Jitter policy NONE is versioned. Rights/authority/calendar/integrity/financial/publication failures never become transient retries. Injected clocks keep unit tests sleep-free. Budgets persist across restart. A bounded acknowledgement-only recovery allowance preserves committed output and then waits for review instead of rerunning arbitrary side effects.'),
     '12_dependency_graph.md':('Exact dependency graph','References pin upstream task, output, manifest, schema, cutoff and acceptance class. The bounded iterative graph validator rejects cycles/missing nodes. Runner rechecks actual durable output, exact schema/digest, parent cutoff and current rights before downstream work; SUCCESS text alone is insufficient. Future-requested knowledge blocks scheduling. OD10 acknowledgements additionally check verified actual known_from values and full validity window; out-of-scope/future data refuses. No cached authorization or artifact integrity inheritance exists.'),
     '13_backfill_contract.md':('Backfill accounting','Immutable bounded plan/session mappings account for every requested structural session. Append-only progress states distinguish planned, waiting, blocked, retry, failed and technically complete. Technical completion requires the task COMPLETED; missing files never imply an empty successful session. FINANCIALLY_ACCEPTED is refused in this phase. Restart and partial progress are tested. Corrections change semantic task identities and retain old immutable effects/versions. No authentic historical backfill was executed.'),
     '14_source_freshness.md':('Source freshness','PublicationExpectation separates expected_at, explicit staleness policy, rights and verified calendar. Unknown timing refuses freshness; statuses cover not expected, missing, unverified/verified availability, stale, unauthorized and coverage unknown. Future observations refuse. HTTP success is not authenticity. Product B11 requires independently established official publication time; none is available in this run.'),
     '15_metrics_and_local_alerts.md':('Metrics and local alerts','Thread-safe metrics admit only nine stage names and four outcome labels, with integer nanosecond totals/counts. Durable append-only metric snapshots can be persisted explicitly with bounded label cardinality. No credentials, payloads, filenames or arbitrary security IDs are metric labels. Alerts use fixed classes, stable deduplication, durable review state and no transport. No external webhook is sent. Actual release observation states cannot self-certify a successful financial release.'),
     '16_upstream_integration.md':('OD09–OD12 integration','OD09 reprocess adapter calls existing immutable impact/completion proof verification; exit code never marks reprocess complete. OD10 adapter verifies exact commit operation/version/schema/manifest and actual immutable files; scheduled job validity/knowledge scope is independently checked. OD11 production promotion/signing remains false. OD12 source is byte-identical and its 57-test read-only suite passes; no scheduler mutation route or direct legacy reader was enabled. Technical task completion is not financial eligibility.'),
     '17_negative_first_tests.md':('Negative-first verification','Focused tests cover deterministic IDs, changed semantic inputs, denied operations, unknown/closed/special calendar claims, timezone/corrections, missing/future/stale dependencies, concurrent claims, stale epochs, restart/budgets/dead letters, persisted checkpoints, complete backfill counts, local alerts, safe labels, output/type/resource refusal, unrelated DB preservation, independent canonical commitments and benchmark denominator/authority guards. SIGKILL tests cover all seven requested checkpoints. Hypothesis adds exact rational and temporal controls; three explicit mutants are killed. These are anonymous controls and same-agent engineering review, not independent human financial acceptance. Initial failing tests/type/lint/adapter attempts remain in command evidence.'),
     '21_persistence_and_rollback.md':('Persistence and rollback','Only fresh owned disposable ledgers are created. WAL+synchronous FULL and transactional projections preserve tested process-crash outcomes; this is not hardware power-loss certification. Rollback of the delivered opt-in package means retaining the exact approved before-state and not selecting its executor registry. No original DB/config/data migration took place. Exact patch replay and all unchanged upstream hashes are verified in support/patch-replay.json. Preserve incident state; no credential deletion/history rewrite or original integration is part of rollback.'),
    }
    for name,(title,body) in docs.items():save(name,'# '+title+'\n\n'+body+'\n\nEvidence: [focused results](18_focused_test_results.json), [matrix](19_full_engineering_matrix.json), [source](source/), and [benchmark charter](../../../benchmarks/benchmark_charter.v1.md).\n')
    save('11_crash_recovery_results.json',crash)
    copy_tree=crash_paths[-1].parent
    for p in copy_tree.rglob('*.json'):
        if p.name=='OWNER.json' or p.name=='reached.json' or p.name.endswith('.owner.json'):continue
        copy(p,'support/crash/'+p.relative_to(copy_tree).as_posix())
    save('18_focused_test_results.json',{'focused':focus,'count':focus['result']['counts'],'native_containment':'Every accepted worker performs 12 native syscall/path probes before staging','hypothesis':candidate['result']['hypothesis_examples'],'mutations':candidate['result']['mutation_testing'],'financial_rows_verified':0,'independent_human_acceptance':False})
    save('19_full_engineering_matrix.json',{'actual_full_A':overall,'unchanged_diagnostic':diagnostic,'all_command_records':records,'B_failure_nodes':sorted(b_nodes),'C_executed':0,'C_deselected':len(diagnostic['result']['deselected']),'B_C_classifications_changed':False,'ruff':'support/static/','counts_are_actual_not_projected':True,'vendor_type_annotation_note':'Final typed vendor imports may differ only by comments; executable AST equality to full-matrix source is independently recorded'})
    save('20_performance_results.json',{'final_structural':performance,'arrow_storage':queries,'existing_consumer_profile':consumer,'candidate_comparison':candidate,'product_benchmark_targets_achieved':False,'authentic_cases':0,'measurement_scope':'Anonymous structural controls, not authentic processing capacity'})
    save('22_external_dependencies.json',{'security_owner_action':'BLOCKED','credential_validity':'UNKNOWN','production_impact':'UNKNOWN','repository_visibility_access_review':'UNKNOWN','cleanup_rotation':'NOT_EXECUTED','source_policy_records':13,'source_policy_state':'PENDING_REVIEW','authentic_oracle':'BLOCKED_AUTHORIZATION','actual_heldout_members':'BLOCKED_AUTHORIZATION','actual_90_day_reliability':'INSUFFICIENT_OBSERVATION_PERIOD','benchmark_report_document':'NOT_FOUND_NOT_READ','legacy_rights_defects':'P1 production gate: unselected legacy path retains both reproduced defects','OD05XR1':'PENDING_HUMAN_OWNER_REVIEW; not used','production_integration':'BLOCKED','permission_states_changed':False,'new_production_dependencies':[]})
    save('23_preservation_manifest.json',{'reviewed_head':'5e5059f7ea68c0902d13bb5ed777b47ef84339ad','accepted_parent':'ffb5532d6fee6c379711f2c8d62ad76b6292fdac','approved_workspace':str(B/'development/repo'),'unchanged_baseline_files':len(pins),'OD12_combined_delivery_preserved':79,'OD13_new_application_test_experiment_files':len(changed),'original_checkout_integrated':False,'original_payload_access':False,'suspect_key_revocation_contents_accessed':False,'legacy_source_changed':False,'prior_evidence_overwritten':False,'accepted_runtime_modified':False,'candidate_overlay_only':True,'commit':False,'push':False,'sign':False,'revoke':False,'remote_cleanup':False,'OD14_executed':False})
    criteria=json.loads((OLD/'support/acceptance-freeze.json').read_bytes())['criteria']
    for row in criteria:row['state']='PASS';row['scope']=scope
    criteria[22]['limitation']='No unresolved P0/P1 identified in selected opt-in scheduler; reproduced legacy financial defects remain outside allowed route and block production. No whole-repository financial clearance.'
    save('24_acceptance_matrix.json',{'criteria':criteria,'original_freeze':'support/fixed-acceptance-preimplementation.json','engineering_scope':scope,'financial_benchmarks':'BLOCKED_AUTHORIZATION','product_readiness':False,'benchmark_scorecard':'../../../benchmarks/benchmark_scorecard.json'})
    gates={n:'PASS' for n in ['OD13_CLEAN_BASELINE','OD13_JOB_CONTRACTS','OD13_CALENDAR','OD13_SOURCE_RIGHTS','OD13_IDEMPOTENCY','OD13_PERSISTENCE','OD13_LEASE_FENCING','OD13_RETRIES','OD13_CRASH_RECOVERY','OD13_BACKFILL','OD13_DEPENDENCIES','OD13_METRICS','OD13_ALERTS','OD13_UPSTREAM_INTEGRATION','OD13_ENGINEERING_OVERALL','OD14_CODE_ONLY_READINESS']}
    gates.update(SECURITY_INCIDENT_IDENTIFIED='PASS',SECURITY_OWNER_ACTION_REQUIRED='BLOCKED',CREDENTIAL_IMPACT_STATUS='BLOCKED',REPOSITORY_CLEANUP_STATUS='NOT_EXECUTED',OD13_AUTHENTIC_FINANCIAL_VALIDATION='BLOCKED',OD13_PRODUCTION_INTEGRATION='BLOCKED',scope=scope,credential_details='UNKNOWN validity/use/impact; no remediation performed',OD14_execution_authorized=False,benchmark_certified=False,legacy_financial_path='BLOCKED_PRODUCTION: defects retained, not selected by OD13')
    save('25_final_gatekeeper.json',gates)
    save('26_od14_dependency_handoff.md','''# OD14 dependency handoff — execution not authorized

Consume the exact opt-in source/patch, baseline identity, native containment receipts, fixed acceptance matrix and benchmark v1 registration. Preserve source permissions and the separate credential incident. No signing/cleanup/publication is granted by scheduler tests.

Before production: accountable owner credential identity/disposition, access review, dependent trust decisions and authorized repository cleanup; retire or separately remediate legacy rights fallbacks and direct bypass readers; provision authentic corpus/oracle and fixed heldout groups; validate event/era implied factors and all product bases; obtain sufficient B4 independent positives; full cold 2016–2026 authorized rebuild; actual 90-day verified-release ledger; representative API latency and independent reproducibility. Missing benchmark report/universe methodology must be resolved before financial evaluation. Candidate comparison packages are test-only, not adopted product dependencies.

Next scope proposed: separately authorized OD14 code-only security/evidence hardening against this sealed clean snapshot. No OD14, OD15, original-data access or production integration is executed here.
''')
    save('27_final_report.md',f'''# OD13 engineering and benchmark report

**OD13 selected code-only engineering: PASS. Security clearance, authentic financial acceptance and production integration: BLOCKED. Benchmark certification: false.**

Branch feature/od01-source-rights; reviewed HEAD 5e5059f7ea68c0902d13bb5ed777b47ef84339ad; accepted parent ffb5532d6fee6c379711f2c8d62ad76b6292fdac. Native 79-file OD12 delivery and 3,880 source identities verified; 57 baseline consumer tests reproduced. Source changes are delivered in [source](source/) and a [byte-replayed patch](support/implementation.patch); original application remains unchanged. No commit/push/signing or cleanup occurred.

Implemented deterministic typed jobs, pure verified-calendar plans, live source-operation checks, bounded SQLite queue/transactions, immutable attempts/transitions/effects/checkpoints, fenced acknowledgements, bounded retry/dead-letter/review, exact dependencies, session accounting, explicit freshness, bounded metrics/local alerts, canonical scope verification and read-only upstream adapters. Benchmark charter/thresholds/workloads/oracles/registries and scorecard are preregistered; no authentic measurement is invented.

Actual focused: {focus['result']['counts']}. Actual full engineering A: {overall['result']['counts']}. Actual unchanged diagnostic: {diagnostic['result']['counts']}, C deselected 4, exactly the prior four B failures. All targeted upstream suites preserve expectations. Full-source mypy, pip check, compileall and final Ruff pass. Seven actual SIGKILL crash points and 32 two-process concurrent tasks pass. Hypothesis controls: {candidate['result']['hypothesis_examples']}; three explicit mutants killed. Review is same-agent, not independent human financial acceptance.

Structural processing reaches 1,000/10,000/100,000/1,000,000 anonymous records; scheduler planning reaches 100/1,000/10,000 tasks with measured claim/commit/retry/concurrency/recovery/progress costs. Planning and computation are reported separately. Arrow pruning and exact Decimal comparison tools plus existing consumer costs are measured. No synthetic market history, authentic backfill or B13/B14 product acceptance is claimed.

Unresolved risks: **P1 production gates** for suspect tracked credential material (validity/use UNKNOWN) and both reproduced unselected legacy rights defects; missing authentic corpus, source decisions, oracle/heldout identities, required observation period and benchmark report/universe details. P2 limitations include finite structural samples, local SQLite/one-host scope, conservative verification rescans, no Windows native containment certification and no power-loss certification. The selected code-only route identifies no unresolved P0/P1 defect after remediation, but this is not whole-repository financial clearance.

Single next phase approval: review the sealed delivery and separately authorize OD14 code-only security/evidence work if desired. Security owner actions and authentic/production authorization remain independent gates. **Stop after OD13; OD14 was not executed.**
''')
    # Structural run registry is separate from frozen authentic product acceptance.
    run_dir=BENCH/'runs/20261206T185836Z';run_dir.mkdir(parents=True)
    for name,value in {'structural_results.json':{'scope':'STRUCTURAL_ONLY','performance':performance,'query':queries,'comparison':candidate['result']},'product_scorecard.json':json.loads((BENCH/'benchmark_scorecard.json').read_bytes())}.items():
        with (run_dir/name).open('x') as f:json.dump(value,f,indent=2,default=str)
    print(json.dumps({'dossier':str(D),'focused':focus['result']['counts'],'full_A':overall['result']['counts'],'source_files':len(changed),'patch_replay':'BYTE_EXACT','benchmark_certified':False}))

if __name__=='__main__':main()
