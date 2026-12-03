from unittest.mock import AsyncMock, patch

import httpx
from agenteval.discovery import Source, WorkspaceConfig
from test_team_security import team, resources


def configure(client, setup_run, tmp_path):
    # Fixture apps use an isolated configuration file as well as an isolated database.
    import agenteval.discovery as discovery
    path = tmp_path / 'workspace-ui.json'
    cfg = WorkspaceConfig(environment='acceptance', label='验收环境', agents=[{
        'id':'career', 'name':'Career', 'purpose':'岗位匹配与履历事实检查',
        'project_id':setup_run['project']['id'], **setup_run['body'],
        'source':{'kinds':['constructed'], 'details':'构造订单，不是真实业务验收。'},
        'impact':'只读构造订单',
    }])
    path.write_text(cfg.model_dump_json(),encoding='utf-8')
    return patch.object(discovery, 'config_path', return_value=path)


def test_directory_preview_confirmation_and_idempotency(client, setup_run, tmp_path):
    p=setup_run['project']['id']
    with configure(client,setup_run,tmp_path):
        entries=client.get('/api/v1/connected-agents').json()['items']
        assert entries[0]['registration']=='registered' and entries[0]['latest_run'] is None
        preview=client.get(f'/api/v1/connected-agents/career/retest-preview?project_id={p}').json()
        assert preview['case_count'] > 0 and preview['source']['kinds']==['constructed']
        assert preview['judge_amount_limit_micro_usd'] is None and '未知' in preview['agent_cost']
        body={'entry_id':'career','project_id':p,'preview_hash':preview['preview_hash'],'request_key':'same-directory-request','acknowledged':False}
        assert client.post('/api/v1/connected-agents/retest',json=body).status_code==409
        body['acknowledged']=True
        first=client.post('/api/v1/connected-agents/retest',json=body)
        assert first.status_code==202,first.text
        second=client.post('/api/v1/connected-agents/retest',json=body)
        assert first.json()['id']==second.json()['id']
        story=client.get(f"/api/v1/evaluations/{first.json()['id']}/story").json()
        assert story['context']['registration']=='运行创建时冻结'
        assert story['context']['source']['kinds']==['constructed']
        assert story['items'][0]['checks'] and story['items'][0]['execution_id']


def test_configuration_changed_requires_new_confirmation(client, setup_run, tmp_path):
    with configure(client,setup_run,tmp_path):
        p=setup_run['project']['id']
        preview=client.get(f'/api/v1/connected-agents/career/retest-preview?project_id={p}').json()
        cfg=client.get('/api/v1/operations/workspace-config').json()
        cfg['configuration']['agents'][0]['impact']='新的写入影响'
        saved=client.put('/api/v1/operations/workspace-config',json={k:cfg[k] for k in ('revision','configuration')})
        assert saved.status_code==200,saved.text
        body={'entry_id':'career','project_id':p,'preview_hash':preview['preview_hash'],'request_key':'changed-directory-request','acknowledged':True}
        assert client.post('/api/v1/connected-agents/retest',json=body).status_code==409
        assert client.put('/api/v1/operations/workspace-config',json={k:cfg[k] for k in ('revision','configuration')}).status_code==409


def test_context_has_no_automatic_cross_environment_calls(client, setup_run, tmp_path):
    with configure(client,setup_run,tmp_path):
        assert client.get('/api/v1/workspace-context').json()['label']=='验收环境'
        response=client.get(f"/api/v1/benchmark-versions/{setup_run['benchmark_version']['id']}/source")
        assert response.json()['source']['kinds']==['constructed']


def test_links_reject_secrets_and_script_schemes():
    import pytest
    for url in ['javascript:alert(1)','https://user:password@example.com/','https://example.com/?token=secret']:
        with pytest.raises(ValueError): Source(urls=[url])


