"""Persisted source-bound repair workflow over existing evaluation/issue protocols."""
from copy import deepcopy
from datetime import datetime, timezone
from fastapi import BackgroundTasks, Depends, HTTPException, Request
from sqlalchemy import select

from agenteval.contracts import BenchmarkVersionCreate, RunCreate, digest
from agenteval.db import (Agent, AgentVersion, Benchmark, BenchmarkVersion, Comparison, EvaluationResult, Execution,
    GradingBatch, HumanReview, IssueEvent, IssueScope, ProfileVersion, Project, QualityIssue, RegressionDraft, RequestDedup, Run, TestCase, Trial, TrialAssessment)
from agenteval.repair_contracts import ReviewSave, ConfirmIssue, SaveRegressionDraft, DraftRevision, DraftRetest, DraftCompare, VerifyRepair
from agenteval.security import lock_security


def actor_key(principal): return principal.kind + ':' + (principal.id or 'shared')


def effective_review(rows):
    opinions = {}
    for row in rows:
        if row.status == 'submitted' and row.review_type == 'opinion': opinions[row.actor_key] = row
    manual = {k:v for k,v in opinions.items() if v.origin == 'user_ui'}
    opinions = manual or opinions
    ids = {r.id for r in opinions.values()}
    arbitrations = [r for r in rows if r.status == 'submitted' and r.review_type == 'arbitration' and ids and ids <= set(r.parent_review_ids)]
    if arbitrations: return arbitrations[-1].verdict
    verdicts = {r.verdict for r in opinions.values()}
    return next(iter(verdicts)) if len(verdicts) == 1 else 'unknown'


