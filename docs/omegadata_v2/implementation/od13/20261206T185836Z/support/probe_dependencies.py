"""Review official PyPI wheel metadata only; no package or application execution."""
import json
import urllib.request
from pathlib import Path

B=Path('/home/parilrupani/omega-od13-20261206T185836Z-r1')
result={}
for name in ('duckdb','polars','hypothesis','sortedcontainers'):
    request=urllib.request.Request('https://pypi.org/pypi/'+name+'/json',headers={'User-Agent':'OmegaData-code-only-dependency-review/1'})
    with urllib.request.urlopen(request,timeout=30) as response:
        assert response.url.startswith('https://pypi.org/')
        raw=response.read(10_000_001)
    assert len(raw)<=10_000_000
    meta=json.loads(raw)
    info=meta['info']
    result[name]={k:info.get(k) for k in ('name','version','license','license_expression','requires_python','requires_dist','project_urls')}
    result[name]['wheels']=[{'filename':x['filename'],'url':x['url'],'sha256':x['digests']['sha256'],'size':x['size']} for x in meta['urls'] if x['packagetype']=='bdist_wheel']
with (B/'candidate-dependency-review.json').open('x') as f:json.dump(result,f,indent=2)
print(json.dumps({n:{k:v for k,v in r.items() if k not in {'wheels','project_urls'}} for n,r in result.items()},indent=2))
