"""OD13 trusted job routing, after unchanged native boundary attestation."""
import contextlib
import io
import json
import os
import sys
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path


def run(config):
    import od05x_isolated_runner as boundary
    boundary.assert_boundary()
    if config['job'] not in {'od13','od13type','od13perf','od13crash','od13query','od13candidate'}:
        import od13_upstream_worker
        return od13_upstream_worker.run(config)
    os.chdir('/work/repo')
    out=Path('/work/job');out.mkdir()
    os.environ['PYTEST_DISABLE_PLUGIN_AUTOLOAD']='1'
    os.environ['MYPY_CACHE_DIR']=str(out/'mypy')
    if config['job']=='od13crash':
        import od13_structural_experiments
        return od13_structural_experiments.crash_worker(config)
    if config['job']=='od13perf':
        import od13_structural_experiments
        return od13_structural_experiments.performance(config)
    if config['job']=='od13query':
        import od13_query_experiments
        return od13_query_experiments.run(config)
    if config['job']=='od13candidate':
        import od13_candidate_experiments
        return od13_candidate_experiments.run(config)
    capture=io.StringIO(); reports=[]; collected=[]
    class Evidence:
        def pytest_collection_finish(self, session): collected.extend(i.nodeid for i in session.items)
        def pytest_runtest_logreport(self, report):
            if report.when=='call' or report.failed or report.skipped:
                reports.append({'nodeid':report.nodeid,'outcome':report.outcome,'reason':str(report.longrepr) if report.failed or report.skipped else None})
    start=datetime.now(UTC).isoformat(); tick=time.monotonic()
    with contextlib.redirect_stdout(capture),contextlib.redirect_stderr(capture):
        if config['job']=='od13type':
            from mypy import api
            stdout,stderr,code=api.run(['--follow-imports=silent','src/omegadata/orchestration'])
            print(stdout+stderr)
        else:
            import pytest
            code=int(pytest.main(['-q','-p','no:cacheprovider','--confcutdir','tests/unit','--basetemp',str(out/'tmp'),'tests/unit/test_od13_orchestration.py'],plugins=[Evidence()]))
    result=dict(job=config['job'],exit_code=code,start_utc=start,end_utc=datetime.now(UTC).isoformat(),seconds=time.monotonic()-tick,counts=dict(Counter(r['outcome'] for r in reports)),reports=reports,collected=collected,stdout_stderr=capture.getvalue(),runtime=sys.version,platform=os.uname(),boundary=boundary.assert_boundary())
    (out/'result.json').write_text(json.dumps(result,indent=2))
    return code
