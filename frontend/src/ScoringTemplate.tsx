import { useState } from 'react';
import type { API } from './api';
import { Code, ErrorBox } from './ui';
import { useAccess } from './Auth';

export interface AnswerScoring {
  method: 'exact' | 'schema' | 'rules' | 'semantic';
  actual_path: string;
  expected_path: string;
  output_schema: Record<string, unknown>;
  min_length: number;
  rubric: string;
}
export const defaultScoring: AnswerScoring = {
  method: 'exact', actual_path: '/output', expected_path: '/assertions/expected_output',
  output_schema: { type: 'object' }, min_length: 1,
  rubric: '核对回答是否满足问题和参考答案，允许同义表达。只根据给出的证据评分。',
};
export const methodNames = { exact: '精确匹配', schema: 'JSON 结构校验', rules: '文本长度规则', semantic: '语义 Judge' };
const templates = [
  { id: 'structured', name: '结构化输出', method: 'schema', goals: ['answer'], description: '校验 output 的 JSON 类型和字段结构。参考值比较可选择精确匹配。' },
  { id: 'qa', name: '自然语言问答', method: 'semantic', goals: ['answer'], description: '每条用例提供 input 和 expected_output 参考答案，配置模型裁判后按 rubric 语义评分。' },
  { id: 'tools', name: '工具任务', method: 'exact', goals: ['answer', 'tools'], description: '提供参考输出和 tool_calls 断言，Agent 需返回完整逐调用观测。' },
  { id: 'rag', name: 'RAG 检索', method: 'exact', goals: ['retrieval'], description: '提供 relevance 完整相关性标签和检索观测，计算 Recall、MRR 与 nDCG。' },
] as const;

export function ScoringTemplate({ value, changed, choose, judgeConfigured, document, documentChanged }: {
  value: AnswerScoring; changed: (value: AnswerScoring) => void;
  choose: (goals: string[], method: AnswerScoring['method']) => void; judgeConfigured: boolean;
  document: string | null; documentChanged: (text: string) => void;
}) {
  const [error, setError] = useState('');
  const { admin } = useAccess();
  return <section>
    <label className="field"><span>任务模板</span><select aria-label="任务模板" defaultValue="" onChange={e => {
      const template = templates.find(t => t.id === e.target.value);
      if (template) choose([...template.goals], template.method);
    }}><option value="">按目标手动配置</option>{templates.map(t => <option key={t.id} value={t.id}>{t.name}</option>)}</select></label>
    <details><summary>模板所需数据</summary>{templates.map(t => <p key={t.id}><strong>{t.name}</strong> · {t.description}</p>)}</details>
    <label className="field"><span>回答评分方式</span><select aria-label="回答评分方式" value={value.method} onChange={e => changed({ ...value, method: e.target.value as AnswerScoring['method'] })}>
      {Object.entries(methodNames).map(([id, name]) => <option key={id} value={id}>{name}</option>)}
    </select></label>
    {value.method === 'exact' && <p className="form-note">按 JSON 固定值精确比较，同义不同措辞也可能失败。每条用例需要 expected_output。</p>}
    {value.method === 'semantic' && <><p className="form-note">依据参考答案与评分标准调用已配置模型，评分可能波动，需要独立标签校准。</p>
      {!judgeConfigured && <div className="callout">Judge 尚未配置，请联系管理员查看系统设置与自检，或明确选择规则评分。{admin && <a href="#/settings">打开配置自检</a>}</div>}
      <label className="field"><span>语义评分标准</span><textarea maxLength={4000} value={value.rubric} onChange={e => changed({ ...value, rubric: e.target.value })}/></label></>}
    {value.method === 'rules' && <label className="field"><span>输出文本最少字符数</span><input type="number" min={0} max={100000} value={value.min_length} onChange={e => changed({ ...value, min_length: Number(e.target.value) })}/><small>检查字符串类型和长度，业务正确性由其他评分项判定。</small></label>}
    {value.method === 'schema' && <><label className="field"><span>输出 JSON 类型</span><select value={String(value.output_schema.type || 'object')} onChange={e => changed({ ...value, output_schema: { type: e.target.value } })}>
      {['object', 'array', 'string', 'number', 'boolean'].map(type => <option key={type}>{type}</option>)}
    </select></label><label className="field"><span>必需字段（逗号分隔，适用于对象）</span><input disabled={value.output_schema.type !== 'object'} value={Array.isArray(value.output_schema.required) ? value.output_schema.required.join(', ') : ''}
      onChange={e => changed({ ...value, output_schema: { ...value.output_schema, required: [...new Set(e.target.value.split(',').map(x => x.trim()).filter(Boolean))] } })}/></label>
      <details><summary>高级 JSON Schema</summary><label className="field"><span>结构校验 JSON</span><textarea aria-label="结构校验 JSON" rows={5} value={document ?? JSON.stringify(value.output_schema, null, 2)}
        onChange={e => { documentChanged(e.target.value); try { const schema = JSON.parse(e.target.value); if (!schema || typeof schema !== 'object' || Array.isArray(schema)) throw Error(); setError(''); } catch { setError('JSON Schema 必须是有效对象，修正后再预检。'); } }}/></label><ErrorBox message={error}/></details></>}
    <details><summary>高级输出和参考答案路径</summary>
      <label className="field"><span>实际值 JSON Pointer</span><input value={value.actual_path} onChange={e => changed({ ...value, actual_path: e.target.value })}/></label>
      <label className="field"><span>参考值 JSON Pointer</span><input value={value.expected_path} onChange={e => changed({ ...value, expected_path: e.target.value })}/></label>
    </details>
  </section>;
}

export function InlineProbe({ api, projectId, configuration, input, capabilities }: {
  api: API; projectId: string; configuration: Record<string, unknown>; input: unknown; capabilities: string[];
}) {
  const [confirmed, setConfirmed] = useState(false), [busy, setBusy] = useState(false);
  const [result, setResult] = useState<unknown>(), [error, setError] = useState('');
  return <details><summary>先用第一条用例试跑 HTTP 协议</summary><p>发送一次明确的业务调用，并报告输出与观测通道。超时后请核验远端结果。</p>
    <label className="test-confirmation"><input type="checkbox" checked={confirmed} onChange={e => setConfirmed(e.target.checked)}/>我确认当前接口和输入属于受控测试环境</label>
    <button className="button secondary" disabled={!projectId || !confirmed || busy} onClick={async () => {
      setBusy(true); setError(''); setResult(undefined);
      try { setResult(await api.post('onboarding/probe', { project_id: projectId, configuration, input, capabilities, confirm_test_environment: true })); }
      catch (e) { setError((e as Error).message); } finally { setBusy(false); }
    }}>{busy ? '正在试跑…' : '执行单条协议试跑'}</button>
    {!projectId && <p>请先让管理员建立项目并登记接口允许清单和所需凭据。</p>}
    <ErrorBox message={error}/>{result !== undefined && <Code value={result}/>}
  </details>;
}
