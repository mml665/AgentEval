import { businessLabel,versionLabel } from './businessText';
import { RepairWorkflow } from './RepairWorkflow';
import { ResultSummary } from './ResultSummary';
import { RawEvidence } from './Protection';
import { useEffect, useState } from 'react';
import type { API } from './api';
import type { Comparison, Execution, Report, Run, Score, WorkItem } from './types';
import type { Workspace } from './workspace';
import { benchmarkName } from './workspace';
import { useAccess } from './Auth';
import { TraceView } from './TraceView';
import { EvidenceFacts } from './EvidenceFacts';
import { ComparisonObjects } from './ComparisonIdentity';
import { QualityMetrics, CalibrationPanel, QualityConclusion, successHint, latencyValue, latencyHint } from './QualityMetrics';
import { Badge, Code, date, Empty, ErrorBox, Heading, Icon, Metric, Modal, Pager, pct, short } from './ui';

function Back({ to, children }: { to: string; children: string }) { return <a className="back-link" href={`#${to}`} aria-label={children}><span aria-hidden="true">←</span>{children}</a>; }

interface JudgeCost {
  pricing: { max_micro_usd: number | null } | null;
  estimated_micro_usd: number | null;
  reserved_micro_usd: number | null;
  remaining_micro_usd: number | null;
  unmetered_calls: number;
}

const usd = (micro: number | null) => micro == null ? '—' : `US$${(micro / 1_000_000).toFixed(6)}`;

function JudgeSpend({ cost }: { cost: JudgeCost }) {
  if (!cost.pricing) return <><br/>当前运行没有冻结 Judge 单价 · {cost.unmetered_calls} 次调用未计价。</>;
  return <><br/>Judge 估算费用 {usd(cost.estimated_micro_usd)} · 待结算预留 {usd(cost.reserved_micro_usd)} · {cost.unmetered_calls} 次缺少可计价用量
    {cost.pricing.max_micro_usd != null && <> · 金额上限 {usd(cost.pricing.max_micro_usd)} · 预算余额 {usd(cost.remaining_micro_usd)}</>}</>;
}

