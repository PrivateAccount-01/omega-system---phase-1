"""Approved code inspection only; no data access or legacy object construction."""
import ast
import json
from pathlib import Path

S=Path('/home/parilrupani/omega-od13-20261206T185836Z-r1/staged/repo/src/omegadata')
result={}
for n in ('track_b/adjustment_engine.py','adjustments/chains.py','adjustments/bound_chain.py'):
    tree=ast.parse((S/n).read_bytes())
    selected=[]
    for node in ast.walk(tree):
        if isinstance(node,ast.FunctionDef):
            source=ast.unparse(node)
            if 'rights' in source.lower() or 'previous_session' in source:
                selected.append({'function':node.name,'source':source})
    result[n]=selected
out=Path(__file__).parent/'rights-path-inspection.json'
with out.open('x') as f:json.dump(result,f,indent=2)
print(json.dumps(result,indent=2))
