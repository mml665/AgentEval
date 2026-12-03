"""Export public/synthetic diagnostic evidence; no credentials or database backups."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path

from dotenv import dotenv_values
import httpx


def export(state, output, base_url='http://127.0.0.1:8011'):
    output=Path(output); output.mkdir(parents=True,exist_ok=False)
    resources=json.loads((Path(state)/'resources.json').read_text(encoding='utf-8'))
    token=dotenv_values('.env')['AGENTEVAL_API_TOKEN']
    runs=[]
    with httpx.Client(base_url=base_url+'/api/v1/',headers={'Authorization':'Bearer '+token},trust_env=False,timeout=30) as client:
        def get(path):return client.get(path).raise_for_status().json()
        for kind,resource in resources.items():
            workspace=get('workspace/'+resource['project_id']+'?limit=100')
            for row in workspace['runs']:
                run=get('evaluations/'+row['id']); report=get(f"evaluations/{run['id']}/report")
                if report['grading_status']!='completed':raise ValueError('Wait for all diagnostic grading to finish')
                cases=get('benchmark-versions/'+run['benchmark_version_id']+'/cases?limit=100')['items']
                records=[]
                for trial in report['trials']:
                    execution=get('executions/'+trial['execution_id'])
                    records.append({'trial':trial,'execution':execution,'trace':get('executions/'+execution['id']+'/trace')})
                runs.append({'agent':kind,'run':run,'report':report,'cases':cases,'records':records,
                             'results':get(f"evaluations/{run['id']}/results?limit=100")})
    raw=json.dumps({'runs':runs},ensure_ascii=False).encode()
    with gzip.open(output/'runs.json.gz','wb') as stream:stream.write(raw)
    summary={'source':'Development runs; not independently labelled acceptance',
             'run_revision':'Uncommitted development working tree; later delivery commit is not the run commit. Loaded service hashes are in individual execution runtime.',
             'compressed_artifact_sha256':hashlib.sha256((output/'runs.json.gz').read_bytes()).hexdigest(),
             'runs':[{'agent':r['agent'],'run_id':r['run']['id'],'counts':r['report']['counts'],
                      'cases':[{'case_key':x['trial']['case_key'],'verdict':x['trial']['verdict'],'execution_id':x['execution']['id'],'channels':x['trace']['channels']} for x in r['records']]} for r in runs],
             'limits':['No independent human labels','Run counts/repetitions are not independent task counts','Failed and unknown results retained']}
    (output/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
    print('Exported',len(runs),'runs with trace and frozen grading evidence')
    return runs


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state',required=True); parser.add_argument('--output',required=True);parser.add_argument('--base-url',default='http://127.0.0.1:8011')
    a=parser.parse_args();export(a.state,a.output,a.base_url)
