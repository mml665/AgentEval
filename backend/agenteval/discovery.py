"""Explicit deployment directory; never federates databases or forwards credentials."""
import json
import os
import threading
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import httpx
from fastapi import BackgroundTasks, Depends, HTTPException, Query, Request
from pydantic import Field, model_validator
from sqlalchemy import select, func, and_, or_

from agenteval.contracts import Contract, RunCreate, digest
from agenteval.db import Agent, AgentVersion, Benchmark, BenchmarkVersion, ProfileVersion, Run, TestCase, Trial, Execution, EvaluationResult, GradingBatch, TrialAssessment

LOCK = threading.Lock()
KINDS = {'public': '公开真实资料', 'authorized': '授权业务数据', 'constructed': '构造测试数据', 'simulated': '仿真数据'}


def safe_link(value):
    parsed = urlsplit(value)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password or parsed.query:
        raise ValueError('Only administrator-configured HTTP(S) links without credentials or query are allowed')
    return value


class Source(Contract):
    kinds: list[Literal['public', 'authorized', 'constructed', 'simulated']] = []
    details: str = Field(default='尚未登记数据来源，不能推断为真实业务数据。', max_length=4000)
    urls: list[str] = Field(default_factory=list, max_length=20)

    @model_validator(mode='after')
    def links(self):
        for url in self.urls: safe_link(url)
        return self


class DirectoryEntry(Contract):
    id: str = Field(pattern=r'^[a-z0-9-]{1,64}$')
    name: str = Field(min_length=1, max_length=120)
    purpose: str = Field(max_length=1000)
    project_id: str | None = None
    agent_version_id: str | None = None
    benchmark_version_id: str | None = None
    profile_version_id: str | None = None
    workspace_url: str | None = None
    failure_run_id: str | None = None
    impact: str = Field(default='写入影响未知；请管理员确认测试环境与清理方式后再执行。', max_length=2000)
    source: Source = Field(default_factory=Source)
    stage: Literal['development', 'acceptance'] = 'development'
    human_review: Literal['pending', 'reviewed'] = 'pending'

    @model_validator(mode='after')
    def link(self):
        if self.workspace_url: safe_link(self.workspace_url)
        return self


class WorkspaceConfig(Contract):
    environment: Literal['daily', 'acceptance'] = 'daily'
    label: str = Field(default='日常环境', min_length=1, max_length=80)
    switches: list[dict[str, str]] = Field(default_factory=list, max_length=10)
    agents: list[DirectoryEntry] = Field(default_factory=list, max_length=100)

    @model_validator(mode='after')
    def validate_entries(self):
        if len({a.id for a in self.agents}) != len(self.agents): raise ValueError('Duplicate directory entry')
        for item in self.switches:
            if set(item) != {'label', 'url'} or not 1 <= len(item['label']) <= 80: raise ValueError('Invalid environment switch')
            safe_link(item['url'])
        return self


def config_path(settings):
    return Path(settings.workspace_config_path) if settings.workspace_config_path else Path(settings.environment_root) / 'workspace-ui.json'


def load(settings):
    path = config_path(settings)
    return WorkspaceConfig.model_validate_json(path.read_text(encoding='utf-8')) if path.exists() else WorkspaceConfig()


def provenance(settings, benchmark_id, session=None):
    entries = [x for x in load(settings).agents if not x.workspace_url and x.benchmark_version_id == benchmark_id]
    sources = {digest(e.source.model_dump()): e.source.model_dump() for e in entries}
    if len(sources) == 1: return next(iter(sources.values()))
    if session is not None:
        from agenteval.db import SampleWorkspace
        if any(s.resources.get('benchmark_version_id') == benchmark_id for s in session.scalars(select(SampleWorkspace))):
            return Source(kinds=['constructed'], details='平台离线订单示例：构造订单、确定性本地插件与开发标签；不调用真实模型，不是外部 Agent 业务验收。').model_dump()
    return Source().model_dump()


class SaveConfig(Contract):
    revision: str
    configuration: WorkspaceConfig


class Retest(Contract):
    entry_id: str
    project_id: str
    preview_hash: str
    request_key: str = Field(min_length=16, max_length=100)
    acknowledged: bool