export function RunDetail({ api, id, data, changed }: { api: API; id: string; data: Workspace; changed: () => Promise<void> }) {
  const { write } = useAccess();
  const [technicalOpen,setTechnicalOpen] = useState(false);
  const [run, setRun] = useState<Run | null>(null), [loadedReport, setReport] = useState<Report | null>(null), [scores, setScores] = useState<Score[]>([]);
  const [work, setWork] = useState<WorkItem[]>([]);
  const params = new URLSearchParams(window.location.hash.split('?')[1] || '');
  const returnTo = params.get('return_to') || '/runs';
  const [batch, setBatch] = useState(params.get('grading_batch_id') || ''), [revision, setRevision] = useState(0), [error, setError] = useState('');
  const report = loadedReport && (!batch || loadedReport.grading_batch_id === batch) ? loadedReport : null;
  const [filter, setFilter] = useState(params.get('filter') === 'bad' ? 'bad' : 'all'), [busy, setBusy] = useState(false);
  const [exportFormat, setExportFormat] = useState('json');
  const [trialPage, setTrialPage] = useState(0);
  const [budget, setBudget] = useState<{ max_calls: number | null; reserved_calls: number; remaining_calls: number | null; policy_source: string; cost?: JudgeCost } | null>(null);
  const [execution, setExecution] = useState<Execution | null>(null), [loadingExecution, setLoadingExecution] = useState(false);
  function chooseBatch(batchId: string) {
    const [path, raw = ''] = window.location.hash.split('?');
    const query = new URLSearchParams(raw);
    query.set('grading_batch_id', batchId);
    history.replaceState(null, '', `${path}?${query}`);
    setBatch(batchId);
    setTrialPage(0);
    setExecution(null);
    window.dispatchEvent(new Event('agenteval-scope-context'));
  }
  useEffect(() => {
    function restoreBatch() {
      if (window.location.hash.split('?')[0] !== `#/runs/${id}`) return;
      setBatch(new URLSearchParams(window.location.hash.split('?')[1]).get('grading_batch_id') || '');
      setTrialPage(0);
      setExecution(null);
    }
    window.addEventListener('hashchange', restoreBatch);
    return () => window.removeEventListener('hashchange', restoreBatch);
  }, [id]);
  useEffect(() => {
    let alive = true, timer: ReturnType<typeof setTimeout> | undefined;
    async function load() {
      try {
        const current = await api.get<Run>(`evaluations/${id}`);
        const selected = batch || [...(current.grading_batches || [])].sort((a, b) => b.revision - a.revision)[0]?.id;
        if (!selected) throw new Error('该任务还没有评分批次。');
        const [r, s, w, b] = await Promise.all([api.get<Report>(`evaluations/${id}/report?grading_batch_id=${selected}&trials_offset=${trialPage * 25}&trials_limit=25&trial_filter=${filter}`), api.get<{ items: Score[] }>(`evaluations/${id}/results?grading_batch_id=${selected}&limit=100`), api.get<{ items: WorkItem[] }>(`evaluations/${id}/work-items`), api.get<NonNullable<typeof budget>>(`evaluations/${id}/judge-budget`)]);
        if (!alive) return;
        setRun(current); setReport(r); setScores(s.items); setWork(w.items); setBudget(b); setError('');
        if (!batch) chooseBatch(selected);
        if (!['completed', 'failed', 'cancelled'].includes(current.status) || ['pending', 'running'].includes(r.grading_status)) timer = setTimeout(() => void load(), 1500);
      } catch (e) { if (alive) setError((e as Error).message); }
    }
    void load(); return () => { alive = false; clearTimeout(timer); };
  }, [api, id, batch, revision, trialPage, filter]);

  async function mutate(kind: 'regrade' | 'cancel') {
    setBusy(true); setError('');
    try {
      const response = await api.post<{ id?: string }>(`evaluations/${id}/${kind}`);
      if (kind === 'regrade' && response.id) chooseBatch(response.id);
      setRevision(r => r + 1); await changed();
    } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }
  async function inspect(executionId: string) {
    if (loadingExecution) return;
    setLoadingExecution(true); setError('');
    try { const [e, values] = await Promise.all([api.get<Execution>(`executions/${executionId}`), api.get<{ items: Score[] }>(`evaluations/${id}/results?grading_batch_id=${batch}&execution_id=${executionId}&limit=100`)]); setExecution(e); setScores(values.items); }
    catch (e) { setError((e as Error).message); } finally { setLoadingExecution(false); }
  }
  const settled = run && ['completed', 'failed', 'cancelled'].includes(run.status);
  const gradingActive = run?.grading_batches?.some(b => ['pending', 'running'].includes(b.status));
  const trials = report?.trials.filter(t => filter === 'all' || t.verdict !== 'passed') || [];
  return <><Back to={/^\/runs(?:\?|$)/.test(returnTo) ? returnTo : '/runs'}>全部评测任务</Back><Heading eyebrow={`RUN-${short(id)}`} title={run ? run.agent_name ? businessLabel(run.agent_name) : '业务评测结果' : '评测详情'} description={run ? `${versionLabel(run.agent_version || '未登记版本')} · 声明模型：${run.manifest.agent.configuration.expected_model || run.manifest.agent.configuration.model || '未记录'} · ${run.manifest.product_context?.stage==='acceptance'?'正式验收任务':run.manifest.product_context?.stage==='development'?'开发诊断':'历史记录／阶段未登记'} · ${benchmarkName(data, run.benchmark_version_id)} · ${date(run.created_at)}` : '正在读取任务与评分证据…'} action={<div className="button-group">{write && run && <a className="button secondary" href={`#/start?project_id=${run.project_id}&source_run_id=${id}`}>复制配置评测</a>}{report && <QualityConclusion value={report.quality_summary}/>} {run && <Badge status={run.status}/>}<button className="button secondary" onClick={() => setRevision(r => r + 1)} aria-label="刷新任务" title="刷新任务"><Icon name="refresh"/></button>{settled ? <button className="button primary" disabled={!write || busy || Boolean(gradingActive) || run?.status === 'failed'} onClick={() => void mutate('regrade')}><Icon name="refresh" size={16}/>重新评分</button> : <button className="button secondary" disabled={!write || busy} onClick={() => void mutate('cancel')}>取消任务</button>}</div>}/><ErrorBox message={error}/>{!report ? <div className="panel"><Empty title={error ? '暂时无法读取任务' : '正在加载评测结果'} description={error ? '请检查任务是否存在，或稍后刷新。' : '执行状态和评分证据将自动更新。'}/></div> : <><ResultSummary api={api} runId={id} batchId={batch} refreshKey={`${report.grading_status}:${JSON.stringify(report.counts)}:${revision}`} workflow={row=><RepairWorkflow api={api} row={row} batchId={batch}/>}/><details className="panel technical-records" open={technicalOpen} onToggle={e=>setTechnicalOpen(e.currentTarget.open)}><summary>技术记录与完整评分</summary>{run&&<div className="form-body"><h3>原始资源名称与标识</h3><Code value={{agent_name:run.agent_name,agent_version:run.agent_version,project_id:run.project_id,benchmark_version_id:run.benchmark_version_id,profile_version_id:run.profile_version_id}}/></div>}<div className="batch-strip"><div><Icon name="lock"/><span>固定评分批次</span><select aria-label="评分批次" value={batch} onChange={e => chooseBatch(e.target.value)}>{run?.grading_batches?.map(b => <option key={b.id} value={b.id}>第 {b.revision + 1} 批 · {short(b.id)}</option>)}</select><Badge status={report.grading_status}/></div><div className="button-group"><select aria-label="导出格式" value={exportFormat} onChange={e => setExportFormat(e.target.value)}><option value="json">JSON</option><option value="csv">CSV</option><option value="html">HTML</option></select><button className="button secondary" disabled={!write || busy || (report.grading_status !== 'completed' || report.grading_batch_id !== batch)} onClick={async () => { setBusy(true); setError(''); try { await api.post('quality/issues/import', { grading_batch_id: batch }); window.location.hash = `/issues?${new URLSearchParams({ project_id: run!.project_id, candidate_run_id: id, candidate_batch_id: batch })}`; } catch (e) { setError((e as Error).message); } finally { setBusy(false); } }}>跟踪本批次异常</button><button className="button secondary" disabled={(report.grading_status !== 'completed' || report.grading_batch_id !== batch)} onClick={() => void api.download(`evaluations/${id}/export?grading_batch_id=${batch}&format=${exportFormat}`).catch(e => setError(e.message))}>导出报告</button></div></div>{budget && <div className="callout subtle"><Icon name="sliders"/><span>{budget.max_calls == null ? '旧运行尚未冻结 Judge 预算，首次使用时固定。' : `Judge 冻结上限 ${budget.max_calls} 次 · 已预留 ${budget.reserved_calls} 次 · 剩余 ${budget.remaining_calls} 次`} · 包含重评及中断请求。{budget.cost && <JudgeSpend cost={budget.cost}/>}</span></div>}<div className="metrics-grid"><Metric label="任务成功率" value={pct(report.success_rate)} hint={successHint(report)} icon="activity"/><Metric label="判定覆盖率" value={pct(report.decision_coverage)} hint={`${report.planned_trials} 次计划试验`} icon="check"/><Metric label="评分覆盖率" value={pct(report.trial_scoring_coverage ?? report.scoring_coverage)} hint="最终执行有效评分 /（计划试验 × 评分项）；不是业务场景覆盖" icon="sliders"/><Metric label="调用 P95" value={latencyValue(report)} hint={latencyHint(report)} icon="clock"/></div><RawEvidence key={id} api={api} runId={id}/><QualityMetrics value={report.specialty_metrics}/><CalibrationPanel key={`${id}-${batch}`} api={api} runId={id} batchId={batch} instances={run?.manifest.profile.evaluators.filter(e => e.id === 'llm_judge').map(e => e.instance_id) || []}/><section className="panel"><div className="panel-heading"><div><h2>用例执行结果</h2><p>从任务判定下钻到执行输出与评分证据</p></div><select aria-label="用例结果筛选" value={filter} onChange={e => { setFilter(e.target.value); setTrialPage(0); }}><option value="all">全部结果</option><option value="bad">仅失败 / 待判定</option></select></div><div className="outcome-strip">{[['passed', '通过'], ['failed', '失败'], ['unknown', '待判定'], ['excluded', '排除']].map(([key, label]) => <span key={key}><i className={`outcome-dot ${key}`}/>{label}<strong>{report.counts[key]}</strong></span>)}</div>{trials.length ? <div className="table-scroll"><table><thead><tr><th>用例</th><th>重复试验</th><th>执行状态</th><th>任务判定</th><th>判定依据</th><th/></tr></thead><tbody>{trials.map(t => <tr key={t.trial_id}><td className="mono">{t.case_key}</td><td className="muted">#{t.repetition_index + 1}</td><td><Badge status={t.execution_status}/></td><td><Badge status={t.verdict}/></td><td><span className="tag-list">{t.reasons.length ? t.reasons.map(reason => <span className="tag" key={reason}>{reason}</span>) : <span className="muted">{t.verdict === 'passed' ? '全部必需项通过' : t.verdict === 'unknown' ? '证据未形成有效判定' : t.verdict === 'excluded' ? '该试验已排除' : '未记录详细失败原因'}</span>}</span></td><td><button className="text-button" aria-disabled={loadingExecution} onClick={() => void inspect(t.execution_id)}>查看证据<Icon name="chevron" size={14}/></button></td></tr>)}</tbody></table></div> : <Empty title={report.grading_status === 'completed' ? '没有匹配的结果' : '评分尚未完成'} description="任务与评分进度将自动更新。"/>}</section><Pager page={trialPage} size={25} total={report.trials_total ?? report.trials.length} onChange={setTrialPage}/><section className="panel"><div className="panel-heading"><div><h2>投递与执行保护</h2><p>查看任务投递、租约代次与需要人工确认的占用</p></div></div><div className="table-scroll"><table><thead><tr><th>工作项</th><th>类型</th><th>状态</th><th>执行代次</th><th>投递次数</th><th>异常</th></tr></thead><tbody>{work.map(w => <tr key={w.id}><td className="mono">{short(w.id)}</td><td>{w.kind === 'grade' ? '评分' : 'Agent 执行'}</td><td><Badge status={w.status}/></td><td>{w.epoch}</td><td>{w.delivery_count}</td><td className="muted">{w.status === 'blocked' ? '远端结果未确认，保留容量；管理员核验后可释放' : w.last_error || '—'}</td></tr>)}</tbody></table></div></section><div className="callout subtle"><Icon name="lock"/><span>配置摘要 <code>{run?.manifest_hash.slice(0, 20)}</code> · 历史批次不会被重新评分覆盖。执行采用持久化投递与租约校验，未知副作用不会被静默重跑。</span></div></details></>}{execution && <Modal title={`执行证据 · ${short(execution.id)}`} wide onClose={() => setExecution(null)}><div className="form-body evidence"><div className="evidence-meta"><Badge status={execution.status}/><span>{execution.latency_ms == null ? '耗时未知' : `${Math.round(execution.latency_ms)} ms`}</span><code>TRACE {short(execution.trace_id)}</code></div><EvidenceFacts api={api} executionId={execution.id} batchId={batch}/><details><summary>最终输出与独立环境快照（原始数据）</summary><Code value={execution.response?.output ?? execution.error ?? '没有可用输出'}/><Code value={execution.environment_evidence ?? '未配置独立环境状态验证'}/></details><h3>原始评分证据</h3>{scores.filter(s => s.execution_id === execution.id).map(s => <section className="score-evidence" key={s.id}><div><strong>{s.instance_id}</strong><span className="muted">{s.result.evaluator_id}</span><Badge status={s.result.grading_status === 'scored' ? s.result.passed ? 'passed' : 'failed' : s.result.grading_status}/>{s.result.score != null && <span className="mono">{s.result.score.toFixed(3)}</span>}</div>{s.result.explanation && <p>{s.result.explanation}</p>}<details><summary>原始 JSON 与哈希</summary><Code value={s.result.evidence}/></details></section>)}<div id="trace-evidence"><TraceView api={api} executionId={execution.id}/></div><details><summary>原始过程观测</summary><Code value={execution.response?.observations ?? {}}/></details></div></Modal>}</>;
}

const gateReasons: Record<string, string> = {
  HARD_CONSTRAINT_OR_CORE_CASE_FAILURE: '检测到硬约束违规或核心用例失败。',
  P95_LATENCY_THRESHOLD: 'P95 延迟超过方案阈值。',
  LATENCY_SAMPLES_INSUFFICIENT: '延迟样本数不足，暂不生成性能通过结论。',
  TOOL_ERROR_RATE_THRESHOLD: '工具调用错误率超过方案阈值。',
  TOOL_EVIDENCE_INSUFFICIENT: '工具观测或样本不足，无法判断错误率门禁。',
  SCORING_COVERAGE_INSUFFICIENT: '评分覆盖率未达到方案要求。',
  ENVIRONMENT_RESET_FAILED: '环境重置失败，需要核验。',
  SUCCESS_RATE_THRESHOLD: '成功率或允许下降幅度未达到方案阈值。',
  INCOMPLETE_OR_VARIABLE_EVIDENCE: '判定覆盖率不足，或存在未知结果与试验波动。',
  EXPLORATORY_OR_INCOMPATIBLE: '探索模式或比较条件不一致，不生成发布通过结论。',
};

export function ComparisonDetail({ api, id }: { api: API; id: string }) {
  const { write } = useAccess();
  const [creating, setCreating] = useState(false);
  const [comparison, setComparison] = useState<Comparison | null>(null), [error, setError] = useState('');
  useEffect(() => { let alive = true; void api.get<Comparison>(`regressions/${id}`).then(c => { if (alive) { setComparison(c); window.dispatchEvent(new CustomEvent('agenteval-scope-comparison',{detail:{candidate_run_id:c.report.candidate.run_id,...((c.report.mode === 'strict' || (c.context?.baseline && c.context?.candidate && c.context.baseline.agent_id === c.context.candidate.agent_id && c.context.baseline.benchmark_version_id === c.context.candidate.benchmark_version_id)) ? { baseline_run_id:c.report.baseline.run_id, baseline_batch_id:c.report.baseline_batch_id } : { baseline_version_id:'' }),candidate_batch_id:c.report.candidate_batch_id}})); } }).catch(e => { if (alive) setError((e as Error).message); }); return () => { alive = false; }; }, [api, id]);
  const r = comparison?.report;
  return <><Back to="/regressions">全部回归报告</Back><Heading eyebrow={`CMP-${short(id)}`} title="版本回归报告" description="固定数据集与评分批次，保留每一项结论的依据。" action={<div className="button-group"><button className="button primary" disabled={!write || !r || creating} onClick={async () => { setCreating(true); try { const decision = await api.post<{ id: string }>('release-decisions', { comparison_id: id }); window.location.hash = `/releases/${decision.id}`; } catch (e) { setError((e as Error).message); } finally { setCreating(false); } }}>生成发布评估</button><button className="button secondary" disabled={!r} onClick={() => void api.download(`regressions/${id}/export`).catch(e => setError(e.message))}>导出回归 JSON</button></div>}/><ErrorBox message={error}/>{!r ? <section className="panel"><Empty title={error ? '无法读取报告' : '正在加载回归报告'}/></section> : <><section className="panel form-body"><ComparisonObjects value={comparison!}/></section><section className={`gate-banner gate-${r.gate.status}`}><span className="gate-icon"><Icon name={r.gate.status === 'passed' ? 'check' : 'compare'} size={26}/></span><div><span className="eyebrow">QUALITY GATE</span><h2>{r.gate.status === 'passed' ? '质量门禁通过' : r.gate.status === 'failed' ? '未通过质量门禁' : '当前证据不足以判断'}</h2><p>{r.gate.reasons.length ? r.gate.reasons.map(reason => gateReasons[reason] || reason).join(' ') : '当前结果满足所有适用门禁条件。'}</p></div><Badge status={r.gate.status}/></section><div className="comparison-metrics"><div className="panel compare-number"><span>基线成功率</span><strong>{pct(r.baseline.success_rate)}</strong><small>覆盖率 {pct(r.baseline.decision_coverage)}</small><a href={`#/runs/${r.baseline.run_id}`}>查看基线<Icon name="arrow" size={14}/></a></div><span className="comparison-arrow"><Icon name="compare" size={27}/></span><div className="panel compare-number"><span>候选成功率</span><strong>{pct(r.candidate.success_rate)}</strong><small>覆盖率 {pct(r.candidate.decision_coverage)}</small><a href={`#/runs/${r.candidate.run_id}`}>查看候选<Icon name="arrow" size={14}/></a></div><div className="panel compare-number delta"><span>成功率变化</span><strong className={r.success_rate_delta != null && r.success_rate_delta < 0 ? 'negative' : 'positive'}>{r.success_rate_delta == null ? '—' : `${r.success_rate_delta > 0 ? '+' : ''}${(r.success_rate_delta * 100).toFixed(1)}`}<em>pp</em></strong><small>百分点 · 按已判定试验计算</small></div></div><div className="changes-grid">{[{ title: '新增失败', keys: r.new_failures, color: 'negative', hint: '基线通过，候选失败' }, { title: '已修复', keys: r.fixed_cases, color: 'positive', hint: '基线失败，候选通过' }, { title: '证据不足 / 波动', keys: r.uncertain_cases, color: 'amber-text', hint: '需要补充证据或更多重复试验' }].map(group => <section className="panel change-card" key={group.title}><h3>{group.title}<span className={group.color}>{group.keys.length}</span></h3><p>{group.hint}</p>{group.keys.length ? group.keys.map(key => <a className="case-change" href={`#/runs/${r.candidate.run_id}`} key={key}><code>{key}</code><Icon name="chevron" size={15}/></a>) : <div className="no-changes">无此类用例</div>}</section>)}</div><section className="panel"><div className="panel-heading"><div><h2>专项指标变化</h2><p>按评分项分别比较；空值表示缺少适用证据。</p></div></div><div className="table-scroll"><table><thead><tr><th>指标</th><th>基线</th><th>候选</th><th>变化</th></tr></thead><tbody>{Object.entries(r.metric_deltas || {}).map(([key, value]) => <tr key={key}><td className="mono">{key}</td><td>{value.baseline?.toFixed(3) ?? '—'}</td><td>{value.candidate?.toFixed(3) ?? '—'}</td><td>{value.delta?.toFixed(3) ?? '—'}</td></tr>)}</tbody></table></div></section><section className="panel"><div className="panel-heading"><div><h2>比较协议</h2><p>报告绑定固定批次，后续重评不会改写当前报告</p></div><span className="tag">{r.mode === 'strict' ? '严格比较' : '探索比较'}</span></div><dl className="protocol-list"><div><dt>可比性校验</dt><dd>{r.compatible ? '一致' : '存在差异'}</dd></div><div><dt>基线评分批次</dt><dd className="mono">{r.baseline_batch_id}</dd></div><div><dt>候选评分批次</dt><dd className="mono">{r.candidate_batch_id}</dd></div><div><dt>条件差异</dt><dd>{r.differences.join('、') || '无'}</dd></div></dl></section></>}</>;
}
