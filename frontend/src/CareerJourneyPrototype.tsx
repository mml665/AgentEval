import { useEffect, useState } from 'react';
import evidence from './careerJourneyEvidence.json';
import { useAccess } from './Auth';
import { Badge, Code, ErrorBox, Heading } from './ui';

const phases = ['查看结果', '核对证据', '人工确认', '关联问题', '保存回归用例', '新版本复测', '并排比较', '更新问题状态'];
const [baseline, candidate] = evidence.experiments;
type Verdict = '' | 'passed' | 'failed' | 'unknown';
type Opinion = { verdict: Verdict; reason: string; category: string };
type Review = Opinion & { id: string; entry: number; reviewer: string; submittedAt: string; blindLayout: boolean };
interface Scene { task: string; context: string; required: string; forbidden: string; success: string; expected: string; confirmed: boolean; mode: 'single' | 'script'; script: string }
interface Issue { id: string; title: string; owner: string; status: string; createdAt: string; occurrences: { executionId: string; runId: string; versionId: string; verified: boolean }[] }
interface State {
  schema: number; sourceHash: string; step: number; evidenceChecked: boolean; entry: number; reviewer: string; blind: boolean;
  drafts: Record<string, Opinion>; reviews: Review[]; disputes: number[]; arbitration: { entry: number; verdict: Verdict; reason: string; submittedAt: string }[];
  issue: Issue | null; issueTitle: string; owner: string; fixNote: string; scene: Scene;
  caseDraft: null | { id: string; scene: Scene; sourceRunId: string; sourceExecutionId: string; sourceCaseKey: string; input: typeof baseline.input; outputReference: typeof baseline.documents; savedAt: string };
  retestResult: string; experimentName: string; changeNote: string; compared: boolean; scopeConfirmed: boolean;
  events: { action: string; time: string }[]; updatedAt: string;
  reviewReturnStep?: number | null;
}
function initial(): State {
  return { schema: 1, sourceHash: evidence.raw_report_sha256, step: 0, evidenceChecked: false, entry: 0, reviewer: 'A', blind: false,
    drafts: {}, reviews: [], disputes: [], arbitration: [], issue: null, issueTitle: '大小写差异导致相关文档漏召回', owner: '', fixNote: '',
    scene: { task: '检索 dependency injection 的相关官方资料', context: '固定的 FastAPI 公开文档；检索 Top 1；大小写不应改变相关性。', required: '返回支持该查询的相关文档，并保留检索证据。', forbidden: '', success: '对照开发相关性标签，核验 Top 1 是否包含 fastapi-features.md。', expected: '', confirmed: false, mode: 'single', script: '' },
    caseDraft: null, retestResult: '', experimentName: 'Career 检索大小写修复对比', changeNote: '比较原始分词与 casefold 规范化；只说明这一条开发样例。', compared: false, scopeConfirmed: false, events: [], updatedAt: '', reviewReturnStep: null };
}
const verdictLabel: Record<string, string> = { passed: '通过', failed: '不通过', unknown: '证据不足' };
const names = ['原始检索版本', '大小写规范化候选'];

