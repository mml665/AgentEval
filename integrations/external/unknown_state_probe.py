"""Real browser + intentionally unavailable independent observer, in diagnostic workspace."""
import argparse
import json
from pathlib import Path
import time
from uuid import uuid4

from dotenv import dotenv_values
import httpx
from integrations.external.development_cases import browser_cases


def run(state,output):
    resources=json.loads((Path(state)/'resources.json').read_text(encoding='utf-8'))['browser']
    token=dotenv_values('.env')['AGENTEVAL_API_TOKEN']
    root=Path(output);root.mkdir(parents=True,exist_ok=False)
    with httpx.Client(base_url='http://127.0.0.1:8011/api/v1/',headers={'Authorization':'Bearer '+token},trust_env=False,timeout=30) as client:
        def post(path,body):return client.post(path,json=body).raise_for_status().json()
        benchmark=post('benchmarks',{'project_id':resources['project_id'],'name':'Independent observer fault diagnostic'})
        case=browser_cases()[0];case['case_key']='observer-unavailable';case['tags'].append('controlled_observer_fault')
        version=post(f"benchmarks/{benchmark['id']}/versions",{'version':'development-1','cases':[case]})
        run=post('evaluations',{**resources['candidate'],'benchmark_version_id':version['id']})
        end=time.monotonic()+300
        while True:
            report=client.get(f"evaluations/{run['id']}/report").raise_for_status().json()
            if report['grading_status']=='completed':break
            if time.monotonic()>end:raise TimeoutError('Observer diagnostic still running; do not retry blindly')
            time.sleep(1)
        trial=report['trials'][0];execution=client.get('executions/'+trial['execution_id']).raise_for_status().json()
        assert execution['status']=='completed' and trial['verdict']=='unknown'
        assert execution['environment_evidence']['status']=='unavailable'
        result={'kind':'real_browser_unavailable_observer','run':run,'report':report,'execution':execution,
                'results':client.get(f"evaluations/{run['id']}/results").raise_for_status().json(),
                'limits':['Controlled observer outage, not an independent human business sample','Later cleanup must not rewrite the unavailable evidence or original score']}
        (root/'report.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps({'execution':execution['status'],'verdict':trial['verdict'],'observer':'unavailable','execution_id':execution['id']}))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--state',required=True);p.add_argument('--output',required=True)
    a=p.parse_args();run(a.state,a.output)
