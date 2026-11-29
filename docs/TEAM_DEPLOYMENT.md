# AgentEval 0.15 团队安装与操作手册

日期 2026-11-29。团队发布包包含固定镜像摘要、Compose、操作脚本、版本和提交记录。镜像已包含前端、后端、插件、示例数据和迁移。部署主机需要 Docker Engine 或 Docker Desktop、Compose V2 和 PowerShell。Windows 使用自带 Windows PowerShell，Linux 可使用 PowerShell 7。

## 获取固定包

下载 [0.15 已验收发布包](https://github.com/mml665/AgentEval/actions/runs/46275428585/artifacts/15315634409) 并解压。也可在仓库 Actions 中找到 **Publish fixed team package**，选择通过验收的 `agenteval-team-提交号` 工件。该工作流检查当前提交的核心 CI，或核对应用与部署源码和指定已通过 CI 的提交完全一致；验收脚本单独在包验收中执行。镜像摘要写入 `image.txt`，验证报告为 `team-package-acceptance`。首次访问受限 GHCR 包时，由部署管理员使用有 read:packages 权限的账户执行 `docker login ghcr.io`，完成后再安装。

在管理员可写且受访问控制的目录存放发布包、配置和备份。用同一个 `-Directory` 和 `-Instance` 管理同一安装。脚本对已有配置复用密钥和数据库密码。

## 本机体验与团队部署

本机回环 HTTP 体验在发布包目录执行以下命令。

```powershell
.\agenteval.ps1 -Action install
.\agenteval.ps1 -Action start
.\agenteval.ps1 -Action init-admin -Username admin
.\agenteval.ps1 -Action check
```

打开 `http://127.0.0.1:8000`，用刚初始化的个人管理员登录。在“开始评测”点击“体验离线订单样例”，自动执行一组通过和一组退化版本并保存固定比较。

团队页面由部署方反向代理提供 HTTPS。在安装时传入真实页面来源，例如 `-Origin https://eval.example.com`。API 端口绑定主机回环，由本机代理转发。代理必须保持浏览器 Origin，Origin 与配置精确一致。需要采信代理头时，设置 `AGENTEVAL_TRUSTED_PROXY_IPS` 为精确代理地址，重启服务。

```powershell
.\agenteval.ps1 -Action install -Origin https://eval.example.com -Port 8000
.\agenteval.ps1 -Action start
.\agenteval.ps1 -Action init-admin -Username admin
```

管理员初始化在部署端交互输入密码，已有身份时会拒绝重复初始化。管理员在团队与凭据创建成员、分配项目角色，成员第一次使用由管理员设置的临时密码登录后必须改密。管理员自己设置的初始化密码可以在个人账户中修改。

## 配置责任和排错

管理员在“系统设置与自检”检查数据库、迁移、执行引擎、Worker、允许清单、凭据和 Judge。已就绪表示当前配置或观测检查通过，Judge 配置通过后仍需一次实际调用核验。

| 现象 | 处理步骤 |
|---|---|
| 页面能打开但登录提示来源错误 | 核对浏览器地址和 AGENTEVAL_SESSION_ORIGINS，HTTPS 使用 Secure Cookie，回环 HTTP 使用本机模式，重启 API |
| 没有 Worker 或评测一直等待 | 执行 start，然后检查 worker、dispatcher、db 和 redis 的状态与日志，网络恢复后持久化队列会继续调度 |
| HTTP 地址不允许 | 在部署 .env 设置 AGENTEVAL_HTTP_ALLOWLIST 为精确主机:端口，重启 API 与 Worker |
| 缺凭据或凭据版本变化 | 在 .env 配置 AGENTEVAL_AGENT_SECRET_HTTP_MAIN，重启后在团队与凭据登记该变量引用。轮换值后登记新引用并发布新 Agent 版本 |
| Judge 未启用 | 配置 AGENTEVAL_JUDGE_ENDPOINT、AGENTEVAL_JUDGE_MODEL 和供应商所需 AGENTEVAL_JUDGE_API_KEY，重启后选择语义 Judge |
| 规则方案可执行但自然语言比较失败 | 核对预检中的评分方式，精确匹配按固定参考值判定。需要语义评判时明确选择语义 Judge 并配置模型 |
| init-admin 被拒绝 | 已有身份时请联系现有管理员。由其重置成员密码，完成重新登录和个人改密 |
| 端口占用 | 修改 .env 的 AGENTEVAL_API_PORT，并同步本机 Origin 或代理转发目标，重新 start |

团队包仅传递显式列出的环境配置。新增凭据变量时在部署 Compose 的共享 runtime 块加入该变量，并在 API 与 Worker 中保持一致。修改配置后执行 start 重建受影响服务。规则样例无需 Judge 或外部 Agent 服务。

## 备份、恢复与升级

`/health` 检查 API 进程存活，`/ready` 检查数据库、队列、调度器、Worker 和维护循环的业务就绪。Compose 的 API 存活检查避免启动顺序循环，`check` 和工作台自检用于检查执行准备状态。所有服务配置退出后的自动重启策略。主机应由运维配置 Docker 随系统启动。

```powershell
.\agenteval.ps1 -Action backup -Backup D:\AgentEvalBackups\before-upgrade
.\agenteval.ps1 -Action upgrade -Image ghcr.io/mml665/agenteval@sha256:新发布摘要 -Backup D:\AgentEvalBackups\upgrade-checkpoint
.\agenteval.ps1 -Action stop
.\agenteval.ps1 -Action start
```

备份期间停止 API、Worker 和 dispatcher，保存 PostgreSQL 全库、自有环境卷和部署配置，并记录文件 SHA256。完成或失败后重新启动服务。停止前应由管理员确认业务 Agent 的外部副作用和在途执行状态。Redis 投递可由数据库队列重建。

备份包含账号和秘密值，需限制读取权限并由部署方加密和转存。脚本在新目录中写备份，对既有目标拒绝覆盖。

恢复使用独立目录和新的实例名，在确认目标没有任何既有 Compose 数据卷后操作。

```powershell
.\agenteval.ps1 -Action install -Directory D:\AgentEvalRestored -Instance agenteval-restored -Port 8011
.\agenteval.ps1 -Action restore -Directory D:\AgentEvalRestored -Instance agenteval-restored -Port 8011 -Backup D:\AgentEvalBackups\before-upgrade
```

恢复读取备份中的镜像摘要、数据库与环境，并保留账号、密钥和固定报告。启动前核对新目录 .env 中的 Origin、代理和端口，之后用同样 Directory、Instance 执行 start 和 check。数据库迁移失败时，使用升级前备份在独立实例恢复，完成验证后由运维切换流量。同结构镜像可按原有部署验收工具演练回退，跨结构回退使用完整备份恢复。

## 从源码体验

源码体验需预先安装 Python 3.11+、Node.js 22 和 npm。之后执行以下命令，安装器完成依赖和前端构建，使用独立 .env.local 与本机数据库。

```powershell
.\scripts\install-local.ps1
.\scripts\start-local.ps1 -TeamLocal -InitializeAdmin
```

以后启动去掉 InitializeAdmin。已有的部署 .env 和数据库继续按原启动方式管理。
