import hashlib
import json
from pathlib import Path

B = Path('/home/parilrupani/omega-od13-20261124T060140Z')
S = B / 'staged/repo'
D = Path(__file__).parent
pins = json.loads((B / 'upstream-pins.json').read_bytes())
names = ['src/omegadata/' + n for n in (
    'track_a/orchestration.py', 'track_a/download_manager.py', 'track_a/source_rights.py',
    'track_a/trading_calendar.py', 'track_a/monitoring.py', 'track_a/alerting.py', 'track_a/slo.py',
    'session_calendar.py', 'reconciliation/reviews.py', 'reconciliation/dependencies.py',
    'reconciliation/repository.py', 'canonical_storage/store.py', 'publication/repository.py',
    'consumer/api.py')]
names += [n for n in pins if n.startswith('tests/unit/') and any(
    word in n for word in ('orchestrat', 'download', 'source_right', 'monitor', 'slo', 'alert'))]
audit = {}
for n in names:
    raw = (S / n).read_bytes()
    assert hashlib.sha256(raw).hexdigest() == pins[n], n
    target = D / 'audited-source' / n
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open('xb') as stream:
        stream.write(raw)
    audit[n] = pins[n]
with (D / 'audit-pins.json').open('x') as stream:
    json.dump(audit, stream, indent=2)
for name in ('upstream-adoption.json', 'bootstrap-command.json', 'upstream-pins.json'):
    with (D / name).open('xb') as stream:
        stream.write((B / name).read_bytes())
print(json.dumps({'verified_audit_sources': len(audit)}))
