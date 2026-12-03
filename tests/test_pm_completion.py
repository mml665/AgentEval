import json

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
