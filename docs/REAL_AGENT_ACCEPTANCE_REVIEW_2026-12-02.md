# 真实 Agent 验收：阶段 A 审查与 Career 小样本

日期：2026-12-02。依据：[任务要求](REAL_AGENT_ACCEPTANCE_SPEC_2026-12-02.md)。应用版本仍为 0.15.0；暂停无关 UI、评分器种类和 LLM 双空间扩展。顺序保持 Career → GPT Researcher → Browser Use，未完成前一个完整验收前不部署下一个。

## 1. 三项结论

| 结论 | 状态 | 证据及限制 |
|---|---|---|
| 接入是否成立 | 部分成立 | 独立 Career 源码/环境/HTTP 服务实际执行，真实模型自主调用工具及独立 BM25 组件已运行；完整 RAG 阻塞 |
| 评测是否有效 | 证据不足 | 成对组件实验定位大小写漏召回；未做多缺陷误报/漏报实验、两名盲评者一致性和冻结集验证 |
| Agent 是否达到业务门槛 | 证据不足 | 未建立经复核的业务集、预定业务门槛及重复实验；诊断门禁通过不代表可发布 |

聊天模型按用户指定改为 `deepseek-v4.1-flash`，通过 Career 原 DashScope 兼容服务实际成功。向量 `qwen3.7-text-embedding` 返回 HTTP 403 / `AllocationQuota.FreeTierOnly`；上游固定重排模型 `gte-rerank` 返回 HTTP 403 / `AccessDenied`。没有静默改用其他向量模型或固定检索结果。费用缺少核实价格/账单，记为未知，不写零费用。

用户确认目前没有两名独立标注者和复核标签。Career 100 条、研究 20 条、浏览器 20 条仍为建设目标，不能列为当前成果。

## 2. 版本、许可和部署

机器清单：[sources.lock.json](../integrations/career/sources.lock.json)。以下 SHA 是本轮固定选择，不代表未来仍为最新。

| 对象 | 固定提交 | 实际关系与许可 |
|---|---|---|
| AgentEval 起点 | `ea978a8b09357097b2021f505927886704bfa330` | 开始时本地与 origin HEAD 一致且干净；实际试跑提交、未提交状态和适配文件摘要另记 JSON |
| Career | `e91502199a4b37d369dcf7693b9b4cabe3c2901e` | 原本机目录与远端提交一致，但有个人未提交文件；新建干净检出，原目录不修改。该提交无 LICENSE，本轮由所有者授权接入，不推定一般再分发授权、不复制业务实现 |
| GPT Researcher 0.17.0 | `38bfe6814ef48dd9b8787b5f851a3c18236848ef` | 只审查源码，未部署。LICENSE 是 Apache-2.0，pyproject 元数据是 MIT，记录冲突，分发前需澄清 |
| Browser Use 1.0.11 | `f109c3840bbbc707277928d5ffc0b3d3626f261b` | 只审查源码，未部署；LICENSE / 元数据均为 MIT |
| FastAPI 官方文档 0.115.0 | `40e33e492dbf4af6172997f4e3238a32e56cbe26` | 三份公开原文快照，逐项记录 URL、采集时间、SHA-256、MIT 许可链接 |

Career 源码独立位于 `E:/AgentEval-acceptance-workspaces/career-rag-agent`，使用自己的 Python 3.10.20；平台使用 Python 3.12.13。核心依赖实际版本见预检 JSON。没有把第三方依赖装入平台环境，没有复制原项目数据库、个人履历或 Chroma。

快照、新状态库、原始报告位于被忽略的 `.build/real-agents-20261202/`。每个请求创建新 SQLite；调用者 ID 不用于文件路径。服务固定绑定本机，不提供生产授权能力。

## 3. 能力差距矩阵

