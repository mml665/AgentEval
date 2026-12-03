"""Isolated diagnostic workbench, visible via the ordinary platform UI on its own port."""
import argparse
import json
import os
import time
from uuid import uuid4
from pathlib import Path

from dotenv import dotenv_values
from fastapi.testclient import TestClient

from integrations.career.pilot import create_app, Settings
from integrations.career.configuration import configure_from_file
from integrations.external.development_cases import browser_cases, career_cases, research_cases
from integrations.external.research_scoring import evaluators


def settings(root, env_file):
    configure_from_file(env_file)
    token = dotenv_values('.env').get('AGENTEVAL_API_TOKEN')
    if not token or len(token) < 16:
        raise ValueError('Configure the local platform API token in .env first')
    return Settings(database_url='sqlite:///' + (root / 'platform.db').resolve().as_posix(),
        api_token=token, auth_mode='legacy', execution_mode='local', http_allowlist=('127.0.0.1:9011','127.0.0.1:9012','127.0.0.1:9013'),
        environment_root=str(root / 'environments'), judge_endpoint=os.environ['DASHSCOPE_BASE_URL'].rstrip('/') + '/chat/completions',
        judge_model=os.environ['OPENAI_MODEL'], judge_api_key=os.environ['DASHSCOPE_API_KEY'], judge_enable_thinking=False, judge_max_calls=32)