def install(router, settings, database, get, serialize, create_run):
    def entry_for(identifier, project_id, session):
        entry = next((e for e in load(settings).agents if e.id == identifier and e.project_id == project_id and not e.workspace_url), None)
        if not entry: raise HTTPException(404, detail={'code': 'NOT_FOUND'})
        if not all((entry.agent_version_id, entry.benchmark_version_id, entry.profile_version_id)):
            raise HTTPException(409, detail={'code': 'AGENT_NOT_REGISTERED', 'message': '请管理员在接入目录中选择已有版本、测试集和评分方案。'})
        av = get(session, AgentVersion, entry.agent_version_id)
        if get(session, Agent, av.agent_id).project_id != project_id: raise HTTPException(422, detail={'code': 'PROJECT_MISMATCH'})
        return entry, av

    @router.get('/workspace-context')
    def context():
        cfg = load(settings)
        return {'environment': cfg.environment, 'label': cfg.label, 'switches': cfg.switches}

    @router.get('/operations/workspace-config')
    def configuration(session=Depends(database)):
        cfg = load(settings).model_dump()
        versions = [{'id': v.id, 'label': f'{a.name} · {v.version}', 'project_id': a.project_id} for v, a in session.execute(select(AgentVersion, Agent).join(Agent))]
        benchmarks = [{'id': v.id, 'label': f'{b.name} · {v.version}', 'project_id': b.project_id} for v, b in session.execute(select(BenchmarkVersion, Benchmark).join(Benchmark))]
        return {'configuration': cfg, 'revision': digest(cfg), 'options': {'agents': versions, 'benchmarks': benchmarks, 'profiles': [{'id': p.id, 'name': p.name, 'project_id': p.project_id} for p in session.scalars(select(ProfileVersion))]}}

    @router.put('/operations/workspace-config')
    def save(body: SaveConfig, session=Depends(database)):
        with LOCK:
            if digest(load(settings).model_dump()) != body.revision: raise HTTPException(409, detail={'code': 'CONFIG_CHANGED', 'message': '配置已更新，请刷新后重试。'})
            for e in body.configuration.agents:
                if e.workspace_url: continue
                if e.agent_version_id:
                    av = get(session, AgentVersion, e.agent_version_id)
                    if get(session, Agent, av.agent_id).project_id != e.project_id: raise HTTPException(422, detail={'code': 'PROJECT_MISMATCH'})
                if e.benchmark_version_id:
                    bv = get(session, BenchmarkVersion, e.benchmark_version_id)
                    if get(session, Benchmark, bv.benchmark_id).project_id != e.project_id: raise HTTPException(422, detail={'code': 'PROJECT_MISMATCH'})
                if e.profile_version_id and get(session, ProfileVersion, e.profile_version_id).project_id != e.project_id: raise HTTPException(422, detail={'code': 'PROJECT_MISMATCH'})
                if e.failure_run_id:
                    historical=get(session,Run,e.failure_run_id)
                    if historical.project_id!=e.project_id or not e.agent_version_id or get(session,AgentVersion,historical.agent_version_id).agent_id!=get(session,AgentVersion,e.agent_version_id).agent_id:
                        raise HTTPException(422,detail={'code':'PROJECT_MISMATCH'})
            path = config_path(settings); path.parent.mkdir(parents=True, exist_ok=True)
            temp = path.with_suffix('.tmp')
            with temp.open('w', encoding='utf-8') as file:
                file.write(body.configuration.model_dump_json(indent=2)); file.flush(); os.fsync(file.fileno())
            os.replace(temp, path)
        return {'saved': True}

    @router.get('/connected-agents')
    def directory(request: Request, session=Depends(database)):
        principal = request.state.principal
        items = []
        for e in load(settings).agents:
            if not e.workspace_url and not principal.admin and e.project_id not in principal.roles: continue
            row = e.model_dump()
            row['registration'] = 'other_environment' if e.workspace_url else 'not_registered'
            row['latest_run'] = None
            if not e.workspace_url and e.agent_version_id:
                av = session.get(AgentVersion, e.agent_version_id)
                agent = session.get(Agent, av.agent_id) if av else None
                if agent and agent.project_id == e.project_id:
                    row['registration'] = 'registered' if e.benchmark_version_id and e.profile_version_id else 'not_registered'
                    latest = session.scalar(select(Run).join(AgentVersion, Run.agent_version_id == AgentVersion.id).where(AgentVersion.agent_id == agent.id, Run.project_id == e.project_id).order_by(Run.created_at.desc(), Run.id).limit(1))
                    if latest:
                        from agenteval.run_queries import summary_query, summary
                        query, _ = summary_query()
                        quality = summary(session.execute(query.where(Run.id == latest.id)).mappings().one())
                        row['latest_run'] = {'id': latest.id, 'project_id': latest.project_id, 'status': latest.status, 'created_at': latest.created_at, 'quality_status': quality['quality_status']}
            items.append(row)
        return {'items': items}

    @router.get('/connected-agents/{entry_id}/check')
    async def check(entry_id: str, project_id: str, session=Depends(database)):
        e, av = entry_for(entry_id, project_id, session)
        from agenteval.adapters import validate_agent_config
        from agenteval.credentials import resolve, CredentialError
        try:
            validate_agent_config(get(session, Agent, av.agent_id).adapter_type, av.configuration, settings)
            headers = resolve(session, settings, project_id, av.configuration)
        except CredentialError:
            return {'status': 'credential_invalid', 'action': '请管理员更新团队与凭据中的秘密引用，再登记新 Agent 版本。'}
        except ValueError:
            return {'status': 'configuration_invalid', 'action': '请管理员核对当前部署允许的 Agent 地址。'}
        endpoint = av.configuration.get('endpoint')
        if not endpoint: return {'status': 'not_http', 'action': '此接入不是 HTTP 服务，请使用现有方案的预检。'}
        parsed = urlsplit(endpoint)
        try:
            async with httpx.AsyncClient(timeout=3, trust_env=False, follow_redirects=False) as client:
                response = await client.get(f'{parsed.scheme}://{parsed.netloc}/health', headers=headers)
            if response.status_code in (401, 403): return {'status': 'credential_invalid', 'action': '服务拒绝凭证，请管理员核对授权。'}
            if response.status_code != 200: return {'status': 'health_unknown', 'action': '服务有响应但健康接口未确认；请管理员检查接入，不会自动调用业务接口。'}
        except httpx.RequestError:
            return {'status': 'service_unavailable', 'action': '服务未启动或网络不可达，请联系接入负责人启动服务后重新检查。'}
        count = session.scalar(select(func.count()).select_from(Run).where(Run.agent_version_id == av.id))
        return {'status': 'connected' if count else 'connected_unassessed', 'action': '服务健康检查通过；未调用业务接口。模型额度与业务凭证是否有效，需要实际执行确认。'}

    def preview(entry_id, project_id, session):
        e, av = entry_for(entry_id, project_id, session)
        from agenteval.preflight import prepare
        body = RunCreate(agent_version_id=e.agent_version_id, benchmark_version_id=e.benchmark_version_id, profile_version_id=e.profile_version_id)
        result = prepare(session, settings, body, get)
        if result['project_id'] != project_id: raise HTTPException(422, detail={'code': 'PROJECT_MISMATCH'})
        result.update({'entry_id': e.id, 'name': e.name, 'model': av.configuration.get('expected_model') or av.configuration.get('model') or '未固定，模型以执行证据为准',
            'judge_model': settings.judge_model or '未配置', 'impact': e.impact, 'source': e.source.model_dump(), 'stage': e.stage,
            'human_review': e.human_review, 'agent_cost': '未知；Agent 内部调用次数和金额没有平台硬上限，不代表免费。',
            'judge_amount_limit_micro_usd': settings.judge_max_micro_usd or None,
            'judge_prices_configured': settings.judge_input_micro_usd_per_million >= 0,
            'configuration_hashes': [av.content_hash, get(session, BenchmarkVersion, e.benchmark_version_id).content_hash, get(session, ProfileVersion, e.profile_version_id).content_hash],
            'judge_policy': {'endpoint': settings.judge_endpoint, 'thinking': settings.judge_enable_thinking, 'input_rate': settings.judge_input_micro_usd_per_million, 'output_rate': settings.judge_output_micro_usd_per_million}})
        result['preview_hash'] = digest(result)
        return result

    @router.get('/connected-agents/{entry_id}/retest-preview')
    def retest_preview(entry_id: str, project_id: str, session=Depends(database)):
        return preview(entry_id, project_id, session)

    @router.post('/connected-agents/retest', status_code=202)
    def retest(body: Retest, tasks: BackgroundTasks, session=Depends(database)):
        current = preview(body.entry_id, body.project_id, session)
        if not body.acknowledged or current['preview_hash'] != body.preview_hash:
            raise HTTPException(409, detail={'code': 'PREVIEW_CHANGED', 'message': '测试范围或预算已变化，请重新查看并确认。'})
        session.info['product_context'] = {'source': current['source'], 'stage': current['stage'], 'human_review': current['human_review'],
            'confirmation': {'preview_hash': body.preview_hash, 'impact': current['impact'], 'acknowledged': True}}
        try:
            return create_run(RunCreate(**{key: current[key] for key in RunCreate.model_fields}), tasks, 'directory:'+body.request_key, session)
        finally:
            session.info.pop('product_context', None)

    @router.get('/benchmark-versions/{version_id}/source')
    def benchmark_source(version_id: str, session=Depends(database)):
        get(session, BenchmarkVersion, version_id)
        return {'source': provenance(settings, version_id, session), 'registration': '按固定数据集版本登记；不等于人工业务复核。'}

    @router.get('/evaluations/{run_id}/story')
    def story(run_id: str, grading_batch_id: str | None = None, offset: int = Query(0, ge=0), limit: int = Query(10, ge=1, le=25),
              case_filter: str = Query('all', pattern='^(all|failed|unknown|execution_error)$'), execution_id: str | None = None,
              summaries_only: bool = False, session=Depends(database)):
        from agenteval.presentation import task_view, state_view, CASE_NAMES
        run = get(session, Run, run_id)
        batch = get(session, GradingBatch, grading_batch_id) if grading_batch_id else session.scalar(select(GradingBatch).where(GradingBatch.run_id == run_id).order_by(GradingBatch.revision.desc()).limit(1))
        if batch and batch.run_id != run_id: raise HTTPException(422, detail={'code': 'PROJECT_MISMATCH'})
        frozen = run.manifest.get('product_context')
        context = frozen or {'source': provenance(settings, run.benchmark_version_id, session), 'stage': 'development', 'human_review': 'pending'}
        context = {**context, 'registration': '运行创建时冻结' if frozen else '历史运行来源为当前补登记，原始证据未修改；未登记时为未知。'}
        specs = {s['instance_id']: s for s in (batch.grading_manifest if batch else run.manifest.get('profile', {})).get('evaluators', [])}
        rows = []
        last_id = select(Execution.id).where(Execution.trial_id == Trial.id).order_by(Execution.attempt_index.desc()).limit(1).correlate(Trial).scalar_subquery()
        query = select(Trial, TrialAssessment, Execution).outerjoin(TrialAssessment, and_(TrialAssessment.trial_id == Trial.id, TrialAssessment.batch_id == (batch.id if batch else ''))).outerjoin(Execution, Execution.id == func.coalesce(TrialAssessment.selected_execution_id, last_id)).where(Trial.run_id == run_id)
        if case_filter == 'failed': query = query.where(TrialAssessment.verdict == 'failed')
        if case_filter == 'unknown': query = query.where(or_(TrialAssessment.verdict == 'unknown', TrialAssessment.id.is_(None)))
        if case_filter == 'execution_error': query = query.where(Execution.status.in_(['agent_failed', 'timed_out', 'outcome_unknown', 'infrastructure_failed', 'cancelled']))
        if execution_id: query = query.where(Execution.id == execution_id)
        total = session.scalar(select(func.count()).select_from(query.subquery()))
        if execution_id and not total: raise HTTPException(404, detail={'code': 'NOT_FOUND'})
        for trial, assessment, execution in session.execute(query.order_by(Trial.created_at, Trial.id).offset(offset).limit(limit)):
            case = get(session, TestCase, trial.case_id)
            from agenteval.protection import redact, MARKER
            safe_case = redact(case.definition, path=('case_definition',))
            scores = list(session.scalars(select(EvaluationResult).where(EvaluationResult.execution_id == execution.id, EvaluationResult.batch_id == batch.id))) if execution and batch else []
            response = redact(execution.response or {}, path=('response',)) if execution else {}
            # A protected task may also be duplicated as a bridge runtime field.
            for key in ('user_input', 'task', 'query', 'question'):
                if safe_case['input'].get(key) == MARKER:
                    response = {**response, 'runtime': {**response.get('runtime', {}), 'actual_task': MARKER}}
            display_scores = [(s, r if isinstance(r,dict) else {'explanation':MARKER,'summary_zh':MARKER}) for s in scores for r in [redact(s.result,path=('result',))]]
            output = response.get('output', {})
            observed = response.get('observations', {})
            rendered = task_view(safe_case, response)
            summary = output.get('answer', output) if isinstance(output, dict) else output
            rows.append({'case_key': case.case_key, 'task': safe_case['input'] if not summaries_only else {}, 'actual': output if not summaries_only else None,
                'business_name': CASE_NAMES.get(case.case_key, rendered['text'][:80]), 'actual_task': rendered,
                'actual_preview': str(summary)[:160], 'source_case_id': case.id,
                'verdict': assessment.verdict if assessment else 'unknown',
                'execution_id': execution.id if execution else None, 'execution_status': execution.status if execution else 'pending',
                'error': execution.error if execution else None,
                'checks': [{'instance_id': s.instance_id, 'passed': r.get('passed'), 'status': r.get('grading_status'), 'explanation': r.get('explanation', ''), 'summary_zh': r.get('summary_zh'), 'required': specs.get(s.instance_id, {}).get('required', True)} for s,r in display_scores],
                'observations': {k: len(v) for k, v in observed.items() if isinstance(v, list)},
                'state_evidence': state_view(execution.environment_evidence if execution else None, batch.grading_manifest if batch else run.manifest.get('profile', {})),
                'independent_state': bool(execution and execution.environment_evidence)})
        return {'context': context, 'items': rows, 'total': total,
            'release': '正式业务发布仍需适用门禁、独立复核和足够证据；执行完成或协议通过不能代替业务通过。'}