export function CareerJourneyPrototype() {
  const { identity } = useAccess();
  const storageKey = `agenteval-career-prototype-v1:${identity?.id || identity?.kind || 'shared'}:${baseline.execution_id}`;
  const [loaded] = useState(() => {
    try {
      const raw = localStorage.getItem(storageKey);
      if (!raw) return { state: initial(), error: '' };
      const value = JSON.parse(raw) as State;
      if (value.schema !== 1 || value.sourceHash !== evidence.raw_report_sha256 || !Array.isArray(value.reviews) || !Array.isArray(value.events)) throw Error();
      return { state: value, error: '' };
    } catch { return { state: initial(), error: '本机原型草稿无法读取，已停止自动覆盖。可清除该原型草稿后重新开始。' }; }
  });
  const [state, setState] = useState(loaded.state), [storageError, setStorageError] = useState(loaded.error), [error, setError] = useState('');
  const [pendingOnly, setPendingOnly] = useState(false);
  const [arbitrationVerdict, setArbitrationVerdict] = useState<Verdict>(''), [arbitrationReason, setArbitrationReason] = useState('');
  useEffect(() => {
    if (storageError) return;
    try { localStorage.setItem(storageKey, JSON.stringify(state)); }
    catch { setStorageError('本机存储失败，当前修改尚未保存。请勿关闭页面；释放浏览器存储后重试。'); }
  }, [state, storageKey, storageError]);
  function update(patch: Partial<State>, action?: string) {
    setError('');
    setState(old => ({ ...old, ...patch,
      ...(patch.scene ? { retestResult: '', compared: false, scopeConfirmed: false } : {}),
      ...((patch.scene || patch.reviews || patch.disputes || patch.arbitration) && old.issue?.occurrences.some(o => o.verified) ? {
        issue: { ...old.issue, status: '条件或意见已更新，需重新验证', occurrences: old.issue.occurrences.map(o => ({ ...o, verified: false })) }, scopeConfirmed: false,
      } : {}),
      updatedAt: new Date().toISOString(), events: action ? [...old.events, { action, time: new Date().toISOString() }] : old.events }));
  }
  function go(step: number) { update({ step }); }
  const reviewKey = `${state.entry}:${state.reviewer}`;
  const draft: Opinion = state.drafts[reviewKey] || { verdict: '', reason: '', category: 'retrieval' };
  const submitted = state.reviews.find(r => r.entry === state.entry && r.reviewer === state.reviewer);
  const reviewEntries = evidence.experiments.map((_, index) => index).filter(index => !pendingOnly || !state.reviews.some(r => r.entry === index && r.reviewer === state.reviewer));
  useEffect(() => {
    if (pendingOnly && reviewEntries.length && !reviewEntries.includes(state.entry)) update({ entry: reviewEntries[0] });
  }, [pendingOnly, state.entry, state.reviewer, state.reviews]);

  const entry = evidence.experiments[state.entry];
  function effectiveOpinion(entry: number): Verdict {
    if (state.disputes.includes(entry)) return state.arbitration.filter(a => a.entry === entry).at(-1)?.verdict || 'unknown';
    const opinions = new Set(state.reviews.filter(r => r.entry === entry).map(r => r.verdict));
    return opinions.size === 1 ? [...opinions][0] : opinions.size ? 'unknown' : '';
  }
  const baselineConfirmed = effectiveOpinion(0) === 'failed';
  const candidateConfirmed = effectiveOpinion(1) === 'passed';
  const remaining = 4 - state.reviews.length;
  const caseCurrent = Boolean(state.caseDraft && JSON.stringify(state.caseDraft.scene) === JSON.stringify(state.scene));
  const unresolvedDispute = state.disputes.some(entry => {
    const latest = state.arbitration.filter(a => a.entry === entry).at(-1);
    return !latest || latest.verdict === 'unknown';
  });
  function reviewDraft(patch: Partial<Opinion>) { update({ drafts: { ...state.drafts, [reviewKey]: { ...draft, ...patch } } }); }
  function submitReview() {
    if (submitted) return;
    if (!draft.verdict || draft.reason.trim().length < 8) return setError('请选择判断并填写至少 8 个字的证据理由；空白或暂存不算已复核。');
    const review: Review = { ...draft, id: crypto.randomUUID(), entry: state.entry, reviewer: state.reviewer, submittedAt: new Date().toISOString(), blindLayout: state.blind };
    const disagreement = state.reviews.some(r => r.entry === state.entry && r.verdict !== review.verdict);
    update({ reviews: [...state.reviews, review], disputes: disagreement && !state.disputes.includes(state.entry) ? [...state.disputes, state.entry] : state.disputes }, `保存原型复核意见：角色 ${state.reviewer}，条目 ${state.entry + 1}。不属于独立人工标签。`);
  }
  function createIssue() {
    if (!state.evidenceChecked || !baselineConfirmed || !state.issueTitle.trim()) return setError('先核对证据并提交原始条目的不通过意见，再填写问题名称。');
    if (state.issue) return go(4);
    update({ issue: { id: crypto.randomUUID(), title: state.issueTitle, owner: state.owner, status: '待修复', createdAt: new Date().toISOString(),
      occurrences: [{ executionId: baseline.execution_id, runId: baseline.run_id, versionId: baseline.version_id, verified: false }] } }, '创建原型问题并关联原始发生记录；原始评分未修改。');
  }
  function saveCase() {
    if (!state.issue) return setError('请先关联问题，以便保留从问题到回归草稿的来源。');
    if (!state.scene.expected.trim() || !state.scene.confirmed) return setError('请主动填写并确认预期行为。实际输出只作参考，不会自动成为标准答案。');
    if (state.scene.mode === 'script' && !state.scene.script.trim()) return setError('请填写固定多轮脚本；原型不执行动态用户模拟。');
    update({ caseDraft: { id: state.caseDraft?.id || crypto.randomUUID(), scene: { ...state.scene }, sourceRunId: baseline.run_id, sourceExecutionId: baseline.execution_id, sourceCaseKey: baseline.case_key, input: baseline.input, outputReference: baseline.documents, savedAt: new Date().toISOString() } }, '保存原型回归草稿；尚未发布到正式测试集。');
  }
  function recordVerification() {
    if (!state.issue || !state.compared || !baselineConfirmed || !candidateConfirmed || !state.scopeConfirmed || unresolvedDispute) return setError('需要原始失败和候选通过的原型意见、已核对比较及适用范围确认，并处理未决争议。缺项时不能标记验证完成。');
    update({ issue: { ...state.issue, status: '该发生记录已验证，问题范围待确认', occurrences: state.issue.occurrences.map(o => o.executionId === baseline.execution_id ? { ...o, verified: true } : o) } }, '记录样例修复验证；仅覆盖所关联发生记录，不自动关闭整个问题或放行发布。');
  }
  function RuleList() {
    const current = state.blind && state.step === 2 ? null : state.step === 0 ? baseline : entry;
    return <section aria-label="判断清单"><h3>判断清单</h3><div className="table-scroll"><table><thead><tr><th>业务判断</th><th>对象／方法</th><th>所需证据</th><th>结果与差异</th></tr></thead><tbody>
      <tr><td>是否召回相关官方资料</td><td>检索结果 · 确定规则</td><td>完整检索记录 + 开发相关性标签</td><td>{current ? <>{current.verdict === 'failed' ? '未通过：Top 1 未返回期望文档。' : '通过：Top 1 返回期望文档。'}<details><summary>技术实现</summary>RAG recall@1：{current.score}；开发阈值 1。</details></> : '盲评布局中隐藏自动判断'}</td></tr>
      <tr><td>是否调用了真实检索组件</td><td>组件执行 · 已采集轨迹</td><td>career.BM25Index.search 的输入／输出记录</td><td>已采集组件埋点范围；不等于独立业务终态。</td></tr>
      <tr><td>是否完成完整岗位／简历业务</td><td>业务完成 · 待配置</td><td>业务任务、履历证据及独立结果</td><td>不适用本条组件任务；不能据此判断 Career 全部业务。</td></tr>
      <tr><td>独立人工验收是否通过</td><td>人工判断</td><td>真实独立评审、冻结标签与仲裁</td><td>证据不足；原型角色意见不计入正式验收。</td></tr>
    </tbody></table></div></section>;
  }
  return <div className="journey-prototype">
    <Heading eyebrow="WORKFLOW PROTOTYPE" title="Career · 从失败到修复对比" description="先验证操作是否连贯。使用真实历史证据，草稿与原型意见保存在本机浏览器，不改写正式评测、问题或人工标签。"/>
    <div className="callout prototype-boundary"><strong>可操作原型 · 非正式工作台</strong><span>{evidence.scope} 两条真实执行对应一个独立用例。当前不发起新调用；复测步骤选择已有修复运行。</span></div>
    <div className="journey-context"><strong>Agent：Career / BM25 检索组件</strong><span>数据：固定公开资料 + 开发标签</span><span>正式验收：证据不足</span>{!(state.step === 2 && state.blind) && <span>版本：原始分词 → casefold 规范化</span>}</div>
    <nav className="journey-chain" aria-label="产品主流程">{['Agent', '评测', '问题', '修复', '对比'].map((name, i) => <span key={name}>{i > 0 && <span aria-hidden="true"> → </span>}{name}</span>)}</nav>
    <section className="panel journey-todos"><div><strong>继续上次操作</strong><p>{state.updatedAt ? `已保存于 ${new Date(state.updatedAt).toLocaleString()} · 当前：${phases[state.step]}` : '从真实失败记录开始，先核对任务和证据。'}</p></div><div><strong>原型待办</strong><p>{remaining} 份角色复核未提交 · {state.issue ? state.issue.occurrences.filter(o => !o.verified).length : 0} 条已关联发生记录待验证</p></div><button className="button primary" onClick={() => go(state.step)}>继续{phases[state.step]}</button></section>
    <nav className="journey-steps" aria-label="失败修复步骤">{phases.map((label, index) => <button key={label} aria-current={state.step === index ? 'step' : undefined} className={`button ${state.step === index ? 'primary' : 'secondary'}`} onClick={() => go(index)}>{index + 1}. {label}</button>)}</nav>
    <ErrorBox message={error || storageError}/>
    {storageError && <button className="button secondary" onClick={() => { if (window.confirm('仅清除这个浏览器中的 Career 原型草稿；不影响正式运行。继续？')) { localStorage.removeItem(storageKey); setState(initial()); setStorageError(''); } }}>清除无法读取的原型草稿</button>}

    {state.step === 0 && <section className="panel form-body"><h2>任务与真实失败</h2><h3>用户要完成什么</h3><p>检索 “dependency injection” 的相关官方文档，返回 Top 1。</p><h3>实际做了什么</h3><p>组件执行完成，但原始版本返回了空文档集合。后续的大小写规范化版本召回了 fastapi-features.md。</p><p><Badge status="failed"/> 原始方案判定未通过；这不是模型回答或简历业务失败。</p><RuleList/><button className="button primary" onClick={() => go(1)}>核对原始执行证据</button></section>}

    {state.step === 1 && <section className="panel form-body"><h2>核对证据，而不是只看分数</h2><p>查询条件：{baseline.input.query} · Top {baseline.input.k}</p><p>期望来源：<a href={evidence.source_url} target="_blank" rel="noreferrer">FastAPI 固定版本官方文档</a></p><blockquote>{evidence.reference_excerpt}</blockquote><p>实际返回：{baseline.documents.length} 篇；原始自动评分 recall@1 为 {baseline.score}。相关性标签由开发者编写，未进行独立人工冻结。</p><div className="journey-evidence">{baseline.spans.map(span => <article key={span.span_id}><strong>{span.name}</strong><p>状态 {span.status} · {span.duration_ms.toFixed(2)} ms</p><details><summary>实际输入、输出与来源记录</summary><Code value={span}/></details></article>)}</div><p>这些轨迹来自执行包装器和组件埋点。独立业务环境状态未采集，不声称已核验真实业务终态。</p><label className="field"><span><input type="checkbox" checked={state.evidenceChecked} onChange={e => update({ evidenceChecked: e.target.checked })}/> 我已核对查询、参考资料与实际检索记录。</span></label><button className="button primary" disabled={!state.evidenceChecked} onClick={() => go(2)}>进入连续复核视图</button></section>}

    {state.step === 2 && <section className="panel form-body"><h2>连续复核工作视图</h2><div className="callout">角色 A／B 与盲评均为交互演示，不是两名独立评审。当前会话已可见自动结果，不能作为有效盲评实验。</div><div className="journey-review-controls"><label className="field"><span>原型复核角色</span><select aria-label="原型复核角色" value={state.reviewer} onChange={e => update({ reviewer: e.target.value })}><option value="A">角色 A（演示）</option><option value="B">角色 B（演示）</option></select></label><label className="field"><span>执行条目</span><select aria-label="执行条目" value={state.entry} onChange={e => update({ entry: Number(e.target.value) })}>{reviewEntries.map(index => <option value={index} key={index}>{state.blind ? `匿名条目 0${index + 1}` : index === 0 ? '原始版本 · 真实执行' : '修复候选 · 真实执行'}</option>)}{!reviewEntries.length && <option value={state.entry}>该角色全部条目已提交</option>}</select></label><label><input type="checkbox" checked={pendingOnly} onChange={e => setPendingOnly(e.target.checked)}/> 仅看待复核</label><label><input type="checkbox" checked={state.blind} onChange={e => update({ blind: e.target.checked })}/> 盲评布局：隐藏自动分数和版本身份</label></div><p>已提交 {state.reviews.length}/4 份原型意见；暂存不计入完成。2 条执行 / 1 个独立用例。</p>
      <div className="journey-review-columns"><section><h3>任务、上下文与参考</h3><p>查询：{entry.input.query}</p><p>固定 FastAPI 公开资料；Top 1 相关性开发标签指向 fastapi-features.md。</p><blockquote>{evidence.reference_excerpt}</blockquote><p>人工意见应说明召回结果是否得到资料支持；不能将已有标签当作独立人工事实。</p></section><section><h3>实际输出与必要过程</h3><p>返回文档：{entry.documents.map(d => d.id).join('、') || '空集合'}</p><p>组件已执行；没有该任务的 LLM 请求或独立业务终态。</p>{!state.blind && <><p>自动判断：{verdictLabel[entry.verdict]} · recall@1 {entry.score}</p><details><summary>执行过程详情</summary><Code value={entry.spans}/></details></>}</section><section><h3>你的判断</h3>{submitted ? <><strong>已提交，原始意见保留</strong><p>{verdictLabel[submitted.verdict]}：{submitted.reason}</p><p>类型：{submitted.category} · {new Date(submitted.submittedAt).toLocaleString()}</p></> : <><label className="field"><span>复核结论</span><select aria-label="复核结论" value={draft.verdict} onChange={e => reviewDraft({ verdict: e.target.value as Verdict })}><option value="">尚未判断</option><option value="passed">通过</option><option value="failed">不通过</option><option value="unknown">证据不足</option></select></label><label className="field"><span>证据理由（至少 8 个字）</span><textarea value={draft.reason} onChange={e => reviewDraft({ reason: e.target.value })} maxLength={4000}/></label><label className="field"><span>问题类型</span><select aria-label="问题类型" value={draft.category} onChange={e => reviewDraft({ category: e.target.value })}><option value="retrieval">检索漏召回</option><option value="evidence">证据缺失</option><option value="other">其他／待确认</option></select></label><button className="button secondary" onClick={() => update({}, '暂存原型复核，未计入已复核。')}>暂存意见</button><button className="button primary" onClick={submitReview}>提交本条原型复核</button></>}{!state.blind && <div>{state.reviews.filter(r => r.entry === state.entry).map(r => <p key={r.id}>角色 {r.reviewer}：{verdictLabel[r.verdict]} · {r.reason}</p>)}</div>}<div className="button-group"><button className="button secondary" disabled={state.disputes.includes(state.entry)} onClick={() => update({ disputes: [...state.disputes, state.entry] }, '标记原型争议，保留所有原始意见。')}>标记争议</button><button className="button secondary" disabled={state.entry === 1} onClick={() => update({ entry: state.entry + 1 })}>下一条执行</button></div></section></div>
      {state.disputes.includes(state.entry) && <details><summary>争议仲裁演示（不覆盖原始意见）</summary><p>此处只演示独立保存仲裁意见；正式评审身份和权限尚未接线。</p><label className="field"><span>仲裁结论</span><select aria-label="仲裁结论" value={arbitrationVerdict} onChange={e => setArbitrationVerdict(e.target.value as Verdict)}><option value="">请选择</option><option value="passed">通过</option><option value="failed">不通过</option><option value="unknown">证据不足</option></select></label><label className="field"><span>仲裁理由</span><textarea value={arbitrationReason} onChange={e => setArbitrationReason(e.target.value)}/></label><button className="button secondary" disabled={!arbitrationVerdict || arbitrationReason.trim().length < 8} onClick={() => { update({ arbitration: [...state.arbitration, { entry: state.entry, verdict: arbitrationVerdict, reason: arbitrationReason, submittedAt: new Date().toISOString() }] }, '新增原型仲裁意见，原始复核意见未变。'); setArbitrationReason(''); setArbitrationVerdict(''); }}>追加仲裁意见</button>{state.arbitration.filter(a => a.entry === state.entry).map((a, i) => <p key={i}>{verdictLabel[a.verdict]}：{a.reason}</p>)}</details>}<button className="button primary" onClick={() => update({ step: state.reviewReturnStep ?? 3, reviewReturnStep: null })}>{state.reviewReturnStep === 6 ? '返回并排比较' : state.reviewReturnStep === 7 ? '返回问题验证' : '继续关联问题'}</button></section>}

    {state.step === 3 && <section className="panel form-body"><h2>问题与发生记录分开保留</h2><p>一次严重失败也可建问题，无需凑重复阈值。相同用例的重复执行不等于多个受影响用户。</p><label className="field"><span>问题模式名称</span><input value={state.issueTitle} onChange={e => update({ issueTitle: e.target.value })} disabled={!!state.issue} maxLength={160}/></label><label className="field"><span>负责人（原型说明）</span><input value={state.owner} onChange={e => update({ owner: e.target.value })} disabled={!!state.issue}/></label>{state.issue ? <><h3>{state.issue.title}</h3><p>状态：{state.issue.status} · 负责人：{state.issue.owner || '未分配'}</p><p>发生记录 {state.issue.occurrences.length} 条 · 独立用例 1 条 · 受影响用户数未知</p><p>首次／最近发生：{new Date(baseline.created_at).toLocaleString()}</p><p>已关联原始版本和源执行；修复候选通过不会被当作第二次失败发生。</p><details><summary>发生记录来源</summary><Code value={state.issue.occurrences}/></details></> : <button className="button primary" onClick={createIssue}>创建并关联原型问题</button>}<button className="button secondary" disabled={!state.issue} onClick={() => go(4)}>继续形成回归草稿</button></section>}

    {state.step === 4 && <section className="panel form-body"><h2>用业务条件形成回归草稿</h2><p>输入、上下文和来源已预填。实际失败输出只作参考；预期行为需要你明确填写和确认。</p>{(['task', 'context', 'required', 'forbidden', 'success', 'expected'] as const).map((field, i) => <label className="field" key={field}><span>{['用户要完成什么任务', '已知条件与必要上下文', '必须完成哪些动作', '不允许发生什么', '怎样独立确认成功', '预期行为（必须主动填写）'][i]}</span><textarea value={state.scene[field]} maxLength={4000} onChange={e => update({ scene: { ...state.scene, [field]: e.target.value, confirmed: false } })}/></label>)}<label className="field"><span>任务交互方式</span><select aria-label="任务交互方式" value={state.scene.mode} onChange={e => update({ scene: { ...state.scene, mode: e.target.value as Scene['mode'], confirmed: false } })}><option value="single">单轮任务</option><option value="script">固定多轮脚本（草稿，不执行）</option></select></label>{state.scene.mode === 'script' && <label className="field"><span>固定脚本（按顺序列出用户输入）</span><textarea value={state.scene.script} onChange={e => update({ scene: { ...state.scene, script: e.target.value, confirmed: false } })}/></label>}<h3>推荐判断规则</h3><p>检索结果对照已确认相关性标签：可复用现有 RAG 规则。技术阈值和正式数据集发布仍需确认。</p><p>新增的任意禁止行为、事实约束和多轮条件：<strong>待配置</strong>，当前没有自动检查。动态用户模拟暂缓。</p><details><summary>实际输出参考（不会转成标准答案）</summary><Code value={baseline.documents}/></details><label className="field"><span><input type="checkbox" checked={state.scene.confirmed} onChange={e => update({ scene: { ...state.scene, confirmed: e.target.checked } })}/> 我已根据参考证据确认预期行为，实际输出没有被当作标准答案。</span></label><button className="button primary" onClick={saveCase}>保存回归草稿</button>{state.caseDraft && <p role="status">回归草稿已保存，保留源运行、执行和用例编号；尚未加入正式测试集。修改业务条件后需再次保存。</p>}<button className="button secondary" disabled={!caseCurrent || !state.scene.confirmed} onClick={() => go(5)}>继续查看新版本复测</button></section>}

    {state.step === 5 && <section className="panel form-body"><h2>新版本复测 · 原型接线边界</h2><p>本轮不新建执行、不消耗模型额度。下方选择真实存在的历史候选运行，演练来源保持和结果接续；不是刚刚运行的新结果。</p><label className="field"><span>修复说明</span><textarea value={state.fixNote} onChange={e => update({ fixNote: e.target.value })} placeholder="说明修改了什么，以及预期修复范围。"/></label><p>候选：casefold 规范化 · 同一查询与测试集内容 · 同一评分定义</p><p>历史执行时间：{new Date(candidate.created_at).toLocaleString()} · 组件执行完成 · 自动检索评分通过</p><p>范围：1 条代表用例，不能自动代表完整测试集。该组件执行没有 LLM 请求；当前默认 qwen3.8-max 不会改写历史。</p><button className="button primary" disabled={!caseCurrent || !state.scene.confirmed || state.fixNote.trim().length < 8} onClick={() => update({ retestResult: candidate.run_id }, '选择已有真实候选复测结果；未创建新的运行。')}>关联已有真实候选结果</button><button className="button secondary" disabled title="原型仅复用已有记录，正式复测提交将在后续接入。">发起新复测（待正式接线）</button>{state.retestResult && <p role="status">候选结果已关联，原始失败仍保留。</p>}<button className="button secondary" disabled={!state.retestResult} onClick={() => go(6)}>进入同一用例并排比较</button></section>}

    {state.step === 6 && <section className="panel form-body"><h2>先解释变更，再比较结果</h2><label className="field"><span>实验名称</span><input value={state.experimentName} onChange={e => update({ experimentName: e.target.value })}/></label><label className="field"><span>变更说明</span><textarea value={state.changeNote} onChange={e => update({ changeNote: e.target.value })}/></label><h3>哪些条件相同</h3><p>固定查询与文档快照；测试集内容哈希{baseline.benchmark_hash === candidate.benchmark_hash ? '一致' : '不同'}；评分定义哈希{baseline.profile_hash === candidate.profile_hash ? '一致' : '不同'}。版本身份与分词规范化发生变化。</p><p>本历史对照没有调用语言模型，不做模型归因。如果正式对比发现模型、测试集或评分同时变化，应标记多因素变化。</p><p>优先看新增失败：{evidence.comparison.new_failures.length} 条；已修复：{evidence.comparison.fixed_cases.length} 条；无法确认：{evidence.comparison.uncertain_cases.length} 条。范围仅为当前组件诊断，不含其他业务用例。</p><div className="journey-comparison">{evidence.experiments.map((x, i) => <section key={x.run_id}><h3>{names[i]}</h3><p>同一任务：{x.input.query}</p><p>实际返回：{x.documents.map(d => d.id).join('、') || '空集合'}</p><p>检索 recall@1：{x.score} · <Badge status={x.verdict}/></p><p>业务完成：本组件任务不涵盖完整业务</p><p>证据：2 个埋点 Span；独立业务终态缺失</p><p>资源消耗：未发生 LLM 请求；不推算总金额</p><details><summary>固定来源身份与过程</summary><Code value={{ run_id: x.run_id, batch_id: x.batch_id, version_id: x.version_id, manifest_hash: x.manifest_hash, spans: x.spans }}/></details></section>)}</div><p>本条开发门禁通过不等于人工校准或生产发布通过。</p>{!candidateConfirmed && <div className="callout"><span>候选自动评分通过，原型复核仍未确认。可保留当前实验说明，核对候选后直接回到比较。</span><button className="button secondary" onClick={() => update({ entry: 1, step: 2, reviewReturnStep: 6 })}>核对候选并补充原型复核</button></div>}<button className="button primary" disabled={!state.retestResult || state.changeNote.trim().length < 8} onClick={() => update({ compared: true }, '核对已有真实版本并排比较；未将代表样本外推为全量结论。')}>记录已核对比较</button><button className="button secondary" disabled={!state.compared || !candidateConfirmed || unresolvedDispute} onClick={() => go(7)}>更新问题验证状态</button></section>}

    {state.step === 7 && <section className="panel form-body"><h2>记录修复验证，保留问题范围</h2><p>原始失败意见：{baselineConfirmed ? '已有原型不通过意见' : '未提交'}；候选通过意见：{candidateConfirmed ? '已有原型通过意见' : '未提交'}。</p><p>两个角色与仲裁意见均分别保存，空白／暂存不会计入提交。自动评分和原始发生证据始终保留。</p><label className="field"><span><input type="checkbox" checked={state.scopeConfirmed} onChange={e => update({ scopeConfirmed: e.target.checked })}/> 我确认该验证仅覆盖本条用例与发生记录，不代表全部问题或正式业务已经解决。</span></label><button className="button primary" onClick={recordVerification}>记录该次修复验证</button><p role="status">原型问题状态：{state.issue?.status || '尚未关联问题'}</p><p>正式验收：证据不足。正式问题生命周期、人工身份权限和回归发布尚未接线，原型不会自动发布。</p><button className="button secondary" onClick={() => update({ step: 2, entry: candidateConfirmed ? 0 : 1, reviewReturnStep: 7 })}>返回补充复核意见</button></section>}

    {!(state.step === 2 && state.blind) && <details className="panel form-body"><summary>来源、保存范围与原型操作历史</summary><p>草稿自动保存在当前浏览器；换设备、清除浏览器数据不会同步。共享 Token 模式下不构成个人身份审计。</p><p>原始运行：{baseline.run_id}；用例：{baseline.case_key}；平台代码：{evidence.platform_revision}。</p><Code value={{ component: 'career.BM25Index', project_id: baseline.project_id, source_version_id: baseline.version_id, candidate_version_id: candidate.version_id, source_run_id: baseline.run_id, source_execution_id: baseline.execution_id, case_key: baseline.case_key }}/><p>原始报告 SHA-256：{evidence.raw_report_sha256}</p><p><a href="https://github.com/mml665/AgentEval/blob/main/docs/acceptance/2026-12-02/hybrid-summary.json" target="_blank" rel="noreferrer">打开已发布的历史证据摘要</a> · <a href="https://github.com/fastapi/fastapi/blob/40e33e492dbf4af6172997f4e3238a32e56cbe26/LICENSE" target="_blank" rel="noreferrer">公开资料 MIT 许可</a></p>{state.events.map((event, i) => <p key={i}>{new Date(event.time).toLocaleString()} · {event.action}</p>)}<details><summary>公开资料许可（MIT）</summary><Code value={evidence.source_license_notice}/></details><p>正式接线时应使用服务端权限、持续保存、独立评审与不可覆盖的仲裁记录；这里的角色切换和本地数据不提供这些保证。</p></details>}
  </div>;
}
