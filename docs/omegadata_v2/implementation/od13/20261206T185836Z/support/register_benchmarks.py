"""Pre-register product gates without inventing financial data or measurements."""
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

ROOT=Path('/mnt/e/omega system - phase 1')
D=ROOT/'docs/omegadata_v2/benchmarks'
NOW=datetime.now(UTC).isoformat()
SOURCE='Current user: OMEGADATA MANDATORY SCALABILITY AND BENCHMARK ACCEPTANCE DIRECTIVE, 2026-12-07'
def save(n,v):
    p=D/n
    with p.open('x') as f:
        f.write(v if isinstance(v,str) else json.dumps(v,indent=2,sort_keys=True)+'\n')

def main():
    D.mkdir()
    thresholds=[]
    values=[('B1','Split/bonus exact factors','min','ratio',.99,.995,.999),
      ('B2','Rights/cash dividend factors','min','ratio',.95,.98,.995),
      ('B3','FINAL demerger/merger within relative +/-0.5%','min','ratio',.85,.93,.97),
      ('B4','False-confidence rate','max','ratio',.01,.005,.001),
      ('B5','Positive assurance coverage','min','ratio',.85,.92,.97),
      ('B6','Missed-event recall','min','ratio',.85,.93,.97),
      ('B7','Flag precision','min','ratio',.50,.70,.85),
      ('B8','Wrong-but-confident reduction','min','fold',3,5,10),
      ('B9_PIT','PIT leaks','max','count',0,0,0),
      ('B9_DELISTED','Delisted coverage','min','ratio',.98,.995,1),
      ('B10','Reproducibility','min','ratio',1,1,1),
      ('B11','Freshness p95','max','seconds',172800,86400,21600),
      ('B12','Historical universe coverage','min','ratio',.98,.995,.999),
      ('B13','Authentic full-history full rebuild','max','seconds',3600,900,300),
      ('B14_RELEASE','Release success','min','ratio',.98,.995,.999),
      ('B14_API','Consumer query p95','max','seconds',.5,.25,.1)]
    for i,title,op,unit,f,t,s in values:
        thresholds.append(dict(benchmark_id=i,title=title,direction=op,unit=unit,floor=f,target=t,stretch=s,inclusive=True))
    save('thresholds.v1.json',dict(schema_version='od.bench.thresholds/v1',definition_version='1.0.0',source=SOURCE,thresholds=thresholds,
         duplicate_id_resolution='B9 and B14 retain both user requirements under distinct submetric keys; all 16 gates mandatory',retrospective_lowering_forbidden=True))
    workloads={
      'SMALL_STRUCTURAL':{'record_counts':[1000,10000],'class':'ANONYMOUS_NON_MARKET'},
      'MEDIUM_STRUCTURAL':{'record_counts':[100000],'class':'ANONYMOUS_NON_MARKET'},
      'LARGE_STRUCTURAL':{'record_counts':[1000000],'class':'ANONYMOUS_NON_MARKET'},
      'AUTHENTIC_FULL_HISTORY':{'class':'AUTHORIZED_ORIGINAL_FINANCIAL','start_date':'2016-01-01','end_date':'2026-12-06','mode':'FULL_REBUILD','cache':'COLD_PRIMARY','state':'BLOCKED_AUTHORIZATION','mandatory_stages':['parsing','identity_calendar','corporate_actions','adjustments','historical_universe','reconciliation','canonical_storage','required_release_verification']},
      'INCREMENTAL_DAILY_UPDATE':{'class':'AUTHORIZED_ORIGINAL_FINANCIAL','state':'BLOCKED_AUTHORIZATION'},
      'CORRECTION_REPROCESS':{'class':'AUTHORIZED_ORIGINAL_FINANCIAL','state':'BLOCKED_AUTHORIZATION'},
      'CONCURRENT_CONSUMER_QUERY':{'class':'AUTHORIZED_ORIGINAL_FINANCIAL','state':'BLOCKED_AUTHORIZATION','concurrency':[1,2,4],'repetitions_per_shape':1000,'timeout_seconds':5,
          'shapes':{'single_instrument_history':{'records':1000},'multi_instrument':{'instruments':10,'records':10000},'universe':{'instruments':500,'records':10000},'pit_revision':{'records':1000},'paginated_observations':{'page_size':100,'pages':10},'provenance':{'records':100},'bounded_export':{'records':10000,'separate_throughput_gate':True}},
          'timing_includes':['authorization','release_resolution','integrity_verification','query','serialization'],
          'failure_accounting':'Timeouts included at timeout duration and counted as errors; an error or timeout prevents latency PASS. Report p50/p95/p99 of all requests, never success-only.'}}
    save('workload_contract.v1.json',dict(schema_version='od.bench.workloads/v1',frozen_at=NOW,workloads=workloads,
         resource_budget={'workers_max':2,'batch_records_max':1000,'pending_tasks_max':10000,'memory_process_bytes':1073741824,'WSL_RAM_cap_bytes':4294967296,'structural_disk_budget_bytes':536870912,'structural_job_timeout_seconds':300,'structural_repetitions':3,'scheduler_task_sizes':[100,1000,10000]},
         synthetic_market_histories_forbidden=True,universe_definition_status='BLOCKED: independent historical top-500 liquidity methodology must be reconciled to missing benchmark report before financial evaluation; no current constituents or invented session calendar',
         amendments='Any changed shape, denominator or policy requires v2 and justification before evaluation; do not overwrite v1'))
    definitions={
      'B1':'Independent exact rational/Decimal factor equality for each predeclared split/bonus case; correct cases / all eligible cases. Missing/unimplemented/refused eligible cases remain failures for coverage.',
      'B2':'Independent exact factor under frozen supported product basis for rights/dividends; correct / all eligible cases. Unsupported mandatory basis blocks acceptance, never silently excluded.',
      'B3':'Correct FINAL merger/demerger factors within abs(observed-reference)/abs(reference)<=0.005; correct / all eligible cases. Zero references require predeclared explicit handling and cannot be silently dropped.',
      'B4':'Incorrect VERIFIED assurances / all VERIFIED assurances. Zero positive assurances => INSUFFICIENT_SAMPLE. Independent human/financial oracle determines incorrectness; engine output cannot certify itself.',
      'B5':'VERIFIED positive assurances / all predeclared eligible evaluation cases. Abstentions/unknown/refusals stay in denominator. Joint B4/B5 gate prevents selective abstention.',
      'B6':'Matched detected withheld real events / all withheld independently verified real events. Preserve original prices. One-to-one match on exact instrument, verified event session and event type; freeze any wider window in v2 before use.',
      'B7':'Matched correct flags / all flags in frozen event and genuine non-event windows. Duplicate flags count as false positives after one-to-one matching; zero flags => INSUFFICIENT_SAMPLE.',
      'B8':'Baseline wrong-but-confident rate / candidate wrong-but-confident rate on matched eligible exposure and comparable assurance semantics. Zero baseline errors or zero candidate errors yields no finite point ratio claim; report counts and bounds; INSUFFICIENT_SAMPLE absent supported bound.',
      'B9_PIT':'Count of observed future-known inputs/results across every predeclared PIT case; any leak fails. Finite zero observations never prove universal leak absence.',
      'B9_DELISTED':'Correctly represented required inactive/delisted observations / all independently enumerated required inactive/delisted observations; report instrument and session coverage separately.',
      'B10':'Independent clean rebuild pairs with identical canonical data, physical files and immutable content manifest / all rebuild pairs. Volatile execution receipts excluded only by predeclared manifest schema. Minimum 2 independent clean rebuilds per dataset/profile.',
      'B11':'Nearest-rank p95 of verified official-publication-to-correct-reflection-or-explicit-flag durations. Unknown publication times or unauthorized/missing cases block instead of substituting ingestion time. Report every expected event, late/missing events and observed denominator.',
      'B12':'Present validated observations / required independent historical top-500 session/listing observations. Known session schedule and predeclared exclusions required. Break down year/exchange/era/instrument status. Unsupported/missing universe rules block.',
      'B13':'Wall-clock elapsed full rebuild of entire frozen authorized universe from original bytes through every mandatory stage. Queue/wait/stage times included; no cached output reuse. Three cold repetitions, worst must meet limit; warm/incremental reported separately.',
      'B14_RELEASE':'SUCCESSFUL_VERIFIED_RELEASE / (EXPECTED_RELEASE instances, including failed, blocked and missed). NO_RELEASE_EXPECTED excluded only by predeclared verified calendar. Actual consecutive 90-day observation ledger required; replay not a substitute. With 90 expected releases target needs 90 successes.',
      'B14_API':'Nearest-rank end-to-end p95 for each predeclared interactive shape and concurrency level; all shapes must meet limit with zero errors/timeouts. Exports report separate throughput/latency, not silently combined with interactive percentiles.'}
    save('metric_definitions.v1.json',dict(schema_version='od.bench.metrics/v1',definitions=definitions,assurance_states=['VERIFIED','UNVERIFIED','UNKNOWN'],products=['RAW_OBSERVATIONS','PRICE_ADJUSTED_SERIES','TOTAL_RETURN_SERIES','OTHER_EXPLICITLY_SUPPORTED_BASES'],
        uncertainty={'confidence':.95,'method':'Wilson two-sided interval for descriptive independent binary proportions; exact one-sided Clopper-Pearson upper error bound for B4; cluster-level dependence assessed before counting effective observations','B4_min_independent_positive_target':600,'B4_min_independent_positive_stretch':3000,'zero_error_upper_bound':'1 - 0.05 ** (1 / independent_positive_count)','dependent_rows':'One action or correlated action family is not multiple independent decisions. Retain cluster identities and report effective sample limitations.'},
        empty_denominator='INSUFFICIENT_SAMPLE, never PASS',quantile='nearest-rank ceil(p*n)-1',joint_gate='Every target, evidence/sample/period/rights/security/production gate required; no speed/correctness tradeoff'))
    save('dataset_registry.json',dict(schema_version='od.bench.datasets/v1',datasets=[],authentic_corpus_status='BLOCKED_AUTHORIZATION',initial_proposed_events=[300,500],authentic_observations_generated=0,required_fields=['dataset_id','source_policy_revision','authority_decision','original_bytes_digest','manifest_digest','product_basis','event_clusters','era','exchange','event_type','independent_oracle','eligible_cases','permitted_exclusions','split_manifest_digest']))
    save('heldout_split_manifest.json',dict(schema_version='od.bench.split/v1',state='BLOCKED_AUTHORIZATION',members=[],minimum_heldout_fraction=.30,seed='omegadata-bench-v1-20261207',
         selection='Before tuning, group related events, issuers, derived observations and simultaneous actions into indivisible clusters. Stratify by event type/source era/exchange. Rank cluster IDs by SHA256(seed|stratum|cluster_id), select ceil(0.30*clusters) per stratum. Seal actual assignments before any financial evaluation. Cross-stratum correlated clusters must merge and stratification be resolved before assignment.',
         missing_manifest_means_no_financial_evaluation=True,financial_member_ids_invented=False))
    save('baseline_registry.json',dict(schema_version='od.bench.baselines/v1',baselines=[{'id':'prior_exact_decimal','state':'NOT_EXECUTED','scope':'code-only structural equivalence; not financial oracle'},{'id':'yfinance','state':'BLOCKED_AUTHORIZATION','use':'comparison only; semantic comparability and license/rights not established'},{'id':'authorized_broker','state':'BLOCKED_AUTHORIZATION','use':'comparison only; none selected/provisioned'}],same_event_set_required=True,assurance_semantics_required=True,benchmark_provider_product_use_authorized=False))
    save('performance_environment.json',dict(schema_version='od.bench.environment/v1',state='NOT_EXECUTED',runs=[],required_fields=['CPU','core_count','RAM','storage_type','OS','runtime_versions','dependency_versions','worker_count','dataset_size','physical_bytes','partition_count','action_count','query_shape','concurrency','cache_state','repetitions','peak_memory','elapsed_time','output_digest'],cross_hardware_comparison='Not comparable without explicit adjustment and new evidence'))
    score=[]
    for r in thresholds:
        score.append(dict(benchmark_id=r['benchmark_id'],benchmark_definition_version='1.0.0',required_floor=r['floor'],required_target=r['target'],required_stretch=r['stretch'],previous_verified_measurement=None,current_measurement=None,measurement_scope='AUTHENTIC_PRODUCT',sample_size=0,uncertainty_interval=None,runtime_environment=None,evidence_digest=None,regression_status='NOT_EXECUTED',acceptance_status='INSUFFICIENT_OBSERVATION_PERIOD' if r['benchmark_id']=='B14_RELEASE' else 'BLOCKED_AUTHORIZATION',remaining_blocker='Actual 90-day verified observation period and permissions' if r['benchmark_id']=='B14_RELEASE' else 'Authorized independent authentic corpus, frozen actual heldout members, oracle and source decisions unavailable'))
    save('benchmark_scorecard.json',dict(schema_version='od.bench.scorecard/v1',benchmark_certified=False,benchmarks=score,allowed_states=['PASS_TARGET','PASS_STRETCH','PASS_FLOOR_ONLY','FAIL','BLOCKED_REAL_DATA','BLOCKED_AUTHORIZATION','INSUFFICIENT_SAMPLE','INSUFFICIENT_OBSERVATION_PERIOD','NOT_EXECUTED']))
    save('oracle_methodology.md','''# Independent oracle methodology v1

No authentic reference corpus is available or authorized in this run. No financial benchmark is executed. Proposed 300-500 events is a regression starting point, not proof of the B4 target. At least 30% is held out as indivisible correlated clusters before tuning. Actual dataset and heldout member manifests must be sealed before financial evaluation. Difficult/missing/unimplemented cases cannot disappear from eligibility denominators.

Independently derive exact financial expected values from authorized official actions and original bytes. Include all event types, simultaneous actions, missing parameters, symbol changes, delistings, suspensions, holidays, special sessions and eras. Validate PrvsClsgPric(ex-date)/close(previous verified session) separately for every event type, era and product basis. Ordinary-day agreement does not validate ex-date semantics. Zero/unknown reference bases must refuse; do not cherry-pick observations.

The current user identifies d4b5a58 legacy rights defects. Reproduce current approved code paths using anonymous exact mathematical controls and the verified OD06 previous-session contract, never fabricated market history. These controls can verify refusal and calendar plumbing; they cannot validate exchange-implied financial factors. Missing issue price must refuse. Preserve raw/price-adjusted/total-return distinctions.

For missed-event ablation, retain authentic prices unchanged and withhold authorized independently labeled events only. Include genuine non-event periods, freeze one-to-one matching, count every unmatched flag, and retain recall/precision confusion counts by type/era with uncertainty.

Independent baseline comparison requires legally usable matched exposure and comparable assurance semantics. Undefined ratios are not infinite improvement. No unapproved provider may become a commercial source. No self-generated expected values, synthetic market histories or repeated derived rows counted as independent financial decisions.
''')
    save('benchmark_charter.v1.md','''# OmegaData benchmark charter v1

Source: current user scalability directive dated 2026-12-07. Its numerical Target values are minimum product-readiness requirements; Floors mean pilot only. All 16 submetric gates under B1-B14 apply jointly. Existing source permissions, credential-incident, original-payload, signing and production gates remain intact. OD13 structural engineering cannot certify the product.

The referenced "OmegaData Benchmark Targets, Approach and Tooling.md" was not located in the approved document search. Its contents, implied-factor evidence and reported public-main defects remain unverified report claims. The supplied directive is the authority for this v1 threshold registration. Unavailable report-specific universe/oracle definitions are explicit blockers, not invented approvals.

Definitions, denominator rules, workloads, sample rules, units and split-selection policy are frozen before evaluation in the companion v1 JSON documents. Actual authentic corpus/member identities are unavailable and not fabricated. They must be preregistered before tuning. Changes require a new version and justification; v1 is not overwritten to fit outcomes. Evolving scorecard/environment/registries must retain immutable run receipts and amendment lineage; threshold/definition/workload documents remain immutable.

Structural benchmarks use anonymous scalar records with no market identifiers, prices, trading dates or financial implications. Measure planning separately from processing and SQLite claim/commit/retry costs. Use bounded workers, batches, partitions and resource limits. Large structural measurements do not satisfy authentic full-history B13 or financial API B14.

The primary authentic full rebuild is frozen to 2016-01-01 through 2026-12-06 inclusive, subject to independently authorized historical-universe membership and verified sessions. Every mandatory stage is timed. Independent cold rebuilds compare canonical and physical hashes and content manifests. Official publication time anchors freshness. Release reliability requires an actual 90-day observation ledger; accelerated replay is engineering evidence only.

Any optimization must retain exact Decimal semantics, knowledge-time availability, immutable output verification, fenced leases, source-rights checks, OD11 publication refusal and OD12 read-only consumer behavior. SQLAlchemy/SQLite stays local unless measurements justify distributed infrastructure. Tool candidates are evaluated for fit, license, integrity and exact equivalence before adoption; no automatic downloads or paid services.

Acceptance requires all Targets, adequate independent samples/intervals, heldout success, authentic reproducibility, 90-day reliability, source rights, security remediation and separately authorized production integration. No missing measurement is PASS. Files are prepared for review only; no commit/push is authorized.
''')
    hashes={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in D.iterdir() if p.is_file()}
    save('preregistration-seal.v1.json',dict(schema_version='od.bench.preregister/v1',created_utc=NOW,source_identity=SOURCE,source_report='UNAVAILABLE_NOT_READ',definitions_frozen_before_evaluation=True,files=hashes))
    print(json.dumps({'preregistered':len(hashes),'seal':'preregistration-seal.v1.json','authentic_cases':0}))

if __name__=='__main__': main()
