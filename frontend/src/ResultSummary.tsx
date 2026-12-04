import { lazy, Suspense, useEffect, useRef, useState } from 'react';
import type { API } from './api';
import { Badge, Code, Empty, ErrorBox, Modal, Pager } from './ui';
import { SourceView } from './Discovery';
import { TraceView } from './TraceView';
const SafeMarkdown=lazy(()=>import('./SafeMarkdown').then(m=>({default:m.SafeMarkdown})));
import { finding,checkSummary,ruleNames } from './businessText';

export interface ResultRow {
  case_key: string; business_name: string; actual_task: { text: string; source: string; note: string; missing_parameters: boolean };
  actual_preview: string; task: unknown; actual: unknown; source_case_id: string; verdict: string;
  execution_id: string | null; execution_status: string; error: unknown;
  checks: { instance_id: string; passed: boolean | null; status: string; explanation: string; summary_zh?: string|null; required: boolean }[];
  state_evidence: { status: string; reason: string };
}
interface Story {
  context: { stage: string; human_review: string; registration: string; source: { kinds: string[]; details: string; urls: string[] } };
  items: ResultRow[]; total: number; release: string;
}
const evidenceNames: Record<string,string> = { obtained: '已取得', missing: '缺失', not_applicable: '不适用本方案' };

