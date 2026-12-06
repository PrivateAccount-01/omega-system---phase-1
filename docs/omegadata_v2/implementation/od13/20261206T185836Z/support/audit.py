"""Static approved-source audit and installed-distribution metadata only."""
import ast
import hashlib
import importlib.metadata
import json
from datetime import UTC, datetime
from pathlib import Path

B=Path('/home/parilrupani/omega-od13-20261206T185836Z-r1')
S=B/'staged/repo'
D=Path(__file__).resolve().parent.parent
classifications={
 'track_a/orchestration.py':('LEGACY_RISK_RETAINED','Constructs DownloadManager; no scheduling graph may instantiate it'),
 'track_a/download_manager.py':('LEGACY_RISK_RETAINED','Operational transport/cache; keep out of code-only execution'),
 'track_a/source_rights.py':('REUSE','Exact source operation and revision evaluated before execution'),
 'track_a/trading_calendar.py':('LEGACY_RISK_RETAINED','Config/weekday convenience is not verified OD06 authority'),
 'track_a/monitoring.py':('WRAP','Reuse concepts only; bounded local stage counters implemented separately'),
 'track_a/alerting.py':('LEGACY_RISK_RETAINED','External transport not invoked; append-only local alerts used'),
 'track_a/slo.py':('WRAP','SLO concept retained; authentic timing remains independently evidenced'),
 'session_calendar.py':('REUSE','Versioned bitemporal VerifiedCalendar, no guessed session facts'),
 'reconciliation/reviews.py':('WRAP','Immutable completion and human-authority contracts stay separate'),
 'reconciliation/dependencies.py':('REUSE','Replay proof validation remains required'),
 'reconciliation/repository.py':('WRAP','Existing append-only contract, no status-string self-certification'),
 'canonical_storage/store.py':('WRAP','Verify exact operation/version/manifest and actual files on each acknowledgement'),
 'publication/repository.py':('WRAP','Scheduler never grants production promotion'),
 'consumer/api.py':('REUSE','Read-only routes untouched; no scheduler mutation endpoints'),
}
pins=json.loads((B/'approved-source-pins.json').read_bytes())
rows=[]
for relative,(kind,why) in classifications.items():
    n='src/omegadata/'+relative
    raw=(S/n).read_bytes();assert hashlib.sha256(raw).hexdigest()==pins[n]
    tree=ast.parse(raw)
    rows.append({'path':n,'sha256':pins[n],'classification':kind,'reason':why,
        'imports':sorted({x.module for x in ast.walk(tree) if isinstance(x,ast.ImportFrom) and x.module}),
        'classes':{c.name:[x.name for x in c.body if isinstance(x,ast.FunctionDef)] for c in tree.body if isinstance(c,ast.ClassDef)},
        'operational_methods_invoked':False})
inventory={}
for name in ('hypothesis','pandera','duckdb','polars','exchange_calendars','pandas_market_calendars','mutmut','pyarrow','pandas','SQLAlchemy','ruff'):
    try:
        d=importlib.metadata.distribution(name)
        inventory[name]={'version':d.version,'license':d.metadata.get('License-Expression') or d.metadata.get('License'),'license_classifiers':[v for v in d.metadata.get_all('Classifier',[]) if v.startswith('License')], 'status':'INSTALLED_EXISTING_RUNTIME'}
    except importlib.metadata.PackageNotFoundError:
        inventory[name]={'status':'NOT_INSTALLED','decision':'BLOCKED_DEPENDENCY_PROVISIONING; no new install or license approval inferred'}
value={'audited_at':datetime.now(UTC).isoformat(),'source_audit':rows,'dependencies':inventory,'operational_services_constructed':False,'original_financial_payload_access':False}
with (D/'support/component-audit.json').open('x') as f:json.dump(value,f,indent=2)
print(json.dumps(inventory,indent=2))