def install(router, settings, sessions, database, get, serialize, create_run, runner, issue_handlers):
    def source(session, execution_id, batch_id):
        execution=get(session,Execution,execution_id);trial=get(session,Trial,execution.trial_id)
        run=get(session,Run,trial.run_id);batch=get(session,GradingBatch,batch_id)
        if batch.run_id != run.id: raise HTTPException(404,detail={'code':'NOT_FOUND'})
        return execution,trial,run,batch,get(session,TestCase,trial.case_id)

    def reviews(session, execution_id, batch_id):
        return list(session.scalars(select(HumanReview).where(HumanReview.execution_id==execution_id,HumanReview.batch_id==batch_id).order_by(HumanReview.created_at,HumanReview.id)))

    def lock_project(session,project_id):
        session.rollback()
        if session.bind.dialect.name=='sqlite':lock_security(session)
        else:session.get(Project,project_id,with_for_update=True)

    def owned(session,draft_id,principal):
        draft=get(session,RegressionDraft,draft_id)
        if draft.owner_key != actor_key(principal) and not principal.admin: raise HTTPException(403,detail={'code':'DRAFT_OWNER_REQUIRED'})
        return draft

    def event(draft,action,principal,**detail):
        draft.events=[*(draft.events or []),{'action':action,'at':datetime.now(timezone.utc).isoformat(),'actor':principal.actor(),**detail}]

    def comparison_matches(comparison,draft,batch_id=None):
        report=comparison.report if comparison else {}
        return (report.get('baseline_batch_id')==draft.batch_id and report.get('candidate',{}).get('run_id')==draft.retest_run_id
                and (batch_id is None or report.get('candidate_batch_id')==batch_id))

    @router.get('/repair/executions/{execution_id}')
    def context(execution_id: str, grading_batch_id: str, request: Request, session=Depends(database)):
        execution,trial,run,batch,case=source(session,execution_id,grading_batch_id)
        principal=request.state.principal;key=actor_key(principal)
        rows=reviews(session,execution_id,batch.id)
        draft=session.scalar(select(RegressionDraft).where(RegressionDraft.execution_id==execution_id,RegressionDraft.batch_id==batch.id,RegressionDraft.owner_key==key))
        issue=session.scalar(select(QualityIssue).where(QualityIssue.execution_id==execution_id,QualityIssue.batch_id==batch.id))
        av=get(session,AgentVersion,run.agent_version_id)
        options=list(session.scalars(select(AgentVersion).where(AgentVersion.agent_id==av.agent_id).order_by(AgentVersion.created_at.desc()).limit(100)))
        candidates=[];latest=None
        if draft and draft.retest_run_id:
            latest=session.scalar(select(GradingBatch).where(GradingBatch.run_id==draft.retest_run_id).order_by(GradingBatch.revision.desc()).limit(1))
            from agenteval.quality import case_identity
            newrun=get(session,Run,draft.retest_run_id)
            matching=[c.id for c in session.scalars(select(TestCase).where(TestCase.benchmark_version_id==newrun.benchmark_version_id)) if case_identity(c.definition)==case_identity(case.definition)]
            if latest:
                for assessment in session.scalars(select(TrialAssessment).join(Trial).where(TrialAssessment.batch_id==latest.id,Trial.case_id.in_(matching)).limit(100)):
                    target=get(session,Execution,assessment.selected_execution_id)
                    candidates.append({'execution_id':target.id,'batch_id':latest.id,'verdict':assessment.verdict,
                        'output':(target.response or {}).get('output'),'effective_review':effective_review(reviews(session,target.id,latest.id))})
        comparison=get(session,Comparison,draft.comparison_id) if draft and draft.comparison_id else None
        if comparison and not comparison_matches(comparison,draft,latest.id if latest else None):comparison=None
        return {'source':{'project_id':run.project_id,'run_id':run.id,'grading_batch_id':batch.id,'execution_id':execution_id,
                    'agent_id':av.agent_id,'agent_version_id':av.id,'case_key':case.case_key,'case_id':case.id,'profile_version_id':run.profile_version_id},
            'case_definition':case.definition,'output_reference':{'output':(execution.response or {}).get('output')},
            'reviews':[serialize(r) for r in rows if r.status=='submitted' or r.actor_key==key],
            'effective_review':effective_review(rows),'draft':serialize(draft) if draft else None,'issue':serialize(issue) if issue else None,
            'versions':[{'id':v.id,'version':v.version,'effects':v.effects} for v in options],
            'candidates':candidates,'comparison':serialize(comparison) if comparison else None,
            'identity_scope':'个人复核记录' if principal.kind=='user' else '共享／自动化开发确认，不是独立人工标签',
            'formal_acceptance':'not_assessed','write_scope':'评测数据库持久化；不修改原始评分、执行输出或原始意见。'}

    @router.post('/repair/executions/{execution_id}/reviews')
    def save_review(execution_id: str, body: ReviewSave, request: Request, session=Depends(database)):
        principal=request.state.principal;key=actor_key(principal)
        execution,trial,run,batch,case=source(session,execution_id,body.grading_batch_id)
        lock_project(session,run.project_id)
        execution,trial,run,batch,case=source(session,execution_id,body.grading_batch_id)
        hashed=digest({'execution_id':execution_id,**body.model_dump()})
        previous=session.scalar(select(HumanReview).where(HumanReview.actor_key==key,HumanReview.request_key==body.request_key))
        if previous:
            if previous.request_hash != hashed: raise HTTPException(409,detail={'code':'IDEMPOTENCY_CONFLICT'})
            session.commit()
            return serialize(previous)
        if body.status=='submitted' and (not body.verdict or len(body.reason.strip())<8 or batch.status!='completed'):
            raise HTTPException(422,detail={'code':'REVIEW_INCOMPLETE','message':'提交需明确判断、至少 8 个字理由及已结束的评分批次。'})
        if body.review_type=='arbitration':
            parents=[get(session,HumanReview,i) for i in body.parent_review_ids]
            if any(r.project_id!=run.project_id for r in parents):raise HTTPException(404,detail={'code':'NOT_FOUND'})
            if not principal.admin or len({r.actor_key for r in parents})<2 or any(r.execution_id!=execution_id or r.batch_id!=batch.id or r.status!='submitted' or r.review_type!='opinion' for r in parents):
                raise HTTPException(422,detail={'code':'INVALID_ARBITRATION','message':'仲裁需管理员以及同一条目两位不同评审的原始提交意见。'})
        row=session.scalar(select(HumanReview).where(HumanReview.execution_id==execution_id,HumanReview.batch_id==batch.id,HumanReview.actor_key==key,HumanReview.status=='draft',HumanReview.review_type==body.review_type))
        if (row.revision if row else 0)!=body.expected_revision: raise HTTPException(409,detail={'code':'REVIEW_REVISION_CONFLICT'})
        fields=body.model_dump(exclude={'grading_batch_id','expected_revision'})
        fields['origin']='development_automation' if principal.kind=='machine' else body.origin
        if row:
            for name,value in fields.items():setattr(row,name,value)
            row.request_hash=hashed;row.revision+=1
        else:
            row=HumanReview(project_id=run.project_id,execution_id=execution_id,batch_id=batch.id,actor_key=key,actor=principal.actor(),request_hash=hashed,**fields)
            session.add(row)
        session.flush()
        if row.status=='submitted':
            from agenteval.quality import case_identity
            av=get(session,AgentVersion,run.agent_version_id)
            current=effective_review(reviews(session,execution_id,batch.id))
            resolved=list(session.scalars(select(QualityIssue).join(IssueScope).where(QualityIssue.project_id==run.project_id,
                QualityIssue.status=='resolved',IssueScope.agent_id==av.agent_id,IssueScope.case_hash==case_identity(case.definition))))
            for issue in resolved:
                expected='passed' if issue.retest_batch_id==batch.id else 'failed' if issue.execution_id==execution_id and issue.batch_id==batch.id else None
                if expected and current!=expected:
                    issue.status='ready_for_retest';issue.revision+=1
                    session.add(IssueEvent(issue_id=issue.id,action='review_requires_revalidation',actor=principal.actor(),detail={'review_id':row.id,'effective_review':current}))
        session.commit();return serialize(row)

    @router.post('/repair/executions/{execution_id}/issue')
    def confirm_issue(execution_id: str, body: ConfirmIssue, request: Request, session=Depends(database)):
        execution,trial,run,batch,case=source(session,execution_id,body.grading_batch_id)
        with runner.coordinator.locked(run.project_id) as locked:
            opinion=get(locked,HumanReview,body.review_id)
            if opinion.execution_id!=execution_id or opinion.batch_id!=batch.id or opinion.status!='submitted' or opinion.verdict!='failed' or effective_review(reviews(locked,execution_id,batch.id))!='failed':
                raise HTTPException(422,detail={'code':'CONFIRMED_FAILURE_REQUIRED','message':'请先提交当前失败确认；未知或未决争议不能确认为已判定缺陷。'})
            issue=locked.scalar(select(QualityIssue).where(QualityIssue.execution_id==execution_id,QualityIssue.batch_id==batch.id))
            if not issue:
                from agenteval.quality import diagnose,case_identity
                av=get(locked,AgentVersion,run.agent_version_id);bv=get(locked,BenchmarkVersion,run.benchmark_version_id)
                results=list(locked.scalars(select(EvaluationResult).where(EvaluationResult.execution_id==execution_id,EvaluationResult.batch_id==batch.id)))
                category,severity,facts=diagnose(case,execution,results,batch.grading_manifest['gate']['core_case_keys'])
                issue=QualityIssue(project_id=run.project_id,batch_id=batch.id,execution_id=execution_id,case_id=case.id,title=body.title,category=category,severity=severity,evidence=facts,kind='issue',status='confirmed')
                locked.add(issue);locked.flush()
                locked.add(IssueScope(issue_id=issue.id,agent_id=av.agent_id,benchmark_id=bv.benchmark_id,case_hash=case_identity(case.definition),version_ids=[av.id]))
            elif issue.status in ('open','confirmed'):
                issue.kind='issue';issue.status='confirmed';issue.title=body.title;issue.revision+=1
            locked.add(IssueEvent(issue_id=issue.id,action='review_confirmed',actor=request.state.principal.actor(),detail={'review_id':opinion.id,'review_origin':opinion.origin,'actor':request.state.principal.actor()}))
            locked.flush();return serialize(issue)

    @router.post('/repair/executions/{execution_id}/draft')
    def save_draft(execution_id: str, body: SaveRegressionDraft, request: Request, session=Depends(database)):
        principal=request.state.principal
        execution,trial,run,batch,case=source(session,execution_id,body.grading_batch_id)
        lock_project(session,run.project_id)
        execution,trial,run,batch,case=source(session,execution_id,body.grading_batch_id)
        draft=session.scalar(select(RegressionDraft).where(RegressionDraft.execution_id==execution_id,RegressionDraft.batch_id==batch.id,RegressionDraft.owner_key==actor_key(principal)))
        if (draft.revision if draft else 0)!=body.expected_revision:raise HTTPException(409,detail={'code':'DRAFT_REVISION_CONFLICT'})
        if draft and draft.published_version_id:raise HTTPException(409,detail={'code':'DRAFT_ALREADY_PUBLISHED','message':'已发布版本不可改写；请从新的执行记录建立后续草稿。'})
        if body.issue_id:
            issue=get(session,QualityIssue,body.issue_id)
            if issue.project_id!=run.project_id or issue.case_id!=case.id:raise HTTPException(422,detail={'code':'PROJECT_MISMATCH'})
        assertions=deepcopy(case.definition['assertions']) if body.reuse_source_assertions else ({'expected_output':body.expected_output} if body.expected_output is not None else {})
        payload={'title':body.title,'expected_behavior':body.expected_behavior,'expected_confirmed':body.expected_confirmed,
            'reuse_source_assertions':body.reuse_source_assertions,'input':deepcopy(case.definition['input']),'assertions':assertions,
            'output_reference':{'output':(execution.response or {}).get('output')},
            'source':{'run_id':run.id,'batch_id':batch.id,'execution_id':execution_id,'case_key':case.case_key,'case_id':case.id,'manifest_hash':run.manifest_hash}}
        if draft:draft.payload=payload;draft.issue_id=body.issue_id;draft.revision+=1
        else:
            draft=RegressionDraft(project_id=run.project_id,execution_id=execution_id,batch_id=batch.id,owner_key=actor_key(principal),payload=payload,issue_id=body.issue_id)
            session.add(draft)
        event(draft,'draft_saved',principal);session.commit();return serialize(draft)

    @router.get('/repair/drafts/{draft_id}')
    def draft_detail(draft_id: str, request: Request, session=Depends(database)):
        return serialize(owned(session,draft_id,request.state.principal))

    @router.post('/repair/drafts/{draft_id}/publish')
    def publish(draft_id: str, body: DraftRevision, request: Request, session=Depends(database)):
        principal=request.state.principal
        previous=owned(session,draft_id,principal);lock_project(session,previous.project_id)
        draft=owned(session,draft_id,principal)
        if draft.published_version_id:
            session.commit();return serialize(draft)
        if draft.revision!=body.expected_revision:raise HTTPException(409,detail={'code':'DRAFT_REVISION_CONFLICT'})
        p=draft.payload
        if not p['expected_confirmed'] or not p['expected_behavior'].strip() or not p['assertions']:
            raise HTTPException(422,detail={'code':'EXPECTED_BEHAVIOR_REQUIRED','message':'预期行为、可执行断言和主动确认均不可缺少。实际输出不会自动作为答案。'})
        execution,trial,run,batch,case=source(session,draft.execution_id,draft.batch_id)
        if batch.status!='completed':raise HTTPException(409,detail={'code':'RESULTS_NOT_FROZEN'})
        from agenteval.protection import redact
        if redact({'assertions':p['assertions']})!={'assertions':p['assertions']}:
            raise HTTPException(422,detail={'code':'PROTECTED_EXPECTATIONS_REQUIRE_REVIEW','message':'断言含受保护内容，请先获得原文授权并核验，或改用可独立确认的测试资料。'})
        original=get(session,BenchmarkVersion,run.benchmark_version_id)
        material=deepcopy(case.definition);material['assertions']=p['assertions']
        cases=[material]
        core=set(batch.grading_manifest['gate']['core_case_keys'])-{case.case_key}
        cases += [deepcopy(c.definition) for c in session.scalars(select(TestCase).where(TestCase.benchmark_version_id==original.id)) if c.case_key in core]
        validated=BenchmarkVersionCreate(version='regression-'+draft.id[:8],cases=cases)
        definitions=sorted([c.model_dump() for c in validated.cases],key=lambda c:c['case_key'])
        from agenteval.evaluators import validate_case
        from agenteval.contracts import EvaluatorSpec
        try:
            for spec in batch.grading_manifest['evaluators']:
                for c in definitions:validate_case(EvaluatorSpec.model_validate(spec),c)
        except (ValueError,KeyError,TypeError):raise HTTPException(422,detail={'code':'ASSERTION_MAPPING_REQUIRED','message':'当前预期尚不能映射到原评分方案，请在高级用例配置中补齐。'}) from None
        version=BenchmarkVersion(benchmark_id=original.benchmark_id,version=validated.version,case_count=len(cases),content_hash=digest({'schema_version':'0.1','cases':definitions}))
        session.add(version);session.flush()
        for c in definitions:session.add(TestCase(benchmark_version_id=version.id,case_key=c['case_key'],definition=c))
        draft.published_version_id=version.id;draft.revision+=1;event(draft,'version_published',principal,version_id=version.id)
        session.commit();return serialize(draft)

    def preview(session,draft,agent_version_id):
        if not draft.published_version_id:raise HTTPException(409,detail={'code':'DRAFT_NOT_PUBLISHED'})
        origin=get(session,Run,get(session,GradingBatch,draft.batch_id).run_id)
        before=get(session,AgentVersion,origin.agent_version_id);after=get(session,AgentVersion,agent_version_id)
        if before.agent_id!=after.agent_id:raise HTTPException(422,detail={'code':'EVALUATION_SCOPE_MISMATCH'})
        from agenteval.preflight import prepare
        payload=RunCreate(agent_version_id=after.id,benchmark_version_id=draft.published_version_id,profile_version_id=origin.profile_version_id)
        result=prepare(session,settings,payload,get)
        result.update(draft_id=draft.id,agent_version_id=after.id,model=after.configuration.get('expected_model') or after.configuration.get('model') or '未固定；组件任务不推断发生模型调用',
            impact='只读声明' if after.effects=='read_only' else '可能发生外部写入，按原方案隔离与重置；远端状态未知时不能安全自动重试。',
            agent_cost='Agent 内部成本未知；Judge 调用预算不等于总金额预算。',judge_model=settings.judge_model or '未配置',judge_amount_limit_micro_usd=settings.judge_max_micro_usd or None,
            source_execution_id=draft.execution_id,source_batch_id=draft.batch_id,scope='回归草稿与原方案核心用例；不自动代表完整业务 Benchmark')
        result['scope_impact']='确认复测后，该候选版本会记录到关联问题的适用范围；仅在原用例身份兼容时生效。'
        result['preview_hash']=digest(result);return result

    @router.get('/repair/drafts/{draft_id}/retest-preview')
    def retest_preview(draft_id: str, agent_version_id: str, request: Request, session=Depends(database)):
        return preview(session,owned(session,draft_id,request.state.principal),agent_version_id)

    @router.post('/repair/drafts/{draft_id}/retest',status_code=202)
    def retest(draft_id: str, body: DraftRetest, request: Request, tasks: BackgroundTasks, session=Depends(database)):
        draft=owned(session,draft_id,request.state.principal);lock_project(session,draft.project_id)
        draft=owned(session,draft_id,request.state.principal)
        origin=get(session,Run,get(session,GradingBatch,draft.batch_id).run_id)
        request_body=RunCreate(agent_version_id=body.agent_version_id,benchmark_version_id=draft.published_version_id,profile_version_id=origin.profile_version_id)
        previous=session.scalar(select(RequestDedup).where(RequestDedup.project_id==draft.project_id,RequestDedup.key_hash==digest('repair:'+body.request_key)))
        if previous:
            if previous.request_hash!=digest(request_body.model_dump()):raise HTTPException(409,detail={'code':'IDEMPOTENCY_CONFLICT'})
            run=get(session,Run,previous.run_id)
            batch=session.scalar(select(GradingBatch).where(GradingBatch.run_id==run.id).order_by(GradingBatch.revision).limit(1))
            receipt={**serialize(run),'grading_batch_id':batch.id if batch else None}
            session.commit();return receipt
        value=preview(session,draft,body.agent_version_id)
        if draft.issue_id and get(session,QualityIssue,draft.issue_id).status not in ('ready_for_retest','resolved'):
            raise HTTPException(409,detail={'code':'ISSUE_NOT_READY_OR_STALE','message':'请先记录修复说明并将问题置为待复测。'})
        if not body.acknowledged or value['preview_hash']!=body.preview_hash:raise HTTPException(409,detail={'code':'PREVIEW_CHANGED'})
        origin=get(session,Run,get(session,GradingBatch,draft.batch_id).run_id)
        from agenteval.discovery import provenance
        session.info['product_context']={'source':provenance(settings,origin.benchmark_version_id,session),'stage':'development','human_review':'pending','source_run_id':origin.id}
        session.info['manifest_context']={'repair_workflow':{'draft_id':draft.id,'source_run_id':origin.id,'source_execution_id':draft.execution_id,'source_batch_id':draft.batch_id,'scope':value['scope'],'preview_hash':body.preview_hash}}
        if not any(e['id']=='llm_judge' for e in origin.manifest['profile']['evaluators']):session.info['unused_judge_snapshot']=origin.manifest['judge']
        session.info['defer_run_commit']=True
        try: result=create_run(RunCreate(agent_version_id=body.agent_version_id,benchmark_version_id=draft.published_version_id,profile_version_id=origin.profile_version_id),tasks,'repair:'+body.request_key,session)
        finally:
            session.info.pop('manifest_context',None);session.info.pop('unused_judge_snapshot',None)
            session.info.pop('defer_run_commit',None)
            session.info.pop('product_context',None)
        if draft.retest_run_id!=result['id']:
            previous_run_id,previous_comparison_id=draft.retest_run_id,draft.comparison_id
            draft.retest_run_id=result['id'];draft.comparison_id=None;draft.revision+=1
            event(draft,'real_retest_submitted',request.state.principal,run_id=result['id'],previous_run_id=previous_run_id,previous_comparison_id=previous_comparison_id)
            if draft.issue_id:
                issue=get(session,QualityIssue,draft.issue_id)
                if issue.status=='resolved':
                    issue.status='ready_for_retest';issue.revision+=1
                    session.add(IssueEvent(issue_id=issue.id,action='retest_started',actor=request.state.principal.actor(),detail={'run_id':result['id'],'previous_retest_batch_id':issue.retest_batch_id}))
                from agenteval.quality import case_identity
                scope=session.scalar(select(IssueScope).where(IssueScope.issue_id==draft.issue_id))
                case=get(session,TestCase,get(session,Trial,get(session,Execution,draft.execution_id).trial_id).case_id)
                if scope and scope.case_hash==case_identity(case.definition) and body.agent_version_id not in scope.version_ids:
                    scope.version_ids=[*scope.version_ids,body.agent_version_id]
                    session.add(IssueEvent(issue_id=draft.issue_id,action='scope_changed',actor=request.state.principal.actor(),detail={'version_ids':scope.version_ids,'source':'confirmed_repair_retest'}))
        session.commit()
        return result

    @router.post('/repair/drafts/{draft_id}/compare')
    def compare_results(draft_id: str, body: DraftCompare, request: Request, session=Depends(database)):
        draft=owned(session,draft_id,request.state.principal)
        lock_project(session,draft.project_id);draft=owned(session,draft_id,request.state.principal)
        if not draft.retest_run_id:raise HTTPException(409,detail={'code':'RETEST_REQUIRED'})
        before=get(session,GradingBatch,draft.batch_id)
        after=session.scalar(select(GradingBatch).where(GradingBatch.run_id==draft.retest_run_id).order_by(GradingBatch.revision.desc()).limit(1))
        if not after or after.status!='completed':raise HTTPException(409,detail={'code':'RESULTS_NOT_FROZEN'})
        previous=get(session,Comparison,draft.comparison_id) if draft.comparison_id else None
        if comparison_matches(previous,draft,after.id):
            response={**serialize(previous),'draft':serialize(draft)};session.commit();return response
        if draft.revision!=body.expected_revision:raise HTTPException(409,detail={'code':'DRAFT_REVISION_CONFLICT'})
        from agenteval.service import compare
        report=compare(session,before,after,'exploratory')
        if not report['differences']:report=compare(session,before,after,'strict')
        report['experiment']={'name':body.name,'change_note':body.change_note,'scope':'回归用例与固定核心用例；不外推全量结果','source_draft_id':draft.id}
        source_execution,_,_,_,source_case=source(session,draft.execution_id,draft.batch_id)
        from agenteval.quality import case_identity
        matches=[c.id for c in session.scalars(select(TestCase).where(TestCase.benchmark_version_id==get(session,Run,draft.retest_run_id).benchmark_version_id)) if case_identity(c.definition)==case_identity(source_case.definition)]
        paired=[]
        for a in session.scalars(select(TrialAssessment).join(Trial).where(TrialAssessment.batch_id==after.id,Trial.case_id.in_(matches)).limit(100)):
            target=get(session,Execution,a.selected_execution_id)
            paired.append({'case_key':source_case.case_key,'baseline':{'output':(source_execution.response or {}).get('output'),'execution_id':source_execution.id},
                'candidate':{'output':(target.response or {}).get('output'),'execution_id':target.id,'verdict':a.verdict}})
        report['paired_cases']=paired
        comparison=Comparison(report=report);session.add(comparison);session.flush()
        draft.comparison_id=comparison.id;draft.revision+=1;event(draft,'comparison_saved',request.state.principal,comparison_id=comparison.id)
        session.commit();return {**serialize(comparison),'draft':serialize(draft)}

    @router.post('/repair/drafts/{draft_id}/ready')
    def ready(draft_id: str, body: DraftCompare, request: Request, session=Depends(database)):
        draft=owned(session,draft_id,request.state.principal)
        if draft.revision!=body.expected_revision or not draft.issue_id:raise HTTPException(409,detail={'code':'DRAFT_REVISION_CONFLICT'})
        from agenteval.product_contracts import IssueUpdate
        for expected,next_status in [('confirmed','fix_in_progress'),('fix_in_progress','ready_for_retest')]:
            session.expire_all();issue=get(session,QualityIssue,draft.issue_id)
            if issue.status==expected:
                issue_handlers['update_issue'](issue.id,IssueUpdate(expected_revision=issue.revision,status=next_status,
                    owner=issue.owner,assignee_user_id=issue.assignee_user_id,confirmed_cause=issue.confirmed_cause,note=body.change_note),session)
        session.expire_all();issue=get(session,QualityIssue,draft.issue_id)
        if issue.status not in ('ready_for_retest','resolved'):raise HTTPException(409,detail={'code':'ISSUE_NOT_READY_OR_STALE'})
        draft=get(session,RegressionDraft,draft_id)
        event(draft,'repair_ready',request.state.principal,fix_note=body.change_note);draft.revision+=1;session.commit()
        return {'draft':serialize(draft),'issue':serialize(issue)}

    @router.post('/repair/drafts/{draft_id}/verify')
    def verify(draft_id: str, body: VerifyRepair, request: Request, session=Depends(database)):
        draft=owned(session,draft_id,request.state.principal)
        if draft.revision!=body.expected_revision or not draft.issue_id or not draft.comparison_id:raise HTTPException(409,detail={'code':'COMPARISON_REQUIRED'})
        if effective_review(reviews(session,draft.execution_id,draft.batch_id))!='failed':raise HTTPException(409,detail={'code':'SOURCE_REVIEW_UNRESOLVED'})
        from agenteval.quality import case_identity
        execution,trial,origin,source_batch,case=source(session,draft.execution_id,draft.batch_id)
        run=get(session,Run,draft.retest_run_id)
        batch=session.scalar(select(GradingBatch).where(GradingBatch.run_id==run.id).order_by(GradingBatch.revision.desc()).limit(1))
        if not batch or not comparison_matches(get(session,Comparison,draft.comparison_id),draft,batch.id):
            raise HTTPException(409,detail={'code':'COMPARISON_STALE','message':'固定对比未绑定当前复测和评分批次，请重新生成。'})
        matching=[c.id for c in session.scalars(select(TestCase).where(TestCase.benchmark_version_id==run.benchmark_version_id)) if case_identity(c.definition)==case_identity(case.definition)]
        if not matching:raise HTTPException(422,detail={'code':'RETEST_CASE_MISMATCH'})
        assessments=list(session.scalars(select(TrialAssessment).join(Trial).where(TrialAssessment.batch_id==batch.id,Trial.case_id.in_(matching))))
        if not assessments or any(effective_review(reviews(session,a.selected_execution_id,batch.id))!='passed' for a in assessments):
            raise HTTPException(409,detail={'code':'CANDIDATE_REVIEW_REQUIRED','message':'请先逐条提交相关候选执行的通过意见；缺失、未知和争议不能关闭问题。'})
        issue=get(session,QualityIssue,draft.issue_id)
        merged=session.scalar(select(QualityIssue.id).where(QualityIssue.merged_into_id==issue.id).limit(1))
        if merged or issue.merged_into_id:
            event(draft,'occurrence_verified_only',request.state.principal,note=body.note)
            draft.revision+=1;session.commit()
            return {'draft':serialize(draft),'issue':serialize(issue),'status':'partial','reason':'合并问题包含其他发生记录；仅记录本次验证，不自动关闭整体。'}
        from agenteval.product_contracts import IssueRetest
        result=serialize(issue) if issue.status=='resolved' and issue.retest_batch_id==batch.id else issue_handlers['retest_issue'](issue.id,IssueRetest(expected_revision=issue.revision,grading_batch_id=batch.id,note=body.note),session)
        session.expire_all();draft=get(session,RegressionDraft,draft_id)
        event(draft,'issue_retest_recorded',request.state.principal,batch_id=batch.id,status=result['status']);draft.revision+=1;session.commit()
        return {'draft':serialize(draft),'issue':result,'status':result['status'],'formal_acceptance':'not_assessed'}
