"""Final phase worker extension: no original repository access or Git use."""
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
    job = config['job']
    if job in {'od11proc','od11perf'}:
        import od11_structural_experiments
        return od11_structural_experiments.process(config) if job=='od11proc' else od11_structural_experiments.performance(config)
    if job == 'od10detail':
        import od10_structural_experiments
        return od10_structural_experiments.detail(config)
    if job in {'od10proc','od10perf'}:
        import od10_structural_experiments
        return od10_structural_experiments.run_process(config) if job=='od10proc' else od10_structural_experiments.run(config)
    if job=='od09perf':
        import od09_structural_experiments
        return od09_structural_experiments.run(config)
    if job=='od08perf':
        import od08_structural_experiments
        return od08_structural_experiments.run(config)
    if job=='foundationperf':
        import od06_database_experiments
        return od06_database_experiments.run_performance(config)
    if job.startswith('db'):
        import od06_database_experiments
        return od06_database_experiments.run(config)
    if job not in {'consumercritical','consumer','consumertype','consumerperf','publicationtype','finalfocus', 'parser', 'report', 'type', 'od06', 'od06perf', 'foundation', 'od07','od07final','od08','stagea','od09','od10','od11'}:
        import od05x_base_worker_jobs
        return od05x_base_worker_jobs.run(config)
    import od05x_isolated_runner as boundary
    boundary.assert_boundary()
    os.chdir('/work/repo')
    output = Path('/work/job')
    output.mkdir()
    if job == 'od06perf':
        import dataclasses
        import statistics
        import test_od06_contracts as tests
        m, evidence, repo, claim = tests.system()
        claims = tuple(dataclasses.replace(claim, claim_id='canary-'+str(i),
                         symbol='TOKEN-'+str(i)) for i in range(500))
        candidate = dataclasses.replace(repo, claims=claims)
        timings=[]
        for i in range(1000):
            tick=time.perf_counter()
            result=tests.resolve(candidate,symbol='TOKEN-'+str(i%500))
            assert result.state=='RESOLVED' and not result.financial_eligible
            timings.append(time.perf_counter()-tick)
        models={}
        from omegadata.parsers import contracts
        for name in ('ParseRequest','ParsedBar','ParseResult','Limits'):
            models[name]=[f.name for f in dataclasses.fields(getattr(contracts,name))]
        (output/'result.json').write_text(json.dumps({'job':job,'exit_code':0,'counts':{},
            'python':sys.version,'interpreter':sys.executable,'stdout_stderr':'NON_MARKET_CANARY_ONLY',
            'claims':500,'lookups':1000,'median_seconds':statistics.median(timings),
            'p95_seconds':sorted(timings)[949],'parser_interface_fields':models,
            'boundary':boundary.assert_boundary()}))
        return 0
    if job == 'consumerperf':
        import od12_structural_experiments
        return od12_structural_experiments.run(config)
    if job == 'consumertype':
        from mypy import api
        os.environ['MYPY_CACHE_DIR']='/work/job/mypy'
        stdout,stderr,code=api.run(['--follow-imports=silent','src/omegadata/consumer','scripts/od12_structural_experiments.py'])
        (output/'result.json').write_text(json.dumps({'job':job,'exit_code':code,'counts':{},'python':sys.version,'stdout_stderr':stdout+stderr}))
        return code
    if job == 'publicationtype':
        from mypy import api
        os.environ['MYPY_CACHE_DIR']='/work/job/mypy'
        stdout,stderr,code=api.run(['--follow-imports=silent','src/omegadata/publication','scripts/od11_isolated_jobs.py','scripts/od11_structural_experiments.py'])
        (output/'result.json').write_text(json.dumps({'job':job,'exit_code':code,'counts':{},'python':sys.version,'stdout_stderr':stdout+stderr}))
        return code
    if job == 'type':
        from mypy import api
        os.environ['MYPY_CACHE_DIR']='/work/job/mypy'
        stdout,stderr,code=api.run(['--follow-imports=silent','scripts/od05_final_report.py'])
        (output/'result.json').write_text(json.dumps({'job':job,'exit_code':code,'counts':{},'python':sys.version,'stdout_stderr':stdout+stderr}))
        return code
    if job == 'report':
        import od05_final_report
        spec = Path('/work/repo/final_inputs/manifest.json')
        import hashlib
        result = od05_final_report.render(spec.parent, hashlib.sha256(spec.read_bytes()).hexdigest(),
                                         Path('/work/final-report'), capability=boundary.assert_boundary())
        (output / 'result.json').write_text(json.dumps({'job':job,'exit_code':0,'counts':{},
             'python':sys.version,'stdout_stderr':json.dumps(result),'boundary':boundary.assert_boundary()}))
        return 0
    import coverage
    import pytest
    os.environ['PYTEST_DISABLE_PLUGIN_AUTOLOAD'] = '1'
    records = []
    class Evidence:
        def pytest_runtest_logreport(self, report):
            if report.when == 'call' or report.failed or report.skipped:
                records.append({'nodeid':report.nodeid,'outcome':report.outcome,
                                'reason':str(report.longrepr) if report.failed or report.skipped else None})
    capture=io.StringIO()
    cov=coverage.Coverage(source=['omegadata','od05_final_report'],branch=True,
                          data_file=str(output/'focused.coverage'))
    start,tick=datetime.now(UTC).isoformat(),time.monotonic()
    cov.start()
    args=['-q','-p','no:cacheprovider','--basetemp','/work/job/tmp']
    if job=='consumercritical':
        args += ['--confcutdir','/work/repo/tests/unit','tests/unit/test_od12_consumer.py::test_calendar_date_is_not_silently_a_timestamp','tests/unit/test_od12_consumer.py::test_untrusted_reason_text_cannot_disclose_internal_paths']
    elif job=='consumer':
        args += ['--confcutdir','/work/repo/tests/unit','tests/unit/test_od12_consumer.py']
    elif job=='od11':
        args += ['--confcutdir','/work/repo/tests/unit','tests/unit/test_od11_publication.py']
    elif job=='od10':
        args += ['--confcutdir','/work/repo/tests/unit','tests/unit/test_od10_canonical_storage.py']
    elif job=='stagea':
        args += ['--confcutdir','/work/repo/tests/unit','tests/unit/test_od08_dependencies.py']
    elif job=='od09':
        args += ['--confcutdir','/work/repo/tests/unit','tests/unit/test_od09_reconciliation.py']
    elif job=='od08':
        args += ['--confcutdir','/work/repo/tests/unit','tests/unit/test_od08_universe.py']
    elif job=='od07final':
        args += ['--confcutdir','/work/repo/tests/unit','tests/unit/test_od07_final.py']
    elif job=='od07':
        args += ['--confcutdir','/work/repo/tests/unit','tests/unit/test_od07_adjustments.py']
    elif job=='foundation':
        args += ['--confcutdir','/work/repo/tests/unit','tests/unit/test_od06_foundation.py']
    elif job=='od06':
        args += ['--confcutdir','/work/repo/tests/unit','tests/unit/test_od06_contracts.py']
    elif job=='parser':
        args += ['tests/unit/test_od05_era_parsing.py','tests/unit/test_od05r_reference_evidence.py','tests/unit/test_od05_final_contracts.py']
    else:
        args += ['--confcutdir','/work/repo/tests/unit','tests/unit/test_od05_final_contracts.py']
    with contextlib.redirect_stdout(capture),contextlib.redirect_stderr(capture):
        code=int(pytest.main(args,plugins=[Evidence()]))
    cov.stop();cov.save()
    try:
        cov.json_report(outfile=str(output/'coverage.json'))
    except coverage.exceptions.CoverageException:
        (output/'coverage.json').write_text(json.dumps({'status':'NO_DATA_BASELINE_IMPORT_FAILURE'}))
    result={'job':job,'exit_code':code,'counts':dict(Counter(r['outcome'] for r in records)),
            'reports':records,'start_utc':start,'end_utc':datetime.now(UTC).isoformat(),
            'elapsed_seconds':time.monotonic()-tick,'python':sys.version,'interpreter':sys.executable,
            'stdout_stderr':capture.getvalue(),'boundary':boundary.assert_boundary()}
    (output/'result.json').write_text(json.dumps(result,indent=2))
    print(json.dumps({k:result[k] for k in ('job','exit_code','counts')}))
    return code


