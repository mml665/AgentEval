import json
import pytest

from agenteval.contracts import digest
from test_judge import client, judge_server


def test_judge_uses_only_platform_persisted_state(client, judge_server):
    def post(path, body):
        response=client.post('/api/v1/'+path,json=body)
        assert response.status_code in (201,202), response.text
        return response.json()
    project=post('projects',{'name':'Independent state in Judge'})
    agent=post('agents',{'project_id':project['id'],'name':'Real isolated SQLite plugin','adapter_type':'python'})
    av=post(f"agents/{agent['id']}/versions",{'version':'1','configuration':{'plugin_id':'example.refund.python'},'capabilities':['tool_calls','workflow_steps']})
    bm=post('benchmarks',{'project_id':project['id'],'name':'One refund'})
    bv=post(f"benchmarks/{bm['id']}/versions",{'version':'1','cases':[{'case_key':'one','input':{'order_id':'1001'},'assertions':{'expected_output':{'order_id':'1001','status':'requested'}}}]})
    profile=post('profile-versions',{'project_id':project['id'],'name':'State-grounded Judge','version':'1','environment':{'adapter_id':'sqlite.refund.v1'},
        'evaluators':[{'instance_id':'judge','id':'llm_judge','config':{'include_environment_state':True,'rubric':'Use independent state'}}]})
    run=post('evaluations',{'agent_version_id':av['id'],'benchmark_version_id':bv['id'],'profile_version_id':profile['id']})
    assert client.get(f"/api/v1/evaluations/{run['id']}/report").json()['counts']['passed']==1
    evidence=json.loads(judge_server['requests'][0]['messages'][1]['content'])['independent_environment']
    assert evidence['source']=='independent_environment_adapter'
    assert evidence['state_hash']==digest(evidence['state'])
    assert evidence['state']['refunds']==[{'order_id':'1001','status':'requested'}]


def test_unknown_environment_never_sent_as_independent_evidence(client, setup_run, judge_server):
    setup=setup_run
    profile=setup['post']('profile-versions',{'project_id':setup['project']['id'],'name':'Missing independent state','version':'1',
        'evaluators':[{'instance_id':'judge','id':'llm_judge','config':{'include_environment_state':True,'rubric':'Check independently observed state'}}]})
    run=setup['post']('evaluations',{**setup['body'],'profile_version_id':profile['id']})
    report=client.get(f"/api/v1/evaluations/{run['id']}/report").json()
    assert report['counts']['unknown']==2
    assert judge_server['requests']==[]


def test_fault_lab_separates_trigger_failure_and_missing_evidence(tmp_path):
    from integrations.external.fault_lab import run
    result=run(tmp_path/'fault-lab')
    assert not result['false_positives'] and not result['misses']
    assert len(result['unknowns'])==1 and len(result['trigger_failures'])==1
    assert len([r for r in result['records'] if r['fault_triggered'] is True])==7


def test_independent_review_requires_distinct_complete_reviewers():
    from copy import deepcopy
    import pytest
    from integrations.external.review_packet import consensus
    a={'packet_sha256':'fixed','reviewer_id':'human-a','independent_review_attested':True,'labels':[{'blind_id':'one','label':'passed','rationale':'Reviewed source'}]}
    b=deepcopy(a)
    with pytest.raises(ValueError,match='distinct'):consensus(a,b,'fixed',['one'])
    b['reviewer_id']='human-b'
    with pytest.raises(ValueError,match='Full frozen'):consensus(a,b,'fixed',['one','missing'])
    b['labels'][0]['label']='failed'
    result=consensus(a,b,'fixed',['one'])
    assert result['agreement_rate']==0 and result['requires_adjudication']==['one']


@pytest.mark.parametrize('code',['HTTP_REMOTE_OUTCOME_UNKNOWN','HTTP_MODEL_VERSION_MISMATCH'])
def test_remote_quota_error_is_unknown_not_an_incorrect_business_answer(client,setup_run,monkeypatch,code):
    from agenteval.adapters import AgentFailure
    async def unavailable(*args,**kwargs):
        raise AgentFailure('Remote outcome unavailable',{'status':'outcome_unknown','output':{'error':{'type':'TerminalModelFailure'}}},code=code)
    monkeypatch.setattr('agenteval.adapters.invoke',unavailable)
    run=setup_run['post']('evaluations',setup_run['body'])
    report=client.get(f"/api/v1/evaluations/{run['id']}/report").json()
    assert report['counts']['unknown']==2 and report['counts']['failed']==0
    scores=client.get(f"/api/v1/evaluations/{run['id']}/results").json()['items']
    assert all(s['result']['grading_status']=='missing_evidence' for s in scores)


def test_human_comparison_preserves_unknown_ratings_in_coverage(tmp_path):
    import gzip
    from integrations.external.review_packet import compare_judge
    scores=[{'execution_id':key,'batch_id':'batch','instance_id':'judge','result':{'evaluator_id':'llm_judge','grading_status':status,'passed':passed}}
            for key,status,passed in [('one','scored',True),('two','missing_evidence',None)]]
    artifact=tmp_path/'runs.gz'
    with gzip.open(artifact,'wt',encoding='utf-8') as stream:json.dump({'runs':[{'results':{'items':scores}}]},stream)
    mapping={key:{'execution_id':key,'grading_batch_id':'batch'} for key in ('one','two')}
    result=compare_judge({'consensus':[{'blind_id':key,'label':'passed'} for key in mapping]},mapping,artifact)
    assert result['judge_instances']['judge']['rating_coverage']==.5
    assert result['judge_instances']['judge']['agreement_including_unknown_model']==.5
