import hashlib,json
from pathlib import Path
B=Path('/home/parilrupani/omega-od13-20261206T185836Z-r1')
D=Path(__file__).resolve().parent.parent
rows=[]
for p in (D/'source').rglob('*.py'):
 n=p.relative_to(D/'source'); q=B/'development/repo'/n
 rows.append({'path':str(n),'equal':p.read_bytes()==q.read_bytes()})
assert len(rows)==13 and all(r['equal'] for r in rows),rows
print(json.dumps({'source_equality':rows,'baseline_metadata':[p.name for p in B.glob('*') if p.is_file() and any(x in p.name for x in ('baseline','probe','receipt'))]}))