def test_cross_project_bindings_rejected(client, setup_run, tmp_path):
    with configure(client,setup_run,tmp_path):
        cfg=client.get('/api/v1/operations/workspace-config').json()
        other=client.post('/api/v1/projects',json={'name':'Other'}).json()
        cfg['configuration']['agents'][0]['project_id']=other['id']
        assert client.put('/api/v1/operations/workspace-config',json={k:cfg[k] for k in ('revision','configuration')}).status_code==422
        assert client.get(f"/api/v1/connected-agents/career/retest-preview?project_id={other['id']}").status_code==404


def test_health_statuses_do_not_execute_agent(client, setup_run, tmp_path):
    post=setup_run['post']
    agent=post('agents',{'project_id':setup_run['project']['id'],'name':'HTTP','adapter_type':'http'})
    av=post(f"agents/{agent['id']}/versions",{'version':'1','configuration':{'endpoint':'http://127.0.0.1:9001/execute'}})
    setup_run['body']['agent_version_id']=av['id']
    with configure(client,setup_run,tmp_path):
        path=f"/api/v1/connected-agents/career/check?project_id={setup_run['project']['id']}"
        with patch('httpx.AsyncClient.get',new_callable=AsyncMock) as method:
            method.return_value=httpx.Response(200,json={'status':'ok'})
            assert client.get(path).json()['status']=='connected_unassessed'
            assert method.call_args.args==('http://127.0.0.1:9001/health',)
            method.return_value=httpx.Response(401)
            assert client.get(path).json()['status']=='credential_invalid'
            method.side_effect=httpx.ConnectError('unavailable')
            assert client.get(path).json()['status']=='service_unavailable'


def test_directory_and_new_routes_respect_team_isolation(team, tmp_path):
    t=team
    data=resources(t,t['a'])
    path=tmp_path/'directory.json'
    cfg=WorkspaceConfig(agents=[{'id':'private-agent','name':'Private Agent','purpose':'Only project A',
        'project_id':t['a']['id'],'agent_version_id':data['av']['id'],
        'benchmark_version_id':data['bv']['id'],'profile_version_id':data['profile']['id']}])
    path.write_text(cfg.model_dump_json(),encoding='utf-8')
    with patch('agenteval.discovery.config_path',return_value=path):
        reader=t['reader']['client'];outsider=t['outsider']['client']
        assert reader.get('/api/v1/connected-agents').json()['items'][0]['name']=='Private Agent'
        assert outsider.get('/api/v1/connected-agents').json()['items']==[]
        assert outsider.get(f"/api/v1/evaluations/{data['run']['id']}/story").status_code==404
        assert outsider.get(f"/api/v1/benchmark-versions/{data['bv']['id']}/source").status_code==404
        assert outsider.get(f"/api/v1/connected-agents/private-agent/retest-preview?project_id={t['a']['id']}").status_code==404
        assert reader.get('/api/v1/operations/workspace-config').status_code==403
        assert reader.post('/api/v1/connected-agents/retest',json={'project_id':t['a']['id']}).status_code==403


def test_frozen_sources_and_batch_identity_do_not_follow_later_configuration(client, setup_run, tmp_path):
    with configure(client,setup_run,tmp_path):
        first=setup_run['post']('evaluations',setup_run['body'])
        second=setup_run['post']('evaluations',setup_run['body'])
        current=client.get('/api/v1/operations/workspace-config').json()
        current['configuration']['agents'][0]['source']={'kinds':['public'],'details':'后来登记的资料，不能改写旧运行。','urls':[]}
        assert client.put('/api/v1/operations/workspace-config',json={k:current[k] for k in ('revision','configuration')}).status_code==200
        story=client.get(f"/api/v1/evaluations/{first['id']}/story").json()
        assert story['context']['source']['kinds']==['constructed']
        assert client.get(f"/api/v1/evaluations/{first['id']}/story?grading_batch_id={second['grading_batch_id']}").status_code==422
        assert client.get(f"/api/v1/evaluations/{first['id']}").json()['manifest_hash']==first['manifest_hash']
