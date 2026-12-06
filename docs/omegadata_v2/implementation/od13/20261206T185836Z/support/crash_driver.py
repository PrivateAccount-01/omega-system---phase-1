"""SIGKILL only owned isolated NON_MARKET workers; mounts and seccomp preserved."""
import hashlib
import json
import os
import signal
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

B=Path('/home/parilrupani/omega-od13-20261206T185836Z-r1')
ROOT=B/('crash-experiments-'+datetime.now(UTC).strftime('%Y%m%dT%H%M%S%fZ'))

def save(p,v):
    with p.open('x') as f:json.dump(v,f,indent=2)

def start(template,policy,output,shared,role):
    assert output.is_relative_to(ROOT) and shared.is_relative_to(ROOT) and not output.exists()
    assert (shared/'OWNER.json').read_text()=='{"class":"OD13_NON_MARKET_SHARED/v1"}'
    assert not any(p.is_symlink() for p in (*shared.parents,shared,*output.parent.parents))
    args=list(template['argv'])
    assert args[0]=='/usr/bin/bwrap' and template['exit_code']==0
    for flag in ('--unshare-all','--die-with-parent','--new-session','--cap-drop','--clearenv','--remount-ro'):assert flag in args
    output.mkdir()
    config={**policy,'job':'od13crash','od13_role':role}
    pp=output.parent/(output.name+'-policy.json');save(pp,config)
    index=args.index('--bind');assert args[index+2]=='/work';args[index+1]=str(output)
    index=args.index('/policy/config.json');assert args[index-2]=='--ro-bind';args[index-1]=str(pp)
    index=args.index('--remount-ro');args[index:index]=['--bind',str(shared),'/work/shared']
    tick=time.monotonic()
    process=subprocess.Popen(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,start_new_session=True)
    record={'exact_command':args,'input_policy_digest':hashlib.sha256(pp.read_bytes()).hexdigest(),'start_utc':datetime.now(UTC).isoformat(),'role':role,'isolation_weakened':False,'original_mounts_added':False}
    return process,record,tick

def finish(p,record,tick,out):
    stdout,stderr=p.communicate(timeout=120)
    result=out/'job/result.json'
    record.update(end_utc=datetime.now(UTC).isoformat(),seconds=time.monotonic()-tick,exit_code=p.returncode,stdout=stdout,stderr=stderr,result=json.loads(result.read_bytes()) if result.exists() else None)
    save(out.parent/(out.name+'-command.json'),record)
    return record

def main():
    ROOT.mkdir()
    commands=sorted((B/'logs').glob('od13-*-command.json'),key=lambda p:p.stat().st_mtime_ns)
    selected=next(json.loads(p.read_bytes()) for p in reversed(commands) if json.loads(p.read_bytes())['exit_code']==0)
    template=json.loads((Path(selected['evidence_reference'])/'launcher-result.json').read_bytes())
    argv=template['argv'];idx=argv.index('/policy/config.json');policy=json.loads(Path(argv[idx-1]).read_bytes())
    results=[]
    points=('before_task_claim','after_task_claim','during_execution','before_output_commit','after_output_commit_before_ack','during_state_transaction','after_completion_before_ack')
    for point in points:
        case=ROOT/point;case.mkdir();shared=case/'shared';shared.mkdir()
        (shared/'OWNER.json').write_text('{"class":"OD13_NON_MARKET_SHARED/v1"}')
        out=case/'seed';p,r,t=start(template,policy,out,shared,{'mode':'seed','worker':'seed'})
        seeded=finish(p,r,t,out);assert seeded['exit_code']==0,seeded
        out=case/'interrupted';p,r,t=start(template,policy,out,shared,{'mode':'interrupt','worker':'worker-a','point':point})
        deadline=time.monotonic()+90
        while not (shared/'reached.json').exists() and p.poll() is None and time.monotonic()<deadline:time.sleep(.05)
        assert (shared/'reached.json').exists(),point
        os.killpg(p.pid,signal.SIGKILL)
        interrupted=finish(p,r,t,out);assert interrupted['exit_code']==-signal.SIGKILL
        out=case/'recovered';p,r,t=start(template,policy,out,shared,{'mode':'recover','worker':'worker-b'})
        recovered=finish(p,r,t,out);result=recovered['result']
        assert recovered['exit_code']==0 and result['states']=={'COMPLETED':1} and result['accepted_outputs']==1,recovered
        if point=='after_output_commit_before_ack':
            assert result['output_before']==result['output_after'] and result['executor_calls']==0
        if point=='after_completion_before_ack':assert result['attempts']==1 and result['executor_calls']==0
        if point=='during_state_transaction':assert result['output_before'] is None
        assert result['attempts']==(1 if point in {'before_task_claim','after_completion_before_ack'} else 2)
        results.append({'point':point,'signal':'SIGKILL','exit_code':interrupted['exit_code'],'recovery':result,'pass':True})
        print(json.dumps({'crash_point':point,'PASS':True}),flush=True)
    case=ROOT/'concurrent-processes';case.mkdir();shared=case/'shared';shared.mkdir();(shared/'OWNER.json').write_text('{"class":"OD13_NON_MARKET_SHARED/v1"}')
    out=case/'seed';p,r,t=start(template,policy,out,shared,{'mode':'seed-race','worker':'seed'});assert finish(p,r,t,out)['exit_code']==0
    workers=[]
    for i in range(2):
        out=case/('race-'+str(i));workers.append((*start(template,policy,out,shared,{'mode':'race','worker':'worker-'+str(i)}),out))
    races=[finish(p,r,t,out) for p,r,t,out in workers]
    assert all(r['exit_code']==0 for r in races),races
    out=case/'read';p,r,t=start(template,policy,out,shared,{'mode':'race','worker':'verification'});final=finish(p,r,t,out)['result']
    assert final['states']=={'COMPLETED':32} and final['accepted_outputs']==32 and final['attempts']==32,final
    save(ROOT/'results.json',{'crash_points':results,'process_concurrency':{'workers':2,'tasks':32,'accepted_outputs':32,'attempts':32,'PASS':True},'guarantee':'At-least-once attempts with idempotent, fenced and verified durable effects','hardware_power_loss_tested':False})
    print(json.dumps({'crash_points_passed':7,'process_concurrency_tasks':32}),flush=True)

if __name__=='__main__':main()
