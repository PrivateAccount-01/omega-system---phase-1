"""Resume assembly without overwriting evidence; omit duplicate staged source trees."""
from pathlib import Path
p=Path(__file__).with_name('build_dossier.py')
s=p.read_text()
s=s.replace("    with p.open('x') as f:f.write(value if isinstance(value,str) else json.dumps(value,indent=2,default=str)+'\\n')", "    raw=(value if isinstance(value,str) else json.dumps(value,indent=2,default=str)+'\\n').encode()\n    if p.exists():\n        assert p.read_bytes()==raw, str(p)\n        return\n    with p.open('xb') as f:f.write(raw)")
s=s.replace("    with target.open('xb') as f:f.write(source.read_bytes())", "    raw=source.read_bytes()\n    if target.exists():\n        assert target.read_bytes()==raw, str(target)\n        return\n    with target.open('xb') as f:f.write(raw)")
a=s.index("    before=B/'patch-replay-before'")
b=s.index("    save('support/delivery-source-pins.json'",a)
s=s[:a]+'''    before=B/'patch-replay-before'
    pins=json.loads((B/'approved-source-pins.json').read_bytes())
    changed={p.relative_to(D/'source').as_posix():p.read_bytes() for p in (D/'source').rglob('*.py')}
    assert len(changed)==13
    metadata={('docs/omegadata_v2/benchmarks/'+p.name):p.read_bytes() for p in BENCH.iterdir() if p.is_file()}
    selection={**changed,**metadata}
    replay_receipt=json.loads((D/'support/patch-replay.json').read_bytes())
    assert replay_receipt['byte_exact'] and all(r['exit_code']==0 for r in replay_receipt['commands'])
    assert all(sha((before/n).read_bytes())==sha(raw) for n,raw in selection.items())
    assert all(sha((before/n).read_bytes())==pin for n,pin in pins.items())
'''+s[b:]
s=s.replace("for p in copy_tree.rglob('*.json'):", "for p in sorted(copy_tree.glob('*/*.json')):")
assert 'for p in copy_tree.rglob' not in s
s=s.replace("    copy(OLD/'support/check-secret-paths.ps1','support/check-secret-paths.ps1')", "    assert json.loads((D/'support/hygiene-expanded-selftest.json').read_bytes())['exit_code']==0")
exec(compile(s,str(p),'exec'),{'__name__':'__main__','__file__':str(p)})
