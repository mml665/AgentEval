# PM 剩余项开发与验收台账

最终代码 `2d74c27` 的 [远端 CI](https://github.com/mml665/AgentEval/actions/runs/47056822327) 全部通过：271 项 Python、23 项浏览器及 PostgreSQL/Redis 检查。同一固定源码的 [独立 Docker 全链路复测](acceptance/2026-12-03/pm-final-verification/stack-2d74c27.json) 通过，两个真实桥接均使用 qwen3.8-max；重复投递、Worker 中断、依赖恢复、状态重置及取消确认按报告范围验证。验收容器已移除，证据卷保留；这些结果不替代人工业务验收。

依据 2026-12-03 PM 评审继续开发；本表分别记录代码、自动实验与人工业务验收，不能将它们合并成一个“完成率”。

| ID | 开发及已取得证据 | 尚需验收 |
|---|---|---|
| REVIEW-01 | 浏览器保存/写入审计必需评分；研究事实/引用必需 Judge；可选将平台持久化独立状态传给 Judge，缺失或哈希无效保持未知 | 独立人工校准；真实业务标签 |
| REVIEW-02 | 18 个开发任务：Career 匹配/履历/简历/缺岗位/缺履历，研究正常/虚假收费/错误主张/业务资料缺失/来源不足/来源冲突/联网，浏览器保存/筛选详情/只读/无结果/重复/失败页 | 人工复核及冻结正式集；任务存在不表示业务全部通过 |
| REVIEW-03 | 七类缺陷各有正常对照；独立检查实际输出/调用确认触发，另设未触发和缺证据控制。开发实验 0 项误报、0 项漏报、1 项未知、1 项触发失败，不外推准确率 | Judge 与独立人工盲评对照 |
| REVIEW-04 | 实际 HTTPX/HTTPX2 模型请求输入/响应/错误；关键词选择与上下文结果；原生浏览器 REPL 单元输入/结果/错误；有界记录和失败进度文件 | 真实 SDK 增量验证持续核对；逐 DOM 动作、同步预检等未覆盖范围保持未知 |
| REVIEW-05 | Trace 始终显示模型、工具、检索、浏览器四通道；区分未采集/部分/声明范围，Judge 不冒充 Agent 模型；23 项页面测试通过 | 最新提交 CI 持续记录于 BUILD_STATUS |
| REVIEW-06 | 持久化去重、清理确认、跨重启隔离及可选同源取消协议。固定 Browser Use 源码真实长任务取消后，Chromium、REPL、守护进程均退出，延迟写入不存在；研究抓取线程池在 finally 中关闭 | 结论限于受控故障范围；清理确认不代表副作用回滚，不授权自动重试 |
| REVIEW-07 | 独立数据库工作台及三项目注册/运行/导出工具；真实页面访问、运行详情及通道范围已核对；模型升级新增项目/版本，旧运行保留 | 正式团队业务试用需真实用户 |
| REVIEW-08 | 独立 PG/Redis/API/Worker/Dispatcher/远端栈实际通过重复投递、Worker SIGKILL、依赖重启、重置及取消；两个真实 SDK 接入通过，真实研究 Worker 中断后远端完成、平台未知、无自动重跑 | 不外推所有故障或生产容量；可靠性探测中的协议评分不当作业务评分 |
| REVIEW-09 | researcher-only 不依赖浏览器站点，历史真实运行及回归已验证 | 无新增缺口 |
| REVIEW-10 | 当前状态表、README、构建记录与证据索引持续同步；保留历史失败及代码/运行来源差异 | 随最终实验更新 |

## 本轮开发实验

[第二轮工作台证据](acceptance/2026-12-03/pm-completion-v2/summary.json)：18 个任务，Career 5/5、Researcher 5/7、Browser Use 5/6 为 Judge/独立状态开发判定。它们全部使用公开文档或构造业务数据，没有人工冻结标签，不是正式业务成功率。

失败保留：浏览器实际保存但最终报告声称失败；研究补充事实超出早期短参考范围，引用评分未过；联网来源未取得，研究没有完成。不得调整分母或把失败结果删去。后续参考改为完整固定公开文档，超出核心 48 KB 请求限制时应保持缺证据，不静默截断。

同一任务的关键词基线与完整文档候选已真实运行，前者未过、后者通过，说明桥接上下文选择的修复可复测；仅是一个开发回归对照，尚未人工确认。

后续在原数据库的离线副本中，已用这两次兼容真实执行完成 Issue 开发确认、修复复测关闭、沉淀回归用例，以及 blocked / ready / insufficient 三态门禁。没有修改原始失败报告，未把开发者确认当作独立人工仲裁。

## qwen3.8-max 切换与收尾

按用户要求，后续三个 Agent、诊断 Judge 和本机默认 Judge 均切换为 qwen3.8-max，原 DeepSeek 运行保持原记录。Embedding 为 qwen3.7-text-embedding，Rerank 为 qwen3-vl-rerank。聊天、向量、重排与真实 Judge 结构化协议预检均通过。

Qwen 主批次实际 19 条（18 个核心场景及 1 条网络传输复测）：Career 5/5、Researcher 7/8、Browser Use 5/6。保留原始文档域名 DNS 失败和浏览器筛选保存失败，不视为正式业务达标。独立联网搜索另作能力探测：执行完成但搜索为空、没有人工冻结来源参考，结论为未知。新旧批次参考范围及任务配置不同，不能作为纯模型 A/B 实验。

新 HTTP Agent 版本可固定 expected_model；响应标识不匹配时结论未知。该校验针对协议模型身份，不保证供应商别名对应权重永远不变。配额/鉴权永久错误会跳出框架重试；未完成执行的错误载荷不再作为错误业务答案评分。实际 Token 仅记录已观测请求范围，不推算完整账单。

真实 Judge 对正常对照和两种错误输出各做 3 次重复，另保留缺参考与超出输入限制的未知对照；稳定性和模型实际评分数量单独记录，未知管线判定不算模型稳定性。没有独立人工标签，不能输出已经通过的人工一致性结论。

证据入口：[Qwen 主批次](acceptance/2026-12-03/qwen-completion/summary.json) · [取消/全栈/缺陷/闭环及复核包](acceptance/2026-12-03/pm-final-verification/summary.json)。运行目录和源码提交分别保留，Docker 的固定镜像源码与验收驱动摘要见报告；后续文档提交不冒充实际执行版本。

已执行的自动开发验收与正式业务验收分别结论：前者按报告范围通过；后者继续待独立标注、冻结集及真实用户验收，不以小样本通过数或单元测试数替代。

## 复现

```powershell
.venv/Scripts/python.exe -m integrations.external.workspace init --state .build/new-diagnostic --env-file .build/real-agents-20261202/provider-new.env --reference-root .build/real-agents-20261202/career-state
.venv/Scripts/python.exe -m integrations.external.workspace serve --state .build/new-diagnostic --env-file .build/real-agents-20261202/provider-new.env --port 8011
# 在另一个终端运行；需先启动三个独立桥接与控制站点，见 integrations/external/README.md
.venv/Scripts/python.exe -m integrations.external.workspace run --state .build/new-diagnostic --env-file .build/real-agents-20261202/provider-new.env --agent researcher
.venv/Scripts/python.exe -m integrations.external.fault_lab --output .build/new-fault-lab
.venv/Scripts/python.exe scripts/external_stack_acceptance.py --real-bridges
```

工作台地址为 http://127.0.0.1:8011/，沿用本机 `.env` 中的平台访问令牌；不会打印令牌。数据库与日常部署分离。不要同时对同一桥接跑两份真实任务。

## 人工资源边界

已准备版本盲化复核包和两份空白标签表，可验证两名不同标注者、独立复核声明、完整覆盖与争议仲裁。空白表不能生成一致性通过结论。尚无两名独立标注者、正式冻结业务集，人工一致性与生产发布依据继续未验收。
