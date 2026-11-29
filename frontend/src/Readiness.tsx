import { useEffect, useState } from 'react';
import type { API } from './api';
import { Code, ErrorBox, Heading } from './ui';

interface Configuration {
  version: string;
  execution_mode: string;
  origins: string[];
  http_allowlist: string[];
  checks: { name: string; state: string; action: string; owner: string; restart_required: boolean }[];
}
export function SystemSettings({ api }: { api: API }) {
  const [result, setResult] = useState<Configuration>(), [error, setError] = useState('');
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    let active = true;
    void api.get<Configuration>('operations/configuration').then(value => {
      if (active) { setResult(value); setError(''); }
    }).catch(e => { if (active) setError(e.message); });
    return () => { active = false; };
  }, [api, revision]);
  return <>
    <Heading title="系统设置与自检" description="由部署管理员处理配置。检查结果可用于排查登录、凭据和执行服务的问题。"
      action={<button className="button secondary" onClick={() => setRevision(n => n + 1)}>重新检查</button>}/>
    <ErrorBox message={error}/>
    {result && <section className="panel"><div className="panel-heading"><h2>当前部署 · {result.version}</h2></div>
      <div className="table-scroll"><table><thead><tr><th>检查项</th><th>状态</th><th>处理步骤</th><th>生效方式</th></tr></thead><tbody>
        {result.checks.map(row => <tr key={row.name}><td>{row.name}</td>
          <td>{({ ready: '已就绪', disabled: '未启用', error: '配置错误' } as Record<string, string>)[row.state]}</td>
          <td>{row.action || '当前检查通过'}</td><td>{row.restart_required ? '修改后重启相关服务' : '立即生效或按说明操作'}</td></tr>)}
      </tbody></table></div><div className="form-body"><details><summary>允许的页面来源与 Agent 地址</summary>
        <Code value={{ origins: result.origins, http_allowlist: result.http_allowlist }}/></details>
        <a href="https://github.com/mml665/AgentEval/blob/main/docs/TEAM_DEPLOYMENT.md" target="_blank" rel="noreferrer">打开管理员部署与排错手册</a>
      </div></section>}
  </>;
}
