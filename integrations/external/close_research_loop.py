"""Developer Issue/regression workflow over already executed, compatible real SDK runs."""
import argparse
import json
from pathlib import Path
import sqlite3

from integrations.external.workspace import settings, create_app, TestClient


def run(source,output,env_file):
    source,root=Path(source).resolve(),Path(output).resolve();root.mkdir(parents=True,exist_ok=False)
    with sqlite3.connect(source/'platform.db') as original,sqlite3.connect(root/'platform.db') as copied:
        original.backup(copied)
    baseline=json.loads(next(source.glob('researcher-focused_baseline-*.json')).read_text(encoding='utf-8'))['run']
    candidate=json.loads(next(source.glob('researcher-focused_candidate-*.json')).read_text(encoding='utf-8'))['run']
    config=settings(root,env_file);events=[]
    with TestClient(create_app(config),headers={'Authorization':'Bearer '+config.api_token}) as client:
        def post(path,body):
            response=client.post('/api/v1/'+path,json=body);response.raise_for_status();value=response.json()
            events.append({'operation':path,'result':value});return value
        def get(path,**params):return client.get('/api/v1/'+path,params=params).raise_for_status().json()
        before=get(f"evaluations/{baseline['id']}/report")
        issue=post('quality/issues/import',{'grading_batch_id':baseline['grading_batch_id']})['items'][0]
        for status in ('confirmed','fix_in_progress','ready_for_retest'):
            issue=post(f"quality/issues/{issue['id']}/update",{'expected_revision':issue['revision'],'status':status,
                'owner':'Acceptance developer diagnostic','confirmed_cause':'Developer diagnosis: keyword baseline omitted required deployment content; preserving all fixed documents produced a compatible passing real SDK run. Independent human root-cause review remains pending.',
                'note':'Development automation only; not independent human review.'})
        issue=post(f"quality/issues/{issue['id']}/scope",{'expected_revision':issue['revision'],'version_ids':[baseline['agent_version_id'],candidate['agent_version_id']],'note':'Explicit development candidate scope'})
        def gate(base,cand):return get('quality/ci-gate',project_id=baseline['project_id'],baseline_batch_id=base,candidate_batch_id=cand)
        blocked=gate(candidate['grading_batch_id'],baseline['grading_batch_id'])
        issue=post(f"quality/issues/{issue['id']}/retest",{'expected_revision':issue['revision'],'grading_batch_id':candidate['grading_batch_id'],'note':'Compatible real SDK execution already completed against the exact same frozen development case and profile; no replay substituted.'})
        regression=post(f"quality/issues/{issue['id']}/regression-case",{})
        ready=gate(baseline['grading_batch_id'],candidate['grading_batch_id'])
        post(f"evaluations/{candidate['id']}/regrade",{})
        insufficient=gate(baseline['grading_batch_id'],candidate['grading_batch_id'])
        after=get(f"evaluations/{baseline['id']}/report")
        assert issue['status']=='resolved' and before==after
        assert [blocked['status'],ready['status'],insufficient['status']]==['blocked','ready','insufficient']
        result={'kind':'real_research_developer_issue_and_regression','source_database':'Offline backup of development workspace; original unchanged',
                'issue_status':issue['status'],'gates':{'broken_candidate':blocked,'compatible_passing_retest':ready,'stale_batch_after_regrade':insufficient},
                'baseline_report_unchanged':True,'regression_case':regression,'events':events,
                'limits':['Reuses two actual SDK executions; not new independent business samples','Developer confirmation, not independent human root-cause adjudication','Development gate ready is not production release approval']}
        (root/'report.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps({'issue':issue['status'],'gates':[blocked['status'],ready['status'],insufficient['status']]}))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('source','output','env-file'):p.add_argument('--'+name,required=True)
    a=p.parse_args();run(a.source,a.output,a.env_file)