export function ResultSummary({ api, runId, batchId, refreshKey = '', workflow }: {
  api: API; runId: string; batchId: string; refreshKey?: string; workflow?: (row: ResultRow) => React.ReactNode;
}) {
  const params = new URLSearchParams(window.location.hash.split('?')[1] || '');
  const [filter, setFilter] = useState(['all','failed','unknown','execution_error'].includes(params.get('result_filter') || '') ? params.get('result_filter')! : 'all');
  const [page, setPage] = useState(Math.max(0, Math.min(100000, Number(params.get('result_page')) || 0)));
  const [value, setValue] = useState<Story>(), [detail, setDetail] = useState<ResultRow>(), [selected, setSelected] = useState<ResultRow>();
  const [error, setError] = useState(''), [detailError, setDetailError] = useState(''), [showTrace, setShowTrace] = useState(false), [loading,setLoading] = useState(false);
  const scroll = useRef(0);
  const checksRef=useRef<HTMLElement>(null),answerRef=useRef<HTMLElement>(null),repairRef=useRef<HTMLDivElement>(null);
  function jump(target:HTMLElement|null){target?.scrollIntoView({block:'start'});target?.focus({preventScroll:true});}
  const restoreExecution=useRef(params.get('result_execution'));
  useEffect(()=>{if(value&&restoreExecution.current){const row=value.items.find(r=>r.execution_id===restoreExecution.current);if(row){restoreExecution.current=null;setSelected(row);}}},[value]);
  useEffect(() => {
    let live = true; setLoading(true); setValue(undefined);
    const url = new URLSearchParams(window.location.hash.split('?')[1] || '');
    url.set('result_filter',filter); url.set('result_page',String(page));
    history.replaceState(null,'',`${window.location.hash.split('?')[0]}?${url}`);
    api.get<Story>(`evaluations/${runId}/story?grading_batch_id=${batchId}&case_filter=${filter}&offset=${page*10}&limit=10&summaries_only=true`)
      .then(v => { if(live){ setValue(v); setError(''); } }).catch(e=>{if(live)setError(e.message);}).finally(()=>{if(live)setLoading(false);});
    return ()=>{live=false;};
  },[api,runId,batchId,filter,page,refreshKey]);
  useEffect(()=>{
    if(!selected?.execution_id)return;
    let live=true;setDetail(undefined);setDetailError('');setShowTrace(false);
    api.get<Story>(`evaluations/${runId}/story?grading_batch_id=${batchId}&execution_id=${selected.execution_id}&limit=1`)
      .then(v=>{if(live)setDetail(v.items[0]);}).catch(e=>{if(live)setDetailError(e.message);});
    return ()=>{live=false;};
  },[api,runId,batchId,selected]);
  function close(){if(!window.dispatchEvent(new Event('agenteval-before-case-close',{cancelable:true})))return;restoreExecution.current=null;setSelected(undefined);const u=new URLSearchParams(window.location.hash.split('?')[1]||'');u.delete('result_execution');history.replaceState(null,'',window.location.hash.split('?')[0]+'?'+u);requestAnimationFrame(()=>window.scrollTo({top:scroll.current,behavior:'instant'}));}
  return <section className="panel result-summary" aria-label="业务结果解读"><div className="panel-heading"><div><h2>用例摘要</h2><p>先定位失败或证据不足，再查看回答和执行证据。</p></div><label className="field"><span>结果筛选</span><select aria-label="结果筛选" value={filter} onChange={e=>{setFilter(e.target.value);setPage(0);}}><option value="all">全部用例</option><option value="failed">未通过</option><option value="unknown">证据不足／尚未判定</option><option value="execution_error">执行异常</option></select></label></div>
    <div className="summary-meta"><ErrorBox message={error}/>{value&&<><div className="summary-badges"><span className="tag">{value.context.stage==='acceptance'?'正式验收任务':'开发诊断'}</span><span className="tag">{value.context.human_review==='reviewed'?'人工复核已登记':'人工复核待完成'}</span></div><details><summary>数据来源与验收范围</summary><SourceView source={value.context.source} note={value.context.registration}/><p>{value.release}</p></details></>}</div>
    {loading?<p role="status" className="form-body">正在读取用例摘要…</p>:value?.items.length?<div className="table-scroll"><table className="case-summary-table"><thead><tr><th>业务用例／实际任务</th><th>执行</th><th>方案判定</th><th>评分摘要／回答预览</th><th>操作</th></tr></thead><tbody>{value.items.map(row=><tr key={row.execution_id||row.case_key}><td><strong>{row.business_name}</strong><p className="case-task-preview">{row.actual_task.text.slice(0,110)}</p>{row.actual_task.missing_parameters&&<small>部分执行参数未采集</small>}</td><td><Badge status={row.execution_status}/></td><td><Badge status={row.verdict}/></td><td><Finding row={row}/></td><td><button className="button secondary" disabled={!row.execution_id} onClick={()=>{scroll.current=window.scrollY;const u=new URLSearchParams(window.location.hash.split('?')[1]||'');u.set('result_execution',row.execution_id!);history.replaceState(null,'',window.location.hash.split('?')[0]+'?'+u);setSelected(row);}}>查看用例详情</button></td></tr>)}</tbody></table></div>:<Empty title="没有符合条件的用例" description="可切换筛选，或刷新后查看仍在执行的任务。"/>}
    {value&&<Pager loading={loading} page={page} total={value.total} size={10} onChange={setPage}/>}
    {selected&&<Modal title={selected.business_name} wide className="case-result-modal" onClose={close}><div className="form-body case-result-detail"><nav className="case-detail-nav" aria-label="用例详情快捷操作"><button className="button secondary" onClick={close}>返回用例列表</button><button className="button secondary" onClick={()=>jump(checksRef.current)}>查看判断清单</button><button className="button secondary" onClick={()=>jump(answerRef.current)}>阅读实际回答</button>{workflow&&<button className="button primary" onClick={()=>jump(repairRef.current)}>前往修复与复测</button>}</nav><ErrorBox message={detailError}/>{!detail&&!detailError&&<p role="status">正在读取该用例…</p>}{detail&&<><h3>实际执行任务</h3><p className="readable-output">{detail.actual_task.text}</p><p className="muted">{detail.actual_task.note}</p><section ref={checksRef} tabIndex={-1} className="case-detail-section"><h3>判断清单</h3>{detail.checks.map(c=><div className="score-evidence" key={c.instance_id}><strong>{ruleNames[c.instance_id]||'业务规则'} · {c.passed===true?'通过':c.passed===false?'未通过':'证据不足'}</strong><p>{checkSummary(c)}</p><details><summary>评分理由原文、判断方法与技术标识</summary><p className="original-reason">{c.explanation||'未提供文字理由'}</p><Code value={c}/></details></div>)}</section><section ref={answerRef} tabIndex={-1} className="case-detail-section"><h3>实际结果</h3><BusinessOutput value={detail.actual}/></section><h3>独立终态：{evidenceNames[detail.state_evidence.status]}</h3><p>{detail.state_evidence.reason}</p><button className="button secondary" onClick={()=>setShowTrace(v=>!v)}>查看实际执行证据</button>{showTrace&&<TraceView api={api} executionId={detail.execution_id!}/>}<details><summary>原始模板、技术参数与异常记录</summary><Code value={{case_key:detail.case_key,input:detail.task,error:detail.error,execution_id:detail.execution_id}}/></details>{workflow&&<div ref={repairRef} tabIndex={-1} className="case-detail-section">{workflow(detail)}</div>}</>}</div></Modal>}
  </section>;
}
function BusinessOutput({value}:{value:unknown}){
  const result=value&&typeof value==='object'&&!Array.isArray(value)&&'answer' in value?(value as {answer:unknown}).answer:value;
  return typeof result==='string'?<><Suspense fallback={<p role="status">正在排版回答…</p>}><SafeMarkdown text={result}/></Suspense><details className="answer-original"><summary>查看回答原文（Markdown）</summary><pre className="json-code">{result}</pre></details></>:<Code value={result}/>;
}

function Finding({row}:{row:ResultRow}){const item=finding(row.checks,row.actual_preview);return <div className="finding-summary"><strong>{item.label}</strong><p>{item.text}</p></div>;}