| 粒度/能力 | Career 实际验证 | 尚缺什么 | GPT Researcher / Browser Use |
|---|---|---|---|
| 端到端 | 空岗位回答、公开资料问答引用出现约束有限验证 | 事实、引用支持关系、履历逐项核验、真实岗位任务；正则不证明完整业务正确性 | 均待运行；研究需来源支持，浏览器需独立状态，不能只用自述 success |
| 执行轨迹 | 实际工具入口、步骤/重复约束评分、OTel 父子关联 | 多步等价路径/异常恢复未验；HTTP 超时未返回的内部证据仍可能缺失 | 研究已有 observer 但吞回调异常；浏览器 1.0 移除了旧 step callbacks / history API |
| 单步工具 | 实际 list_jobs 参数/完整返回/耗时和逐调用评分；区分程序与模型选择，关联请求 Span | 错工具/参数、遗漏、超时/重复的成组验证 | 均待运行；REPL 模型请求与 CDP 浏览器动作需分别采集，不能把点击伪装为原生 Tool Calling |
| 独立组件 | 真正独立执行上游 BM25Index，公开资料对照 | 向量/BM25 融合及真实重排未通过，BM25 不能替代完整检索 | 独立组件适用性待确认，不从整段 Trace 截取冒充 |
| 独立状态 | 仅使用新隔离库，不依据业务上报生成独立状态分数 | 写入/重置、幂等、超时后状态查询、独立环境适配待验 | 浏览器真实前后端/持久化测试站点、账户及独立读取核验尚未开发 |

`RagAssistant._rerank` 吞掉 API 异常并返回原顺序。适配层包围实际方法，把降级记录进 runtime；配置开启与实际向量/BM25/重排调用分开。未验证完整采集的检索通道不声明完整。内部证据来源为 `business_instrumentation`，HTTP 平台封装不使其成为独立观测。

