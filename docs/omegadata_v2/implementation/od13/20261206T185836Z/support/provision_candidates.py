"""Hash-pinned wheel-only comparison tools, separate from the accepted runtime."""
import hashlib
import json
import subprocess
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

from packaging.tags import sys_tags
from packaging.utils import parse_wheel_filename

B=Path('/home/parilrupani/omega-od13-20261206T185836Z-r1')
review=json.loads((B/'candidate-dependency-review.json').read_bytes())
version=review['polars']['version']
with urllib.request.urlopen('https://pypi.org/pypi/polars-runtime-32/'+version+'/json',timeout=30) as response:
    meta=json.loads(response.read(2_000_000))
review['polars-runtime-32']={'version':version,'wheels':[dict(filename=x['filename'],url=x['url'],sha256=x['digests']['sha256'],size=x['size']) for x in meta['urls'] if x['packagetype']=='bdist_wheel']}
supported=set(sys_tags());wheel_dir=B/'candidate-wheels';wheel_dir.mkdir()
target=B/'candidate-tools';assert not target.exists()
lines=[];selected=[]
for name,record in review.items():
    candidates=[w for w in record['wheels'] if parse_wheel_filename(w['filename'])[3]&supported]
    assert candidates,name
    wheel=min(candidates,key=lambda w:w['size'])
    assert wheel['size']<100_000_000 and urllib.parse.urlsplit(wheel['url']).netloc=='files.pythonhosted.org'
    path=wheel_dir/wheel['filename'];h=hashlib.sha256();size=0
    with urllib.request.urlopen(wheel['url'],timeout=60) as response,path.open('xb') as out:
        assert urllib.parse.urlsplit(response.url).netloc=='files.pythonhosted.org'
        while chunk:=response.read(65536):
            size+=len(chunk);assert size<=wheel['size'];h.update(chunk);out.write(chunk)
    assert size==wheel['size'] and h.hexdigest()==wheel['sha256']
    with zipfile.ZipFile(path) as archive:
        names=archive.namelist()
        assert all(not Path(n).is_absolute() and '..' not in Path(n).parts for n in names)
        licenses=[n for n in names if ('LICENSE' in n.upper() or 'COPYING' in n.upper()) and '.dist-info/' in n]
        texts=[archive.read(n).decode('utf-8','replace') for n in licenses]
        # License terms inspected prior to execution. Test-only MPL code is not modified/bundled into product.
        recognized=any('Permission is hereby granted' in s or 'Apache License' in s or 'Apache Software License' in s or 'Mozilla Public License' in s for s in texts)
        assert recognized,{'package':name,'reason':'LICENSE_REVIEW_REQUIRED','license_paths':licenses}
        license_pins={n:hashlib.sha256(archive.read(n)).hexdigest() for n in licenses}
    lines.append(name+'=='+record['version']+' --hash=sha256:'+wheel['sha256'])
    selected.append({'package':name,**wheel,'license_files':license_pins,'scope':'COMPARISON_AND_TEST_ONLY_NOT_PRODUCT_ADOPTION'})
requirements=B/'candidate-requirements.lock';requirements.write_text('\n'.join(lines)+'\n')
argv=['/home/parilrupani/omega-od02v-37b3vimd/venv312/bin/python','-B','-m','pip','install','--no-index','--find-links',str(wheel_dir),'--only-binary=:all:','--require-hashes','--no-deps','--target',str(target),'-r',str(requirements),'--disable-pip-version-check','--no-compile']
result=subprocess.run(argv,capture_output=True,text=True,timeout=120)
value={'packages':selected,'exact_command':argv,'exit_code':result.returncode,'stdout':result.stdout,'stderr':result.stderr,'accepted_runtime_modified':False,'network_hosts':['pypi.org','files.pythonhosted.org'],'data_sources_accessed':False}
with (B/'candidate-provisioning.json').open('x') as f:json.dump(value,f,indent=2)
assert result.returncode==0,result.stderr
print(json.dumps({'packages':[{k:r[k] for k in ('package','sha256')} for r in selected],'exit_code':0}))