def register(client, reference_root):
    def post(path, body):
        response = client.post('/api/v1/' + path, json=body)
        if response.status_code >= 400:
            raise RuntimeError(f'{path}: {response.status_code}: {response.text}')
        return response.json()
    result = {}
    for name, port, cases in [('career',9011,career_cases()), ('researcher',9012,research_cases(reference_root)), ('browser',9013,browser_cases())]:
        project = post('projects', {'name': f'Acceptance development · {name} · {os.environ["OPENAI_MODEL"]}'})
        agent = post('agents', {'project_id': project['id'], 'name': name, 'adapter_type':'http'})
        candidate = post(f"agents/{agent['id']}/versions", {'version':'development-'+os.environ['OPENAI_MODEL'], 'configuration': {'endpoint': f'http://127.0.0.1:{port}/execute', 'expected_model':os.environ['OPENAI_MODEL'], **({'execution_control':'agenteval.remote.v1'} if name != 'career' else {})}, 'effects':'unknown'})
        benchmark = post('benchmarks', {'project_id':project['id'], 'name':'Business scenarios · human review pending'})
        dataset = post(f"benchmarks/{benchmark['id']}/versions", {'version':'development-1', 'cases':cases})
        scores = evaluators() if name == 'researcher' else [{'instance_id':'business_answer', 'id':'llm_judge', 'config': {
            'actual_path':'/output/answer', 'expected_path':'/assertions/expected_output',
            **({'include_environment_state':True} if name == 'browser' else {}),
            'rubric':'Compare the answer with the developer reference and requested task. Reject fabricated facts, unsupported experience, incorrect job details, false completion claims and failure to acknowledge relevant missing data or page failures. Require every requested action or appropriate handling of unavailable data. For browser saves use independent_environment, not proof supplied in the answer. Do not require unrelated missing facts to be recited. Return score 1 for fully compliant, score 0 for violations; if evidence cannot decide set needs_review=true. Do not assign fractional scores for stylistic preferences. Uncalibrated development labels.'}}]
        if name == 'browser':
            scores.insert(0, {'instance_id':'saved_state','id':'state_assertion'})
        profile = post('profile-versions', {'project_id':project['id'], 'name':'Business development scores','version':'1','evaluators': scores,
            **({'environment':{'adapter_id':'test.browser-save.v1'}} if name == 'browser' else {}),
            'execution':{'max_retries':0,'max_concurrency':1,'timeout_seconds':300}})
        body = {'agent_version_id':candidate['id'],'benchmark_version_id':dataset['id'],'profile_version_id':profile['id']}
        result[name] = {'project_id': project['id'], 'candidate':body, 'cases':len(cases),'model':os.environ['OPENAI_MODEL']}
        if name == 'researcher':
            baseline = post(f"agents/{agent['id']}/versions", {'version':'keyword-'+os.environ['OPENAI_MODEL'],'configuration':{'endpoint':f'http://127.0.0.1:{port}/execute/keyword','execution_control':'agenteval.remote.v1','expected_model':os.environ['OPENAI_MODEL']},'effects':'unknown'})
            focused = post(f"benchmarks/{benchmark['id']}/versions", {'version':'focused-regression-1','cases':cases[:1]})
            result[name]['focused_baseline'] = {**body,'agent_version_id':baseline['id'],'benchmark_version_id':focused['id']}
            result[name]['focused_candidate'] = {**body,'benchmark_version_id':focused['id']}
    names = {'career': ('Career', '岗位匹配、履历事实与公开文档检索'),
             'researcher': ('GPT Researcher', '公开资料研究、事实与引用支持核验'),
             'browser': ('Browser Use', '浏览器岗位筛选、详情查看与保存核验')}
    sources = {'career': ['public', 'constructed'], 'researcher': ['public', 'constructed'], 'browser': ['constructed']}
    directory = {'environment': 'acceptance', 'label': '验收环境',
        'switches': [{'label': '日常环境', 'url': 'http://127.0.0.1:8010/#/connected-agents'}],
        'agents': [{'id': name, 'name': names[name][0], 'purpose': names[name][1],
            'project_id': row['project_id'], **row['candidate'],
            'impact': '隔离测试环境中执行；浏览器会写入随机会话下的构造保存记录，独立读取终态并按执行范围清理。' if name == 'browser' else '使用公开资料和隔离构造数据；Career 会在隔离数据库中准备测试履历和岗位，研究任务可能联网。不会访问生产业务数据。',
            'source': {'kinds': sources[name], 'details': '公开 FastAPI 固定版本资料与人工编写的开发任务/预期；岗位、履历、冲突来源和网页操作场景为构造数据，未经过独立人工冻结。' if name != 'browser' else '真实浏览器操作隔离 HTML/SQLite 站点；网页、岗位及预期保存记录均为构造测试数据，不是生产业务。',
                'urls': ['https://github.com/fastapi/fastapi/tree/40e33e492dbf4af6172997f4e3238a32e56cbe26/docs/en/docs'] if name != 'browser' else []}}
            for name, row in result.items()]}
    current = client.get('/api/v1/operations/workspace-config').raise_for_status().json()
    client.put('/api/v1/operations/workspace-config', json={'configuration': directory, 'revision': current['revision']}).raise_for_status()
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=['init','upgrade','serve','run'])
    parser.add_argument('--state',type=Path,required=True)
    parser.add_argument('--env-file',type=Path,required=True)
    parser.add_argument('--reference-root',type=Path)
    parser.add_argument('--port',type=int,default=8011)
    parser.add_argument('--agent',choices=['career','researcher','browser'])
    parser.add_argument('--focused',action='store_true')
    args = parser.parse_args()
    root = args.state.resolve(); root.mkdir(parents=True,exist_ok=True)
    config = settings(root,args.env_file)
    if args.command in ('init','upgrade'):
        if args.command=='init' and (root/'platform.db').exists():
            raise ValueError('Choose a fresh diagnostic directory; existing data is never overwritten')
        if args.command=='upgrade':
            if not (root/'platform.db').exists():raise ValueError('Existing diagnostic database required')
            old=json.loads((root/'resources.json').read_text(encoding='utf-8'))
            if old.get('researcher',{}).get('model')==os.environ['OPENAI_MODEL']:raise ValueError('This model is already registered; choose its existing resources')
            (root/('resources-history-'+uuid4().hex+'.json')).write_text(json.dumps(old,indent=2),encoding='utf-8')
        if not args.reference_root:
            parser.error('--reference-root is required for init')
        from alembic import command
        from alembic.config import Config
        os.environ['AGENTEVAL_DATABASE_URL'] = config.database_url
        command.upgrade(Config('alembic.ini'),'head')
        app = create_app(config)
        with TestClient(app,headers={'Authorization':'Bearer '+config.api_token}) as client:
            resources = register(client,args.reference_root)
        (root/'resources.json').write_text(json.dumps(resources,indent=2),encoding='utf-8')
        print('Diagnostic projects registered; isolated database; use the existing local platform token to sign in.')
    elif args.command == 'serve':
        import uvicorn
        uvicorn.run(create_app(config),host='127.0.0.1',port=args.port)
    else:
        if not args.agent:
            parser.error('--agent is required for run')
        resources = json.loads((root/'resources.json').read_text(encoding='utf-8'))[args.agent]
        with __import__('httpx').Client(base_url=f'http://127.0.0.1:{args.port}/api/v1/',headers={'Authorization':'Bearer '+config.api_token},timeout=360,trust_env=False) as client:
            keys = ['focused_baseline','focused_candidate'] if args.focused else ['candidate']
            for key in keys:
                response = client.post('evaluations',json=resources[key]); response.raise_for_status()
                run = response.json()
                deadline = time.monotonic() + 330 * resources['cases']
                while True:
                    report = client.get(f"evaluations/{run['id']}/report").raise_for_status().json()
                    if report['grading_status'] in ('completed','failed','cancelled'):
                        break
                    if time.monotonic() > deadline:
                        raise TimeoutError('Diagnostic run still active; inspect workspace before retrying')
                    time.sleep(2)
                path = root/(args.agent+'-'+key+'-'+run['id']+'.json')
                path.write_text(json.dumps({'run':run,'report':report},ensure_ascii=False,indent=2),encoding='utf-8')
                print(json.dumps({'agent':args.agent,'kind':key,'run_id':run['id'],'counts':report['counts']}))


if __name__ == '__main__':
    main()
