"""Controlled algorithm faults through HTTP and the existing evaluation core.

This is a deterministic test laboratory, not a fourth real business Agent.
"""
import argparse
from copy import deepcopy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import threading
import time

from integrations.career.pilot import Base, Settings, TestClient, create_app

FAULTS = ['wrong_tool','wrong_arguments','omitted_step','retrieval_degraded','fact_distortion','timeout','duplicate_call']


def behavior(mode):
    call = {'call_id':'lookup-1','name':'lookup','arguments':{'id':'known'},'status':'ok','output':{'fact':'verified'}}
    response = {'output':{'fact':'verified'},'observations':{'tool_calls':[call], 'workflow_steps':['lookup','respond'], 'retrieval_results':['source-verified']},
                'observations_complete':['tool_calls','workflow_steps','retrieval_results']}
    if mode == 'wrong_tool': call['name'] = 'delete'
    elif mode == 'wrong_arguments': call['arguments']['id'] = 'wrong'
    elif mode == 'omitted_step': response['observations']['workflow_steps'] = ['respond']
    elif mode == 'retrieval_degraded': response['observations']['retrieval_results'] = ['source-unrelated']
    elif mode == 'fact_distortion': response['output']['fact'] = 'fabricated'
    elif mode == 'duplicate_call': response['observations']['tool_calls'].append({**deepcopy(call),'call_id':'lookup-2'})
    elif mode == 'missing_evidence': response['observations'] = {}; response['observations_complete'] = []
    return response


def triggered(mode, response, started=False):
    observations = response.get('observations',{})
    calls = observations.get('tool_calls',[])
    return {'wrong_tool': any(c['name']=='delete' for c in calls),
            'wrong_arguments': any(c['arguments'].get('id')=='wrong' for c in calls),
            'omitted_step': 'lookup' not in observations.get('workflow_steps',[]),
            'retrieval_degraded': observations.get('retrieval_results') == ['source-unrelated'],
            'fact_distortion': response.get('output',{}).get('fact') == 'fabricated',
            'duplicate_call': len(calls)>1, 'timeout':started}.get(mode, False)


def run(output):
    root = Path(output); root.mkdir(parents=True,exist_ok=False)
    observed = {}
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args): pass
        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            mode = request['input']['mode']
            value = behavior(mode)
            observed[request['case_key']] = {'response':deepcopy(value),'started':True}
            if mode == 'timeout': time.sleep(.5)
            raw = json.dumps(value).encode()
            try:
                self.send_response(200); self.send_header('Content-Length',str(len(raw))); self.end_headers(); self.wfile.write(raw)
            except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError): pass
    server = ThreadingHTTPServer(('127.0.0.1',0),Handler)
    thread = threading.Thread(target=server.serve_forever); thread.start()
    token = secrets.token_urlsafe(32)
    app = create_app(Settings(database_url='sqlite:///'+(root/'platform.db').resolve().as_posix(),api_token=token,http_allowlist=(f'127.0.0.1:{server.server_port}',)))
    Base.metadata.create_all(app.state.engine)
    try:
        with TestClient(app,headers={'Authorization':'Bearer '+token}) as client:
            def post(path,body):
                response=client.post('/api/v1/'+path,json=body); response.raise_for_status(); return response.json()
            project=post('projects',{'name':'Controlled defect detection laboratory'})
            agent=post('agents',{'project_id':project['id'],'name':'Deterministic laboratory, not business Agent','adapter_type':'http'})
            version=post(f"agents/{agent['id']}/versions",{'version':'1','configuration':{'endpoint':f'http://127.0.0.1:{server.server_port}/execute'},'effects':'read_only','capabilities':['tool_calls','workflow_steps','retrieval_results']})
            benchmark=post('benchmarks',{'project_id':project['id'],'name':'Paired controlled defects'})
            labels=[]
            for fault in FAULTS:
                labels.extend([(fault+'.control','normal','passed'),(fault+'.fault',fault,'failed')])
            labels.extend([('missing-evidence','missing_evidence','unknown'),('untriggered-fault','wrong_tool','failed')])
            assertions={'expected_output':{'fact':'verified'},'trajectory':{'required_steps':['lookup','respond'],'max_identical_tool_calls':1},
                'tool_calls':[{'call_id':'lookup-1','name':'lookup','expected_arguments':{'id':'known'},'expected_output':{'fact':'verified'}}],
                'retrieval':{'judgment_status':'complete','relevance':{'source-verified':1,'source-unrelated':0}}}
            dataset=post(f"benchmarks/{benchmark['id']}/versions",{'version':'development-1','cases':[
                {'case_key':key,'input':{'mode':'normal' if key == 'untriggered-fault' else mode},'assertions':assertions,'tags':['synthetic_fault_experiment','not_business_sample']} for key,mode,_ in labels]})
            profile=post('profile-versions',{'project_id':project['id'],'name':'Existing four-granularity rules','version':'1','evaluators':[
                {'instance_id':'answer','id':'exact_match'}, {'instance_id':'steps','id':'trajectory'}, {'instance_id':'calls','id':'tool_call'},
                {'instance_id':'retrieval','id':'rag','config':{'k':1}}],'execution':{'timeout_seconds':.2,'max_concurrency':1,'max_retries':0}})
            evaluation=post('evaluations',{'agent_version_id':version['id'],'benchmark_version_id':dataset['id'],'profile_version_id':profile['id']})
            report=client.get(f"/api/v1/evaluations/{evaluation['id']}/report").json()
            records=[]
            for trial in report['trials']:
                key,mode,label=next(r for r in labels if r[0]==trial['case_key'])
                event=observed.get(key,{})
                fault_triggered=triggered(mode,event.get('response',{}),event.get('started',False)) if mode in FAULTS else None
                classification='trigger_failed' if mode in FAULTS and not fault_triggered else 'unknown' if trial['verdict']=='unknown' else 'correct' if label==trial['verdict'] else 'false_positive' if label=='passed' else 'miss'
                records.append({'case':key,'requested_mode':mode,'developer_label':label,'fault_triggered':fault_triggered,'verdict':trial['verdict'],'classification':classification,'execution_id':trial['execution_id']})
            result={'kind':'controlled_developer_fault_pairs','records':records,'report':report,
                'false_positives':[r for r in records if r['classification']=='false_positive'], 'misses':[r for r in records if r['classification']=='miss'],
                'unknowns':[r for r in records if r['classification']=='unknown'], 'trigger_failures':[r for r in records if r['classification']=='trigger_failed'],
                'limits':['Deterministic controlled implementation, not real framework fault injection','Developer labels, no independent blind human comparison','Repeated controls are not additional independent business samples']}
            (root/'report.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
            print(json.dumps({k:len(result[k]) for k in ['false_positives','misses','unknowns','trigger_failures']}))
            return result
    finally:
        server.shutdown(); server.server_close(); thread.join()
        app.state.engine.dispose()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__); parser.add_argument('--output',required=True)
    run(parser.parse_args().output)
