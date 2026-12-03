import { useEffect, useState } from 'react';
import type { API } from './api';
import { Badge, Code, Empty, ErrorBox } from './ui';

interface Span { span_id: string; parent_span_id: string | null; name: string; kind: string; start_ns: number; end_ns: number; duration_ms: number; status: string; attributes: Record<string, unknown>; events: { name: string; time_ns: number; attributes: Record<string, unknown> }[] }
interface Trace { completeness: string; spans: Span[]; trace_id: string; model_usage?: Record<string,{calls:number;input_tokens:number|null;output_tokens:number|null;usage_samples:number;closed_duration_ms:number;duration_samples:number;scope:string}>; channels?: Record<string, { status: string; observed_count: number }> }

function Coverage({ channels }: { channels: Trace['channels'] }) {
  const names: Record<string,string> = { model: '模型请求', tool: '工具调用', retrieval: '检索', browser: '浏览器动作' };
  return <section aria-label="观测通道覆盖"><h3>观测证据范围</h3><dl className="protocol-list">{Object.entries(names).map(([key,label]) => {
    const value = channels?.[key];
    return <div key={key}><dt>{label}</dt><dd>{value?.status === 'complete' ? '已采集声明范围' : value?.status === 'partial' ? '部分采集' : '未采集'} · {value?.observed_count ?? 0} 条</dd></div>;
  })}</dl><p className="muted">未采集表示缺少证据，不能推断 Agent 没有调用。完整仅指声明的埋点范围。</p></section>;
}

