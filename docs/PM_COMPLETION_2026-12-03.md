# PM 剩余项开发与验收台账

依据 2026-12-03 PM 评审继续开发；本表分别记录代码、自动实验与人工业务验收，不能将它们合并成一个“完成率”。

| ID | 开发及已取得证据 | 尚需验收 |
|---|---|---|
| REVIEW-01 | 浏览器保存/写入审计必需评分；研究事实/引用必需 Judge；可选将平台持久化独立状态传给 Judge，缺失或哈希无效保持未知 | 独立人工校准；真实业务标签 |
| REVIEW-02 | 18 个开发任务：Career 匹配/履历/简历/缺岗位/缺履历，研究正常/虚假收费/错误主张/业务资料缺失/来源不足/来源冲突/联网，浏览器保存/筛选详情/只读/无结果/重复/失败页 | 人工复核及冻结正式集；任务存在不表示业务全部通过 |
| REVIEW-03 | 七类缺陷各有正常对照；独立检查实际输出/调用确认触发，另设未触发和缺证据控制。开发实验 0 项误报、0 项漏报、1 项未知、1 项触发失败，不外推准确率 | Judge 与独立人工盲评对照 |
| REVIEW-04 | 实际 HTTPX/HTTPX2 模型请求输入/响应/错误；关键词选择与上下文结果；原生浏览器 REPL 单元输入/结果/错误；有界记录和失败进度文件 | 真实 SDK 增量验证持续核对；逐 DOM 动作、同步预检等未覆盖范围保持未知 |
| REVIEW-05 | Trace 始终显示模型、工具、检索、浏览器四通道；区分未采集/部分/声明范围，Judge 不冒充 Agent 模型；页面测试通过 | 当前版本完整 CI |
| REVIEW-06 | 远端持久化执行账本、同身份去重；取消等待 finally 返回；未确认清理会隔离并跨重启保持；可选同源取消协议，平台保存确认结果。确认清理不代表回滚，也不自动授权重试 | 实际浏览器资源清理及长任务实验 |
| REVIEW-07 | 独立数据库工作台及三项目注册/运行/导出工具；诊断结果可从标准 Web UI 访问，不写入业务库 | 当前工作台实际访问验证 |
| REVIEW-08 | 专用 Compose 验收工具已开发，真实 PostgreSQL/Redis/API/Worker/Dispatcher/远端执行侧；记录平台与远端不同结论 | 工具实际运行及两个真实桥接探测；脚本存在不等于验收通过 |
| REVIEW-09 | researcher-only 不依赖浏览器站点，历史真实运行及回归已验证 | 无新增缺口 |
| REVIEW-10 | 当前状态表、README、构建记录与证据索引持续同步；保留历史失败及代码/运行来源差异 | 随最终实验更新 |

## 本轮开发实验

[第二轮工作台证据](acceptance/2026-12-03/pm-completion-v2/summary.json)：18 个任务，Career 5/5、Researcher 5/7、Browser Use 5/6 为 Judge/独立状态开发判定。它们全部使用公开文档或构造业务数据，没有人工冻结标签，不是正式业务成功率。

失败保留：浏览器实际保存但最终报告声称失败；研究补充事实超出早期短参考范围，引用评分未过；联网来源未取得，研究没有完成。不得调整分母或把失败结果删去。后续参考改为完整固定公开文档，超出核心 48 KB 请求限制时应保持缺证据，不静默截断。

同一任务的关键词基线与完整文档候选已真实运行，前者未过、后者通过，说明桥接上下文选择的修复可复测；仅是一个开发回归对照，尚未人工确认。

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
