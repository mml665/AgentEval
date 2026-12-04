from uuid import uuid4
from test_team_security import team, resources


def source_failure(client,setup_run):
    post=setup_run['post']
    bad=post(f"agents/{setup_run['agent']['id']}/versions",{'version':'broken','configuration':{'plugin_id':'example.order.v2'},'capabilities':setup_run['version']['capabilities']})
    run=post('evaluations',{**setup_run['body'],'agent_version_id':bad['id']})
    report=client.get(f"/api/v1/evaluations/{run['id']}/report").json()
    row=next(t for t in report['trials'] if t['verdict']=='failed')
    return run,row


def review(client,execution,batch,verdict,**extra):
    body={'grading_batch_id':batch,'request_key':str(uuid4()),'status':'submitted','verdict':verdict,
          'reason':'自动开发测试确认记录，不作为独立人工标签。','origin':'development_automation',**extra}
    r=client.post(f'/api/v1/repair/executions/{execution}/reviews',json=body)
    assert r.status_code==200,r.text
    return r.json(),body


def test_persisted_failure_review_case_version_real_retest_compare_and_resolve(client,setup_run):
    run,row=source_failure(client,setup_run);e=row['execution_id'];batch=run['grading_batch_id']
    def post(path,body):
        r=client.post('/api/v1/'+path,json=body);assert r.status_code in (200,202),r.text;return r.json()
    original=client.get(f"/api/v1/evaluations/{run['id']}").json()['manifest_hash']
    opinion,body=review(client,e,batch,'failed')
    assert post(f'repair/executions/{e}/reviews',body)['id']==opinion['id']
    issue=post(f'repair/executions/{e}/issue',{'grading_batch_id':batch,'review_id':opinion['id'],'title':'订单状态错误'})
    draft_body={'grading_batch_id':batch,'title':'订单状态回归','issue_id':issue['id'],'reuse_source_assertions':True,'expected_behavior':'查询应返回已冻结订单状态，不使用实际失败输出作为标准答案。'}
    draft=post(f'repair/executions/{e}/draft',draft_body)
    assert client.post(f"/api/v1/repair/drafts/{draft['id']}/publish",json={'expected_revision':draft['revision']}).status_code==422
    draft=post(f'repair/executions/{e}/draft',{**draft_body,'expected_revision':draft['revision'],'expected_confirmed':True})
    draft=post(f"repair/drafts/{draft['id']}/publish",{'expected_revision':draft['revision']})
    assert draft['published_version_id']!=setup_run['benchmark_version']['id']
    ready=post(f"repair/drafts/{draft['id']}/ready",{'expected_revision':draft['revision'],'change_note':'自动开发测试：使用已部署正确版本进行真实插件调用复测。'})
    draft=ready['draft'];assert ready['issue']['status']=='ready_for_retest'
    preview=client.get(f"/api/v1/repair/drafts/{draft['id']}/retest-preview",params={'agent_version_id':setup_run['version']['id']}).json()
    payload={'agent_version_id':setup_run['version']['id'],'preview_hash':preview['preview_hash'],'request_key':str(uuid4()),'acknowledged':True}
    result=post(f"repair/drafts/{draft['id']}/retest",payload)
    assert result['id']!=run['id']
    assert post(f"repair/drafts/{draft['id']}/retest",payload)['id']==result['id']
    detail=client.get(f'/api/v1/repair/executions/{e}',params={'grading_batch_id':batch}).json()
    assert detail['candidates'] and detail['draft']['retest_run_id']==result['id']
    for candidate in detail['candidates']:review(client,candidate['execution_id'],candidate['batch_id'],'passed')
    compared=post(f"repair/drafts/{draft['id']}/compare",{'expected_revision':detail['draft']['revision'],'name':'订单修复回归','change_note':'保留评分定义与源用例，比较错误版本和正确版本。'})
    assert compared['report']['paired_cases']
    candidate=detail['candidates'][0]
    review(client,candidate['execution_id'],candidate['batch_id'],'unknown')
    blocked=client.post(f"/api/v1/repair/drafts/{draft['id']}/verify",json={'expected_revision':compared['draft']['revision'],'note':'候选证据不足时不能关闭问题，即使自动评分通过。'})
    assert blocked.status_code==409 and blocked.json()['detail']['code']=='CANDIDATE_REVIEW_REQUIRED'
    review(client,candidate['execution_id'],candidate['batch_id'],'passed')
    verified=post(f"repair/drafts/{draft['id']}/verify",{'expected_revision':compared['draft']['revision'],'note':'自动开发测试已核对原始失败与本次真实复测的执行证据。'})
    assert verified['issue']['status']=='resolved'
    assert verified['formal_acceptance']=='not_assessed'
    second=post(f"repair/drafts/{draft['id']}/retest",{**payload,'request_key':str(uuid4())})
    assert second['id']!=result['id']
    assert post(f"repair/drafts/{draft['id']}/retest",payload)['id']==result['id']
    fresh=client.get(f'/api/v1/repair/executions/{e}',params={'grading_batch_id':batch}).json()
    assert fresh['draft']['retest_run_id']==second['id'] and fresh['comparison'] is None
    assert fresh['draft']['comparison_id'] is None
    newer=post(f"repair/drafts/{draft['id']}/compare",{'expected_revision':fresh['draft']['revision'],'name':'第二次真实复测','change_note':'重复复测必须绑定新运行，不复用旧报告。'})
    assert newer['id']!=compared['id'] and newer['report']['candidate']['run_id']==second['id']
    assert client.get(f"/api/v1/regressions/{compared['id']}").status_code==200
    review(client,candidate['execution_id'],candidate['batch_id'],'unknown')
    context=client.get(f'/api/v1/repair/executions/{e}',params={'grading_batch_id':batch}).json()
    assert context['issue']['status']=='ready_for_retest'

    assert client.get(f"/api/v1/evaluations/{run['id']}").json()['manifest_hash']==original


