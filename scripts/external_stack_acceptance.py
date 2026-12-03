"""NEW Compose stack: remote deduplication, interruption, cancellation and reset.

No existing deployments or data volumes are touched. Model-enabled services remain
outside the stack; --real-bridges adds bounded calls to already running local bridges.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import time
from uuid import uuid4

import httpx
from deployment_acceptance import unpack_source, clean_environment
from smoke import ROOT, free_port


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--real-bridges',action='store_true')
    args=parser.parse_args()
    project='pm-external-'+secrets.token_hex(4)+'-acceptance'
    output=ROOT/'.build'/project; output.mkdir(parents=True,exist_ok=False)
    stage=Path(tempfile.mkdtemp(prefix='agenteval-external-'))
    env=clean_environment(os.environ)
    def command(argv,timeout=120,live=False):
        if live:
            with (output/'commands.log').open('ab') as stream:
                result=subprocess.run(argv,env=env,cwd=stage,stdout=stream,stderr=stream,timeout=timeout,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
            if result.returncode:raise RuntimeError('COMMAND_FAILED:'+argv[0])
            return ''
        result=subprocess.run(argv,env=env,cwd=stage,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=timeout,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        with (output/'commands.log').open('ab') as stream:
            stream.write(result.stdout+result.stderr)
        if result.returncode: raise RuntimeError('COMMAND_FAILED:'+argv[0])
        return result.stdout.decode(errors='replace')
    revision=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
    raw=subprocess.check_output(['git','archive',revision],cwd=ROOT)
    unpack_source(raw,stage/'source')
    token=secrets.token_urlsafe(32); password=secrets.token_hex(20)
    api_port, remote_port=free_port(),free_port()
    image='agenteval-external:'+revision[:12]+'-'+secrets.token_hex(3)
    runtime={'AGENTEVAL_API_TOKEN':token,'AGENTEVAL_AUTH_MODE':'legacy','AGENTEVAL_EXECUTION_MODE':'celery',
        'AGENTEVAL_DATABASE_URL':f'postgresql+psycopg://agenteval:{password}@db:5432/agenteval',
        'AGENTEVAL_BROKER_URL':'redis://redis:6379/0','AGENTEVAL_LEASE_SECONDS':'3',
        'AGENTEVAL_HTTP_ALLOWLIST':'remote:9015,host.docker.internal:9012,host.docker.internal:9013',
        'AGENTEVAL_ENVIRONMENT_ROOT':'/app/data/environments'}
    services={
        'db':{'image':'postgres:16','environment':{'POSTGRES_DB':'agenteval','POSTGRES_USER':'agenteval','POSTGRES_PASSWORD':password},'volumes':['postgres:/var/lib/postgresql/data'],
              'healthcheck':{'test':['CMD-SHELL','pg_isready -U agenteval'],'interval':'2s','timeout':'2s','retries':30}},
        'redis':{'image':'redis:7','command':['redis-server','--appendonly','yes'],'volumes':['redis:/data'],
                 'healthcheck':{'test':['CMD','redis-cli','ping'],'interval':'2s','timeout':'2s','retries':30}},
        'api':{'image':image,'environment':runtime,'ports':[f'127.0.0.1:{api_port}:8000'],'volumes':['environment:/app/data/environments'],
               'depends_on':{'db':{'condition':'service_healthy'},'redis':{'condition':'service_healthy'}},
               'healthcheck':{'test':['CMD','python','-c',"import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')"],'interval':'2s','timeout':'2s','retries':30}},
        'worker':{'image':image,'environment':runtime,'command':['python','-m','agenteval','worker'],'volumes':['environment:/app/data/environments'], 'depends_on':{'api':{'condition':'service_healthy'}}},
        'dispatcher':{'image':image,'environment':runtime,'command':['python','-m','agenteval','dispatch'],'depends_on':{'api':{'condition':'service_healthy'}}},
        'remote':{'image':image,'command':['python','-m','integrations.external.reliability_fixture','--state','/app/data/environments/remote'],
                  'volumes':['environment:/app/data/environments'],'ports':[f'127.0.0.1:{remote_port}:9015']}}
    config=stage/'compose.json'
    with os.fdopen(os.open(config,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600),'w',encoding='utf-8') as stream:
        json.dump({'services':services,'volumes':{'postgres':{},'redis':{},'environment':{}}},stream)
    empty=stage/'empty.env'; empty.write_text('')
    def dc(*args,timeout=120): return command(['docker','compose','--env-file',str(empty),'-f',str(config),'-p',project,*args],timeout)
    def wait(function,timeout=90):
        end=time.monotonic()+timeout
        while time.monotonic()<end:
            try:
                value=function()
                if value:return value
            except (httpx.HTTPError,KeyError,ValueError):pass
            time.sleep(.5)
        raise TimeoutError('STACK_CHECK_TIMEOUT')
    report={'commit':revision,'driver_script_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'archive_sha256':hashlib.sha256(raw).hexdigest(),'project':project,'checks':{},'status':'running',
            'limits':['Controlled remote fixture is not a real Agent','Real bridge protocol probes are reliability checks, not business scores or human acceptance']}
    owned=False
    try:
        assert not command(['docker','ps','-aq','--filter','label=com.docker.compose.project='+project]).strip()
        assert not command(['docker','volume','ls','-q','--filter','label=com.docker.compose.project='+project]).strip()
        print('Building fixed source and starting isolated Compose services',flush=True)
        command(['docker','build','--build-arg','SOURCE_REVISION='+revision,'-t',image,str(stage/'source')],timeout=1200,live=True)
        owned=True; dc('up','-d',timeout=180)
        with httpx.Client(base_url=f'http://127.0.0.1:{api_port}/api/v1/',headers={'Authorization':'Bearer '+token},timeout=15,trust_env=False) as api, httpx.Client(base_url=f'http://127.0.0.1:{remote_port}',timeout=25,trust_env=False) as remote:
            wait(lambda:api.get(f'http://127.0.0.1:{api_port}/health').status_code==200)
            def post(path,body):
                response=api.post(path,json=body); response.raise_for_status(); return response.json()
            def get(path):
                response=api.get(path); response.raise_for_status(); return response.json()
            project_row=post('projects',{'name':'External bridge full-stack reliability diagnosis'})
            agent=post('agents',{'project_id':project_row['id'],'name':'Controlled remote effect fixture','adapter_type':'http'})
            version=post(f"agents/{agent['id']}/versions",{'version':'1','configuration':{'endpoint':'http://remote:9015/execute','execution_control':'agenteval.remote.v1'},'effects':'unknown'})
            benchmark=post('benchmarks',{'project_id':project_row['id'],'name':'Remote state/recovery cases'})
            profile=post('profile-versions',{'project_id':project_row['id'],'name':'Independent reset verification','version':'1','environment':{'adapter_id':'sqlite.refund.v1'},'evaluators':[{'instance_id':'state','id':'state_assertion'}], 'execution':{'timeout_seconds':25,'max_retries':0}})
            def start_case(name,delay=0,profile_id=None):
                dataset=post(f"benchmarks/{benchmark['id']}/versions",{'version':name,'cases':[{'case_key':name,'input':{'order_id':name,'delay_seconds':delay},'assertions':{'state':{'checks':[{'path':'/refunds','expected':[{'order_id':name,'status':'requested'}]}]}}}]})
                return post('evaluations',{'agent_version_id':version['id'],'benchmark_version_id':dataset['id'],'profile_version_id':profile_id or profile['id']})
            def finished(run):return wait(lambda:(value if (value:=get(f"evaluations/{run['id']}/report"))['grading_status']=='completed' else None),120)
            def running_execution(run):
                return wait(lambda:next((i['target_id'] for i in get(f"evaluations/{run['id']}/work-items")['items'] if i['kind']=='execute' and i['status']=='running'),None))
            normal=start_case('normal')
            normal_report=finished(normal); assert normal_report['counts']['passed']==1
            execution=get('executions/'+normal_report['trials'][0]['execution_id'])
            assert execution['environment_evidence']['reset_status']=='verified'
            assert remote.get('/effects').json()[execution['id']]==1
            # Reconstruct the same operation identity; only correlation may change.
            original={'run_id':normal['id'],'trial_id':execution['trial_id'],'execution_id':execution['id'],'session_id':execution['id'],'case_key':'normal','input':{'order_id':'normal','delay_seconds':0},'tool_faults':[], 'trace_enabled':True,
                      'traceparent':'00-'+'a'*32+'-'+'b'*16+'-01','environment':{'adapter_id':'sqlite.refund.v1','database_path':'/app/data/environments/'+execution['id']+'.sqlite3'}}
            remote.post('/execute',json=original).raise_for_status()
            assert remote.get('/effects').json()[execution['id']]==1
            items=get(f"evaluations/{normal['id']}/work-items")['items']
            dc('exec','-T','dispatcher','python','-c',"from agenteval.tasks import work; "+';'.join(f"work.delay({i['id']!r})" for i in items))
            time.sleep(2); assert remote.get('/effects').json()[execution['id']]==1
            report['checks']['duplicate_delivery_and_reset']={'writes':1,'reset':'verified'}
            print('Checking Worker interruption while remote execution continues',flush=True)
            crash=start_case('worker-crash',delay=10)
            key=running_execution(crash)
            wait(lambda:remote.get('/executions/'+key).status_code==200)
            dc('kill','-s','SIGKILL','worker')
            wait(lambda:remote.get('/executions/'+key).json().get('state')=='completed',40)
            dc('start','worker')
            crash_report=finished(crash)
            assert crash_report['counts']['unknown']==1
            assert remote.get('/effects').json()[key]==1
            report['checks']['worker_interruption']={'platform_verdict':'unknown','remote_state':'completed','writes':1,'automatic_reexecution':False}
            print('Checking API/database/Redis restart with queued work',flush=True)
            dc('stop','worker','dispatcher')
            queued=start_case('queued-restart')
            dc('restart','db','redis')
            db_container=dc('ps','-q','db').strip()
            wait(lambda:command(['docker','inspect','--format','{{.State.Health.Status}}',db_container]).strip()=='healthy')
            dc('restart','api')
            wait(lambda:api.get(f'http://127.0.0.1:{api_port}/health').status_code==200)
            dc('start','worker','dispatcher')
            assert finished(queued)['counts']['passed']==1
            report['checks']['dependency_restart']='passed'
            short=post('profile-versions',{'project_id':project_row['id'],'name':'Remote cancellation','version':'1','evaluators':[{'instance_id':'protocol','id':'json_schema','config':{'schema':{'type':'object'}}}],'execution':{'timeout_seconds':1,'max_retries':0}})
            cancelled=start_case('cancelled-before-write',delay=10,profile_id=short['id'])
            cancelled_report=finished(cancelled)
            cancelled_execution=get('executions/'+cancelled_report['trials'][0]['execution_id'])
            control=cancelled_execution['error']['remote_control']
            assert control['cleanup_acknowledged'] and control['state']=='cancelled_confirmed' and not control['safe_to_retry']
            assert cancelled_execution['id'] not in remote.get('/effects').json()
            report['checks']['cancel_confirmed_no_write']=control
            if args.real_bridges:
                report['checks']['real_bridges']=[]
                for kind,port in [('researcher',9012),('browser',9013)]:
                    with httpx.Client(trust_env=False) as observer:
                        health=observer.get(f'http://127.0.0.1:{port}/health').raise_for_status().json()
                    task='Using supplied documents, summarize FastAPI dependency injection and production deployment with citations.'
                    session=uuid4().hex
                    if kind=='browser': task=f'Open http://127.0.0.1:9014/s/{session}/ in the browser and save fastapi-features.md once.'
                    real_agent=post('agents',{'project_id':project_row['id'],'name':'Real '+kind+' recovery probe','adapter_type':'http'})
                    real_version=post(f"agents/{real_agent['id']}/versions",{'version':'1','configuration':{'endpoint':f'http://host.docker.internal:{port}/execute','execution_control':'agenteval.remote.v1','expected_model':health['model']},'effects':'unknown'})
                    real_dataset=post(f"benchmarks/{benchmark['id']}/versions",{'version':'real-'+kind,'cases':[{'case_key':'real-'+kind,'input':{'task':task},'assertions':{}}]})
                    real_profile=post('profile-versions',{'project_id':project_row['id'],'name':'Real bridge protocol reliability only '+kind,'version':'1','evaluators':[{'instance_id':'protocol_only','id':'json_schema','config':{'actual_path':'/output/answer','schema':{'type':'string','minLength':10}}}],'execution':{'timeout_seconds':300,'max_retries':0}})
                    real_run=post('evaluations',{'agent_version_id':real_version['id'],'benchmark_version_id':real_dataset['id'],'profile_version_id':real_profile['id']})
                    real_report=wait(lambda:(value if (value:=get(f"evaluations/{real_run['id']}/report"))['grading_status']=='completed' else None),330)
                    real_execution=get('executions/'+real_report['trials'][0]['execution_id'])
                    assert real_execution['status']=='completed'
                    with httpx.Client(trust_env=False) as observer:
                        journal=observer.get(f"http://127.0.0.1:{port}/executions/{real_execution['id']}").raise_for_status().json()
                        assert journal['state']=='completed'
                        saved=None
                        if kind=='browser':
                            state=observer.get(f'http://127.0.0.1:9014/s/{session}/state').raise_for_status().json()
                            assert state['saved']==['fastapi-features.md']; saved=state
                            observer.delete(f'http://127.0.0.1:9014/s/{session}/state').raise_for_status()
                    report['checks']['real_bridges'].append({'agent':kind,'model':real_execution['response']['runtime']['model'],'bridge_adapter_sha256':real_execution['response']['runtime']['adapter_sha256'],'source_revision':real_execution['response']['runtime']['source_revision'],'run_id':real_run['id'],'execution_id':real_execution['id'],'platform_execution':'completed','remote_state':journal['state'],'independent_state_probe':saved,'business_acceptance':'not_evaluated_in_reliability_probe'})
                    if kind=='researcher':
                        print('Checking Worker interruption during real Researcher execution',flush=True)
                        interrupted=post('evaluations',{'agent_version_id':real_version['id'],'benchmark_version_id':real_dataset['id'],'profile_version_id':real_profile['id']})
                        remote_key=running_execution(interrupted)
                        with httpx.Client(trust_env=False,timeout=30) as observer:
                            wait(lambda:observer.get(f'http://127.0.0.1:{port}/executions/{remote_key}').status_code==200)
                            dc('kill','-s','SIGKILL','worker')
                            wait(lambda:observer.get(f'http://127.0.0.1:{port}/executions/{remote_key}').json().get('state')=='completed',300)
                            dc('start','worker')
                            interrupted_report=finished(interrupted)
                            assert interrupted_report['counts']['unknown']==1 and interrupted_report['attempts']==1
                            lost_execution=get('executions/'+remote_key)
                            replay={'run_id':interrupted['id'],'trial_id':lost_execution['trial_id'],'execution_id':remote_key,'session_id':remote_key,'case_key':'real-'+kind,'input':{'task':task},'trace_enabled':True,'tool_faults':[], 'traceparent':'00-'+'a'*32+'-'+'b'*16+'-01'}
                            first=observer.post(f'http://127.0.0.1:{port}/execute',json=replay).raise_for_status().json()
                            second=observer.post(f'http://127.0.0.1:{port}/execute',json=replay).raise_for_status().json()
                            assert first==second and first.get('trace_spans')
                        report['checks']['real_researcher_worker_interruption']={'platform_verdict':'unknown','remote_state':'completed','attempts':1,'cached_replay_identical':True,'remote_execution_id':remote_key,'automatic_reexecution':False}
            report['status']='passed'
    except BaseException as exc:
        report['status']='failed'; report['failure_type']=type(exc).__name__
        raise
    finally:
        (output/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
        if owned:
            dc('down','--remove-orphans')  # Preserve all volumes for investigation.
        print('Evidence: '+str(output/'report.json'),flush=True)


if __name__=='__main__':main()
