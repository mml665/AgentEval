# GPT Researcher / Browser Use 独立接入

当前验收结论以 [统一状态表](../../docs/CURRENT_ACCEPTANCE_STATUS.md) 为准。12 月 3 日起浏览器 profile 使用必需的 state_assertion：独立读取保存集合和写入审计，终态快照先入库再清理；非空输出仅为可选协议诊断。站点 schema 已增加 written_documents，旧站点响应不完整时判缺证据，需重启站点服务。researcher-only 不访问浏览器站点。

新增完整诊断工作台、18 个业务开发任务、调用观测与远端执行控制见 [PM 台账](../../docs/PM_COMPLETION_2026-12-03.md)。新服务使用 `/executions/{id}` 查询状态、`/executions/{id}/cancel` 确认清理；Agent 版本配置显式选择 `execution_control: agenteval.remote.v1` 才会在平台超时/取消时发出控制请求。未确认清理则隔离；确认清理也不会将副作用回滚或自动开启重试。历史“不支持远端终止确认”的条目为旧桥接范围。

依据用户本轮明确要求，提前推进两个外部项目，不将 Career 未完成的正式业务验收标为完成。源码不迁入平台，两个 Python 环境与三个本机服务互相分离。

固定源码与许可证见 `../career/sources.lock.json`。GPT Researcher 0.17.0 使用 `38bfe681...`；Browser Use 1.0.11 使用 `f109c384...`。浏览器使用本机独立 headless Chromium，不连接个人浏览器，不创建云浏览器。后续共享聊天模型及诊断 Judge 按用户要求切换为 qwen3.8-max；历史 DeepSeek 运行保留原模型记录，Embedding/Rerank 分别配置。

## 安装和运行

在平台根目录运行，已有检出/环境先核对版本，不覆盖。下列配置文件是本机忽略文件，密钥不提交。第三方依赖保持独立；实际安装版本清单随验收摘要提交。

```powershell
uv venv --python .venv/Scripts/python.exe E:/AgentEval-acceptance-workspaces/researcher-env
uv pip install --python E:/AgentEval-acceptance-workspaces/researcher-env/Scripts/python.exe E:/AgentEval-acceptance-workspaces/gpt-researcher ddgs==9.16.1
uv venv --python .venv/Scripts/python.exe E:/AgentEval-acceptance-workspaces/browser-use-env
uv pip install --python E:/AgentEval-acceptance-workspaces/browser-use-env/Scripts/python.exe E:/AgentEval-acceptance-workspaces/browser-use
```

分别在独立终端启动（需先按 Career 文档生成固定公开文档快照）：

```powershell
& E:/AgentEval-acceptance-workspaces/researcher-env/Scripts/python.exe -m integrations.external.service --agent researcher --source E:/AgentEval-acceptance-workspaces/gpt-researcher --env-file .build/real-agents-20261202/provider-new.env --state .build/external-agents/researcher --documents .build/real-agents-20261202/career-state --port 9012
& E:/AgentEval-acceptance-workspaces/browser-use-env/Scripts/python.exe -m integrations.external.service --agent browser --source E:/AgentEval-acceptance-workspaces/browser-use --env-file .build/real-agents-20261202/provider-new.env --state .build/external-agents/browser --documents .build/real-agents-20261202/career-state --port 9013
.venv/Scripts/python.exe -m integrations.external.test_site --database .build/external-agents/site.db --port 9014
```

运行隔离平台诊断，输出目录必须新建；每个 Agent 创建自己的项目、数据集和评分配置：

诊断使用独立 SQLite 库，不自动导入当前 Web 工作台。接入既有部署时，将两个服务地址加入该部署的 AGENTEVAL_HTTP_ALLOWLIST，注册 HTTP Agent，端点分别为 http://127.0.0.1:9012/execute 与 http://127.0.0.1:9013/execute；当前内部观察通道不应声明完整。服务需在执行期间保持运行。

```powershell
.venv/Scripts/python.exe -m integrations.external.pilot --output .build/external-agents/new-pilot
# 只重跑研究：加 --agents researcher；只跑浏览器：加 --agents browser
# 研究业务评分（使用已配置供应商，最多 4 次 Judge 调用；目录必须全新）
.venv/Scripts/python.exe -m integrations.external.pilot --agents researcher --output .build/external-agents/research-business --reference-root .build/real-agents-20261202/career-state --judge-env-file .build/real-agents-20261202/provider-new.env
```

## 执行和证据边界

- 研究直接执行 `GPTResearcher.conduct_research` 和 `write_report`，默认使用完整固定官方文档快照；`/execute/keyword` 保留关键词筛选基线。联网模式分别记录实际搜索、抓取与来源，不宣称使用向量检索；当前独立搜索返回空结果，业务仍未知。
- 选定版本的 LangChainDocumentLoader 读取 metadata.title 作为来源，桥接同时提供 title/source URL。上下文原文、摘要及 observer 事件留存。SDK 的 get_research_sources 对此输入模式仍为空，不能假装已有完整来源注册表。
- 显式配置非思考模式及每次输出上限 6000，研究/报告分别最长 180/90 秒。早期低 Token 上限发生空响应重试及超时，保留失败记录。上游仍有空响应重试行为，时间限制不是金额预算。实际 HTTPX/HTTPX2 请求及可取得的 Token 用量按观测范围记录，仍没有完整账单；鉴权/配额永久错误和请求上限会终止框架重试。
- 浏览器使用实际 SDK、真实 Chromium 和完整原生消息转录。最多 8 个模型步骤、120 秒 SDK 运行限制；浏览器启动/关闭不包括在该限制中，平台外层限时 300 秒。关闭 SDK 自评分，不把其 success 当独立事实。
- 测试站点是真实 HTML/JavaScript + HTTP + SQLite 保存流程，按随机会话隔离。点击实际触发保存，独立 GET 状态验证，并用唯一键防止重复保存。站点还包括构造岗位的筛选、详情、保存和无结果场景；并非完整 Career 生产网站。
- 原生 REPL 执行单元记录实际输入、结果及错误；框架转录和 REPL 单元不等于逐 DOM 点击事件，observer 也不覆盖全部模型/工具。两个桥接都不声明观察通道完整，未采集的工具/轨迹评分不能记为通过。内部来源是业务框架，不是平台独立观察。
- 失败保留已采集 Span 和原始错误类型；超时不证明远端停止。桥接串行、平台禁用自动重试，不支持远端 Tool Fault Injection。
- 服务启动即冻结适配文件摘要，SDK 在持久事件循环上运行，避免跨请求缓存客户端依赖的循环被关闭。
- 未配置 Judge 时研究仅检查协议，业务未知；显式配置后事实与引用支持均进入正式必需评分，参考从独立快照读取并校验哈希，不向 Agent 泄露。浏览器必需评分为独立保存状态/写入审计。全部仍为开发诊断，未进行独立人工盲评或生产发布验收。
- Judge 的可选供应商参数 `AGENTEVAL_JUDGE_ENABLE_THINKING=false` 会冻结到运行快照，Worker 配置变化不改写已创建任务；留空不发送该参数，只有供应商支持时才显式设置。本地研究诊断显式关闭思考模式。

真实结果与失败实验索引见 [外部接入报告](../../docs/EXTERNAL_AGENT_INTEGRATION_2026-12-02.md)。结束时 Ctrl+C 关闭各自服务，保留数据。