def test_blank_draft_and_unknown_review_cannot_confirm_issue(client,setup_run):
    run,row=source_failure(client,setup_run);e=row['execution_id'];b=run['grading_batch_id']
    blank={'grading_batch_id':b,'request_key':str(uuid4()),'status':'submitted'}
    assert client.post(f'/api/v1/repair/executions/{e}/reviews',json=blank).status_code==422
    unknown,_=review(client,e,b,'unknown')
    r=client.post(f'/api/v1/repair/executions/{e}/issue',json={'grading_batch_id':b,'review_id':unknown['id'],'title':'未证实问题'})
    assert r.status_code==422


def test_repair_routes_enforce_project_and_readonly_permissions(team):
    t=team;a=resources(t,t['a']);e=a['execution_id'];batch=a['run']['grading_batch_id']
    assert t['outsider']['client'].get(f'/api/v1/repair/executions/{e}',params={'grading_batch_id':batch}).status_code==404
    assert t['reader']['client'].get(f'/api/v1/repair/executions/{e}',params={'grading_batch_id':batch}).status_code==200
    r=t['reader']['client'].post(f'/api/v1/repair/executions/{e}/reviews',json={'grading_batch_id':batch,'request_key':str(uuid4())})
    assert r.status_code==403


def test_summary_filters_page_and_source_batch_binding(client,setup_run):
    from sqlalchemy import select
    from agenteval.db import TrialAssessment, Execution
    run,row=source_failure(client,setup_run)
    path=f"/api/v1/evaluations/{run['id']}/story"
    failed=client.get(path,params={'case_filter':'failed','limit':1,'summaries_only':True}).json()
    assert failed['total']>=1 and len(failed['items'])==1
    assert failed['items'][0]['actual'] is None and failed['items'][0]['task']=={}
    with client.app.state.sessions() as session:
        assessment=session.scalar(select(TrialAssessment).where(TrialAssessment.batch_id==run['grading_batch_id'],TrialAssessment.selected_execution_id==row['execution_id']))
        assessment.verdict='unknown'
        session.get(Execution,row['execution_id']).status='timed_out'
        session.commit()
    unknown=client.get(path,params={'case_filter':'unknown'}).json()
    assert row['execution_id'] in {r['execution_id'] for r in unknown['items']}
    errors=client.get(path,params={'case_filter':'execution_error'}).json()
    assert row['execution_id'] in {r['execution_id'] for r in errors['items']}
    other=setup_run['post']('evaluations',setup_run['body'])
    assert client.get(path,params={'grading_batch_id':other['grading_batch_id']}).status_code==422
    assert client.get(f"/api/v1/repair/executions/{row['execution_id']}",params={'grading_batch_id':other['grading_batch_id']}).status_code==404


def test_opinions_keep_disagreement_and_arbitration_separate():
    from types import SimpleNamespace as R
    from agenteval.repair_api import effective_review
    def opinion(id,actor,verdict,**kw):return R(id=id,actor_key=actor,verdict=verdict,status='submitted',origin='user_ui',review_type='opinion',parent_review_ids=[],**kw)
    a=opinion('a','one','failed');b=opinion('b','two','passed')
    assert effective_review([a,b])=='unknown'
    arbitration=R(id='c',actor_key='admin',verdict='failed',status='submitted',origin='user_ui',review_type='arbitration',parent_review_ids=['a','b'])
    assert effective_review([a,b,arbitration])=='failed'
    assert effective_review([a,b,arbitration,opinion('d','two','unknown')])=='unknown'