function callToken(s: Span, input: boolean) {
  const direct=s.attributes[input?'gen_ai.usage.input_tokens':'gen_ai.usage.output_tokens'];
  if(typeof direct==='number')return String(direct);
  for(const e of s.events||[])if(e.name==='judge.result')try{const raw=e.attributes.value;const v=typeof raw==='string'?JSON.parse(raw):e.attributes;const n=v.usage?.[input?'prompt_tokens':'completion_tokens'];if(typeof n==='number')return String(n);}catch{ /* Missing or truncated usage stays unknown. */ }
  return '未知';
}
function isJudge(s: Span) { return s.name === 'llm.judge' || s.name.startsWith('judge') || s.attributes['evidence.source'] === 'platform_judge'; }
function ModelCalls({ spans, select, usage }: { spans: Span[]; select: (id: string) => void; usage: Trace['model_usage'] }) {
  return <>{(['agent','judge'] as const).map(group=>{
    const calls=spans.filter(s=>s.kind==='llm'&&isJudge(s)===(group==='judge'));
    const stats=usage?.[group];
    return <section key={group} aria-label={group==='agent'?'被测 Agent 模型调用':'裁判模型调用'}><h3>{group==='agent'?'被测 Agent 模型调用':'裁判模型调用'}</h3>
      <p>{calls.length} 次已观测请求 · 输入 Token {stats?.input_tokens??'未知'} · 输出 Token {stats?.output_tokens??'未知'} · 已结束请求耗时 {stats?stats.closed_duration_ms.toFixed(2)+' ms':'未知'}</p>
      <p className="muted">{stats?.usage_samples??0}/{calls.length} 次有完整用量；Judge 包含该执行各评分批次。缺失不计零，耗时为已采集请求之和，不是完整账单。</p>
      {calls.length?<div className="table-scroll"><table><caption>{group==='agent'?'已观测模型调用':'已观测裁判调用'}</caption><thead><tr><th>模型</th><th>Prompt 版本</th><th>输入 Token</th><th>输出 Token</th><th>耗时</th></tr></thead><tbody>{calls.map(s=><tr key={s.span_id}><td><button className="button ghost" onClick={()=>select(s.span_id)}>{String(s.attributes['gen_ai.request.model']??s.attributes.model??s.name)}</button></td><td>{String(s.attributes['prompt.version']??'—')}</td><td>{callToken(s,true)}</td><td>{callToken(s,false)}</td><td>{s.attributes['span.open']?'未结束':s.duration_ms.toFixed(2)+' ms'}</td></tr>)}</tbody></table></div>:<p>{group==='agent'?'未采集被测 Agent 模型请求，不能推断其未调用模型。':'该执行尚无裁判请求记录。'}</p>}
    </section>;
  })}</>;
}
export function TraceView({ api, executionId }: { api: API; executionId: string }) {
  const [trace, setTrace] = useState<Trace | null>(null), [selected, setSelected] = useState(''), [error, setError] = useState('');
  useEffect(() => { let alive = true; void api.get<Trace>(`executions/${executionId}/trace`).then(t => { if (alive) { setTrace(t); setSelected(t.spans[0]?.span_id || ''); } }).catch(e => { if (alive) setError((e as Error).message); }); return () => { alive = false; }; }, [api, executionId]);
  if (error) return <ErrorBox message={error}/>;
  if (!trace) return <p role="status">正在读取执行链路…</p>;
  if (!trace.spans.length) return <><Coverage channels={trace.channels}/><Empty title="尚无结构化 Trace" description="旧版本执行或缺少观测的 Agent 可能仅有输出。"/></>;
  const map = new Map(trace.spans.map(s => [s.span_id, s]));
  function depth(span: Span) { let result = 0, parent = span.parent_span_id; const seen = new Set<string>(); while (parent && map.has(parent) && !seen.has(parent)) { seen.add(parent); result++; parent = map.get(parent)!.parent_span_id; } return result; }
  const rows: Span[] = [];
  function children(parent: string | null) { for (const s of trace!.spans.filter(x => x.parent_span_id === parent)) { rows.push(s); children(s.span_id); } }
  children(null);
  const start = Math.min(...trace.spans.map(s => s.start_ns)), end = Math.max(...trace.spans.map(s => s.end_ns)), duration = Math.max(1, end - start);
  const detail = map.get(selected);
  const complete = trace.completeness === 'instrumented';
  return <section className="trace-view"><div className="trace-title"><h3>执行链路与时间线</h3><span className="tag">{complete ? '已采集埋点范围' : '内部轨迹不完整'} · {trace.spans.length} spans</span></div>{!complete && <p className="muted">当前只包含可观测范围，不能据此推断缺失的内部步骤。</p>}<Coverage channels={trace.channels}/><ModelCalls spans={trace.spans} select={setSelected} usage={trace.model_usage}/><div className="trace-tree" role="group" aria-label="执行链路">{rows.map(s => <button key={s.span_id} className={`span-row ${selected === s.span_id ? 'selected' : ''}`} aria-pressed={selected === s.span_id} onClick={() => setSelected(s.span_id)}><span className="span-name" style={{ paddingLeft: `${depth(s) * 14}px` }}><span className={`span-dot kind-${s.kind}`}/>{s.name}<small>{s.kind}</small></span><span className="span-track" aria-hidden="true"><i className={`kind-${s.kind}`} style={{ left: `${(s.start_ns - start) / duration * 100}%`, width: `${Math.max(.5, (s.end_ns - s.start_ns) / duration * 100)}%` }}/></span><span className="mono">{s.attributes['span.open'] ? '未结束' : `${s.duration_ms.toFixed(2)} ms`}</span></button>)}</div>{detail && <div className="span-detail"><div className="trace-title"><strong>{detail.name}</strong><Badge status={detail.status === 'error' ? 'failed' : detail.status === 'ok' ? 'completed' : 'unknown'}/></div><small className="muted mono">SPAN {detail.span_id} · PARENT {detail.parent_span_id || 'root'}</small><Code value={detail.attributes}/>{detail.events.map((event, index) => <div className="span-event" key={index}><strong>{event.name}</strong><small className="muted mono"> +{((event.time_ns - start) / 1e6).toFixed(2)} ms</small><Code value={event.attributes}/></div>)}</div>}</section>;
}
