# Career 独立验收适配服务

这是部署侧适配代码；业务实现仍位于独立的 Career Git 检出，不复制进入 AgentEval，也不读取其生产数据库或个人履历。

本轮按 [验收任务](../../docs/REAL_AGENT_ACCEPTANCE_SPEC_2026-12-02.md) 顺序推进。当前只有 Career 小样本诊断；GPT Researcher / Browser Use 只做固定源码审查，未部署、未验收。完整进展见 [阶段报告](../../docs/REAL_AGENT_ACCEPTANCE_REVIEW_2026-12-02.md)。

## 准备与运行

在 AgentEval 根目录运行。Career 使用自己的 Python 环境及 requirements.txt，AgentEval 使用自己的 .venv，两者不混装依赖。本机已验证的 Career Python 为 3.10.20；平台为 3.12.13。

```powershell
git clone https://github.com/mml665/career-rag-agent.git E:/AgentEval-acceptance-workspaces/career-rag-agent
git -C E:/AgentEval-acceptance-workspaces/career-rag-agent checkout --detach e91502199a4b37d369dcf7693b9b4cabe3c2901e

$careerPythonExe = 'D:/Anaconda/envs/Agent/python.exe'
$careerCheckoutPath = 'E:/AgentEval-acceptance-workspaces/career-rag-agent'
$careerEnvFilePath = '.build/career-provider.env'
$careerStatePath = '.build/career-new-trial'

# 第一次使用：复制模板，在本机填入密钥。已有文件不要覆盖。
New-Item -ItemType Directory -Path .build -Force | Out-Null
if (Test-Path -LiteralPath $careerEnvFilePath) { throw '配置已存在，请直接使用已有文件。' }
Copy-Item integrations/career/provider.env.example $careerEnvFilePath

# 仅采集固定版本的真实公开文档，不调用模型。目录需为空。
.venv/Scripts/python.exe -m integrations.career.snapshot --state $careerStatePath

# 三次真实服务预检：Chat、Embedding、Rerank 各一次，关闭 Chat 自动重试。
& $careerPythonExe -m integrations.career.preflight --source $careerCheckoutPath `
  --env-file $careerEnvFilePath --model deepseek-v4.1-flash --output .build/preflight-new.json

# 完整检索：先查看实际切分计划，再显式构建。最多 128 个片段，不覆盖已有索引。
& $careerPythonExe -m integrations.career.index --source $careerCheckoutPath `
  --env-file $careerEnvFilePath --state $careerStatePath --plan-only
& $careerPythonExe -m integrations.career.index --source $careerCheckoutPath `
  --env-file $careerEnvFilePath --state $careerStatePath

# 独立终端启动，密钥只通过配置文件读入进程。固定绑定本机，不对外部署。
& $careerPythonExe -m integrations.career.service --source $careerCheckoutPath `
  --env-file $careerEnvFilePath --model deepseek-v4.1-flash --state $careerStatePath --port 9011

# 另一终端：隔离平台 SQLite 库，通过真实 HTTP 调用外部 Career 服务。
# include-model 明确启用模型自主路由，另有规则路由对照。
.venv/Scripts/python.exe -m integrations.career.pilot --include-model --hybrid --output .build/career-pilot-new
```

预检失败退出码为 2，完整混合检索验收不能继续记为通过。额度或权限未解决时仍可运行最后的**诊断**：Agent 查询空岗位库，启用 include-model 还会实际检索公开文档并调用模型问答；公开问答和独立组件均明确使用 BM25 对照，不调用向量或重排，不回放工具输出。脚本写入 `report.json`、`trials.csv` 及隔离 `platform.db`；目录不得复用，旧实验和失败记录不会被覆盖。

上段 BM25 诊断需去掉 `--hybrid`。指定 `--hybrid` 时，公开问答使用真实索引，并增加独立混合检索组件。最新本机实际组合为 deepseek-v4.1-flash / qwen3.7-text-embedding / qwen3-vl-rerank，三项均已成功，76 片段索引用了 10 次向量请求。显式 `--env-file` 优先于继承环境；提供一种凭据时清除另一种继承凭据，避免旧系统密钥覆盖新文件。模板中没有真实密钥。

## 实际执行与证据边界

- `/execute` 调用实际 CareerAgent / CareerStore / 工具。每个请求新建 SQLite 隔离库，不载入生产岗位、履历和历史记忆。不支持向真实招聘系统投递。
- input.retrieval_mode 默认 hybrid_live；bm25_only_control 必须显式选择。后者真正执行上游 BM25Index，之后仍使用上游问答提示和真实模型；仅作控制实验，不能归入正式完整检索通过数。
- `llm_autonomy` 显式关闭确定性策略；记录模型请求 ID、Token、工具原始 ID 与选择来源。`deterministic_first` 可能进入模型兜底，实际模型请求单独记录，不能认为该模式完全不花费 Token。
- 最多 4 个外层 Agent 回合、每次模型输出最多 1,500 Token、单次模型请求 30 秒且无自动重试、每次尝试最多 8 次聊天请求。只限制聊天；完整索引成本及提供商价格需要另行预算，当前无已核实金额，不将未知费用写为零。
- 实际工具入口记录参数、完整返回、时间、异常；内部 Trace 来源为 `business_instrumentation`，HTTP 平台封装不构成对内部过程的独立观察。工具执行只挂接实际采集事件，不从最终回答反推。
- 向量、BM25、重排分别包围实际方法调用，声明配置与实际调用分开；重排异常被上游吞掉时仍保留降级记录。尚未完成完整检索时不声明 retrieval_results 完整。
- qwen3-vl-rerank 使用原生 rerank 接口，模型、端点、请求 ID 和可获取用量单独记录；它不是向量生成模型。旧上游硬编码 gte-rerank 不作为本轮默认。独立混合组件按来源文档 ID 去重评分，source_document 粒度与上游 chunk 数量分别记录。
- `/component/baseline` 独立执行上游 BM25；`/component/casefold` 只改变分词前大小写规范化。直接构建并执行组件，不截取 Agent Trace。其检索通道可标完整，但不等于完整 RAG 或重排验收。
- 来源快照验证 SHA-256；服务启动记录适配文件哈希。运行中的文件不一致时诊断拒绝发起请求，需重启服务。
- 不接受远端工具故障注入；收到 tool_faults 返回 422。当前没有远端取消、幂等或执行状态查询协议。HTTP 超时后可能继续执行，因此写操作采用新隔离库，主 Agent 标记 effects=unknown、禁用自动重试。
- 当前 E2E 只验证空岗位回答这一条约束；JSON Schema / 正则不能证明事实、引用或履历逐项正确。正式业务验收、人工一致性与质量门槛均未通过。

配置与运行结果保存在本机 `.build`，不提交 .env、密钥和原始私人数据。服务结束可在其终端 Ctrl+C；不自动删除数据和失败证据。

## 实际问题闭环诊断

服务运行时，在平台环境执行以下命令。它复制 pilot 数据库，保留原库和历史报告，实际通过 HTTP 重跑独立 BM25，无模型调用。

```powershell
.venv/Scripts/python.exe -m integrations.career.close_loop `
  --pilot .build/real-agents-20261202/pilot-hybrid-01 `
  --output .build/career-close-loop-new
```

脚本验证异常导入、开发者诊断确认、兼容复测关闭、加入回归集，以及 blocked / ready / insufficient 三态。固定通过运行作门禁参考，依次以原始失败运行及新复测运行作候选；新评分使复测旧批次失效。普通 warning 本身不阻断。标签仍为开发标签，不能称为独立人工验收或真实业务发布批准。
