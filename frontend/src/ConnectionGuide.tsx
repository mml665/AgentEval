import { useState } from 'react';
import { Code, ErrorBox } from './ui';

const examples = {
  request: JSON.stringify({ run_id: "platform-run-id", trial_id: "platform-trial-id", execution_id: "platform-execution-id",
    session_id: "isolated-session-id", case_key: "order-1", input: { order_id: "1001" }, trace_enabled: true }, null, 2),
  response: JSON.stringify({ status: "completed", output: { order_id: "1001", status: "shipped" },
    observations: { tool_calls: [], workflow_steps: ["lookup", "respond"] },
    observations_complete: ["tool_calls", "workflow_steps"] }, null, 2),
  python: `from agenteval.tracing import active_recorder, record_tool

def get_order(order_id):
    return {"order_id": order_id, "status": "shipped"}

def agent(request):
    recorder = active_recorder.get()
    with recorder.span("lookup", "workflow", request["input"]):
        order, _ = record_tool("get_order", request["input"], get_order, "order.lookup")
    with recorder.span("respond", "workflow", order):
        return {"output": order, "observations": {"workflow_steps": ["lookup", "respond"]},
                "observations_complete": ["workflow_steps"]}

# Deployment administrator registers this callable in agenteval.plugins.PLUGINS.
# Plugin runs in a child process. Only explicitly allowed environment variables propagate.`,
  http: `from fastapi import FastAPI
from pydantic import BaseModel

app = FastAPI()

@app.post("/invoke")
def invoke(request: dict):
    order_id = request["input"]["order_id"]
    return {
        "status": "completed",
        "output": {"order_id": order_id, "status": "shipped"},
        "observations": {"workflow_steps": ["lookup", "respond"]},
        "observations_complete": ["workflow_steps"],
    }

# Add your service authentication at this boundary.
# Platform configuration stores a server-side credential reference.`,
};
export function ConnectionGuide() {
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  return <details className="panel scope-panel"><summary>标准接入协议与适配示例</summary>
    <p>管理员配置精确的主机和端口允许清单，以及服务端凭据引用。开发者实现标准协议，评测成员可复用已发布版本。</p>
    {Object.entries(examples).map(([name, value]) => <details key={name}><summary>{({ request: 'HTTP 请求', response: 'HTTP 响应', python: 'Python 插件最小示例', http: 'HTTP 服务最小示例' } as Record<string, string>)[name]}</summary>
      <Code value={value}/><button type="button" className="button secondary" onClick={async () => {
        try { await navigator.clipboard.writeText(value); setMessage('示例已复制'); setError(''); }
        catch { setError('浏览器未授权复制，请从示例文本中选择并复制。'); }
      }}>复制示例</button></details>)}
    <p>仅声明实际返回的观测。空列表表示本次未调用工具，缺少通道表示观测不足。逐工具评分需要工具名称、调用 ID、参数、结果和状态。HTTP 远端结果超时后先核验状态。</p>
    <p>401/403 请检查鉴权或权限，缺少 output 请修正协议，缺少 observations_complete 请补充声明通道。凭据轮换后由管理员登记新凭据版本，再发布引用新版本的 Agent。</p>
    <a href="#/connection-tests">已发布 HTTP 版本的单条接入验证</a><ErrorBox message={error}/>{message && <p role="status">{message}</p>}
  </details>;
}