固定源码依据：[Career Agent](https://github.com/mml665/career-rag-agent/blob/e91502199a4b37d369dcf7693b9b4cabe3c2901e/agent.py)、[Career RAG](https://github.com/mml665/career-rag-agent/blob/e91502199a4b37d369dcf7693b9b4cabe3c2901e/rag_agent.py)、[Career 默认评测模式](https://github.com/mml665/career-rag-agent/blob/e91502199a4b37d369dcf7693b9b4cabe3c2901e/evals/README.md)、[研究观测测试](https://github.com/assafelovic/gpt-researcher/blob/38bfe6814ef48dd9b8787b5f851a3c18236848ef/tests/test_research_observability.py)、[Browser Use 迁移说明](https://github.com/browser-use/browser-use/blob/f109c3840bbbc707277928d5ffc0b3d3626f261b/MIGRATING.md)。这些是源码审查依据，不是外部项目运行通过记录。

## 4. 数据与真实试跑

既有 Career Agent / 检索种子集各 5 条；对应 suites 各含 5/8/5 条，共 18 个条目。种子与 suite 可能重叠，不能相加冒充独立人工样本；既有关键词规则和默认 fixture_tools 不满足正式验收。本轮只审查，不导入私人数据或编造 100 条标签。

| 任务 | 类型/模式 | 样本与运行 | 实际结果 |
|---|---|---|---|
| 空岗位查询 | 构造空状态、真实工具；规则/自主两路由 | 同一逻辑任务，两种模式，各 1 Trial | 两者通过诊断约束。规则无 Chat；模型模式两次 Chat、一次 list_jobs。不能记为两个真实业务样本 |
| 官方文档问答 | 真实公开文档、真实模型和 ask_knowledge、BM25 对照 | 1 个开发任务、1 Trial | 实际检索固定文档并回答，引用文件名约束通过；没有调用向量或重排，引用是否逐条支撑结论尚未独立复核 |
| 英文大小写检索 | 真实公开文档、独立 BM25、开发标签 | 同一用例，基线/候选各 1 Trial | 基线未命中；casefold 候选命中 features；同数据/查询/评分，只改分词大小写规范化 |

BM25 问题来自实际返回空和源码定位，不是受控注入。开发预期先写入用例，基线/候选复用同一固定用例和评分配置；回归引擎识别 `fixed_cases=[case-insensitive-dependency]`。Recall@1 阈值 1 仅用于这条诊断，不是业务门槛。尚未完成 Issue 修复、经复核冻结集复测和 CI 发布门禁的完整业务过程。

全部用例属于开发诊断，人工复核 pending，没有 70/30 冻结验收划分，没有真实生产任务样本。公开资料组件与构造工作流分开 Benchmark；重复/候选运行不增加独立样本数。正式数据仍需逐条补齐来源组、初始化/清理、事实/允许/禁止行为、证据要求及两人复核记录。

## 5. 证据与可靠性边界

- 导出原始 JSON、逐 Trial CSV、隔离平台库，关联 case / Trial / Execution / 模型请求 / Tool / Span。完整原文留本机，提交的摘要只用于索引，不替代原始证据。
- 服务启动冻结适配文件哈希；调用前拒绝代码与运行服务不一致的实验。记录真实运行提交和 dirty 状态，不把最终文档提交冒充运行提交。
- 密钥只从指定本机文件的允许字段进入业务进程；不写入参数和报告。provider 错误只导出类型/状态/机器码，返回与落盘前移除已知凭据回显。
- 最多 4 个外层回合，单次 Chat 30 秒/1,500 输出 Token/无自动重试，每尝试最多 8 次 Chat；不把这些限制当作完整索引的金额预算。
- 串行、禁用自动重试；远端 tool_faults 明确返回 422。没有跨服务取消/幂等协议，HTTP 超时可能继续执行，不以一条平台记录证明远端只运行一次。
- 当前 SQLite LocalRunner + 独立 HTTP 服务；既往 Compose 报告不能替代本轮 PostgreSQL/Redis/Celery 验收，未做容量/RTO/RPO 结论。
- 首次协议试跑因 Trace flags 03 被过严校验拒绝，失败记录保留 `pilot-01`，未发生模型请求；已修复并加入真实平台 Trace 回归。后续实验另存，不删除失败美化结果。

操作见 [复现入口](../integrations/career/README.md)。完整报告在本机 `.build/real-agents-20261202/`，包括初始服务预检、失败试跑及后续成功诊断；未删除旧实验。

### 固定代码试跑记录

`pilot-03` 实际运行提交为 `17578a5bf8624fad4e45737c80eb99492aa4e2c0`，运行时平台工作区干净，服务启动代码摘要与调用端一致。提交可审查的 [JSON 索引](acceptance/2026-12-02/summary.json) 和 [逐 Trial CSV](acceptance/2026-12-02/trials.csv)，原始完整 JSON/CSV 的 SHA-256 记录在索引中。

本次共 5 个 Trial：空岗位任务两种模式、公开问答一次、同一组件用例基线和候选各一次。是 3 个不同逻辑任务，不能说有 5 个独立样本。组件基线失败保留在报告，不能把它从统计中删去后宣称全部通过。

本次 5 次实际聊天请求，输入 6,609 Token、输出 1,011 Token；提供商同时报告缓存读取 3,584 Token（是输入明细，不应再次相加）。金额未知。预检和早期 pilot-02 是另外的实验，不包含在这组用量中。

本地全量回归当次收集 225 项通过；随后新增的请求预算拦截用例随最终 11 项适配专项测试通过。远端最终测试数量与状态以对应提交 CI 为准，没有把纯单元测试计为真实业务样本。

固定 `17578a5` 的 [远端 CI](https://github.com/mml665/AgentEval/actions/runs/46877538454) 已全部成功：226 项 Python、23 项浏览器测试及 PostgreSQL 集成检查通过。该 CI 验证平台代码和协议回归，未执行本轮完整三项目业务验收。

## 6. 顺序与剩余条件

| 阶段 | 剩余交付 | 条件 |
|---|---|---|
| A/B Career | 索引、融合/重排、多步业务、事实核验、受控缺陷、修复回归 | 可用向量/重排服务，公开或授权任务，人工独立复核；当前仅 Chat 可用 |
| C 研究型 | 固定资料/联网两组、来源支撑、冲突处理、长任务证据 | Career 完整验收后独立部署/配置，不用固定输出替换 |
| C 浏览器型 | 实际浏览器、持久化测试站点、真实动作及独立状态 | Career 完整验收后推进，不采用旧回调或预设成功页面 |
| D 可信度 | 两人独立盲评/仲裁、Judge 校准冻结、误报漏报和重复实验 | 用户确认人工资源暂缺；不制造标签或稳定性成果 |
| E 工程 | 新集成全栈故障/重领/重置/幂等、性能、CI 三态门禁 | 尚未运行，历史平台验收不替代本轮 |

τ-bench 未引入，未来仅单列仿真补充；Open Deep Research 未选用。整轮验收未完成。
