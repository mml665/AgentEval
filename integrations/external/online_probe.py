"""Explicit alternative public source host; preserves the failed raw-host experiment."""
import argparse
import json
from pathlib import Path
import time

from dotenv import dotenv_values
import httpx
from integrations.external.development_cases import research_cases


def run(state,reference_root,output,case_key='online-github-fixed-commit'):
    resource=json.loads((Path(state)/'resources.json').read_text(encoding='utf-8'))['researcher']
    root=Path(output);root.mkdir(parents=True,exist_ok=False)
    with httpx.Client(base_url='http://127.0.0.1:8011/api/v1/',headers={'Authorization':'Bearer '+dotenv_values('.env')['AGENTEVAL_API_TOKEN']},trust_env=False,timeout=30) as client:
        def post(path,body):return client.post(path,json=body).raise_for_status().json()
        benchmark=post('benchmarks',{'project_id':resource['project_id'],'name':'Online fixed-commit source transport compatibility'})
        case=next(c for c in research_cases(reference_root) if c['case_key']==case_key)
        dataset=post(f"benchmarks/{benchmark['id']}/versions",{'version':'development-1','cases':[case]})
        run=post('evaluations',{**resource['candidate'],'benchmark_version_id':dataset['id']})
        end=time.monotonic()+330
        while True:
            report=client.get(f"evaluations/{run['id']}/report").raise_for_status().json()
            if report['grading_status']=='completed':break
            if time.monotonic()>end:raise TimeoutError('Online probe still running; inspect before retry')
            time.sleep(1)
        executions=[client.get('executions/'+t['execution_id']).raise_for_status().json() for t in report['trials']]
        result={'kind':'explicit_online_public_host_compatibility','run':run,'report':report,'executions':executions,
                'results':client.get(f"evaluations/{run['id']}/results").raise_for_status().json(),
                'case':case_key,
                'limits':['Original raw-host DNS failure retained','Discovery probe has no independently reviewed frozen source reference, so business verdict must remain unknown','Not an additional independently human-labelled business sample']}
        (root/'report.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps({'counts':report['counts'],'fetch_events':[(e['event'],e['fields'].get('content_length')) for x in executions for e in (x.get('response') or {}).get('runtime',{}).get('observer_events',[]) if e['event'].startswith('fetch_')]}))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('state','reference-root','output'):p.add_argument('--'+name,required=True)
    p.add_argument('--case',choices=['online-github-fixed-commit','online-search'],default='online-github-fixed-commit')
    a=p.parse_args();run(a.state,a.reference_root,a.output,a.case)
