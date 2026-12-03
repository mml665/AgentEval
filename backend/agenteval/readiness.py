"""Deployment diagnostics and a durable offline sample, using normal evaluation contracts."""
import json
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi import BackgroundTasks, Depends, HTTPException, Request
from sqlalchemy import inspect, select, text

from agenteval import __version__
from agenteval.contracts import RunCreate, digest
from agenteval.db import (Agent, AgentVersion, BaselineSetting, Benchmark, BenchmarkVersion, Comparison,
    CredentialVersion, GradingBatch, ProfileVersion, Project, ProjectMembership, Run, SampleWorkspace, TestCase)
from agenteval.security import lock_security
from agenteval.service import compare

ROOT = Path(__file__).resolve().parents[2]


def diagnostics(settings, sessions, health):
    checks = []

    def add(name, state, action="", restart=False):
        checks.append({"name": name, "state": state, "action": action, "restart_required": restart, "owner": "部署管理员"})

    try:
        with sessions() as session:
            session.execute(select(1))
            add("数据库", "ready")
            expected = ScriptDirectory.from_config(Config(str(ROOT / "alembic.ini"))).get_current_head()
            revision = session.execute(text("select version_num from alembic_version")).scalar() if inspect(session.bind).has_table("alembic_version") else None
            add("数据库迁移", "ready" if revision == expected else "error",
                "" if revision == expected else "执行 python -m agenteval init-db 完成迁移。")
            refs = list(session.scalars(select(CredentialVersion).where(CredentialVersion.revoked.is_(False))))
            from agenteval.credentials import CredentialError, resolve
            missing = 0
            for row in refs:
                try:
                    resolve(session, settings, row.project_id, {"credential_version_id": row.id})
                except CredentialError:
                    missing += 1
            add("HTTP 凭据引用", "error" if missing else "ready" if refs else "disabled",
                f"有 {missing} 项引用无法解析或已经轮换，请补齐引用所指变量并重启 API 与 Worker。" if missing else
                "在团队与凭据登记服务端环境变量引用。" if not refs else "", bool(missing))
    except Exception:
        add("数据库连接或结构", "error", "检查数据库服务、连接配置和迁移命令。", True)
    try:
        state = health()
        add("执行引擎", "ready" if state.get("ready") else "error",
            "" if state.get("ready") else "检查 API 维护循环及 Worker、调度器和 Redis 服务。", True)
        add("Worker 与调度器", "disabled" if settings.execution_mode == "local" else "ready" if state.get("ready") else "error",
            "本机模式由 API 执行。" if settings.execution_mode == "local" else
            "运行交付包 start，并检查 worker、dispatcher、redis 的状态与日志。", settings.execution_mode != "local")
    except Exception:
        add("执行引擎", "error", "检查数据库、Redis、Worker 以及 dispatcher 的连接。", True)
    add("个人身份", "ready" if settings.auth_mode == "team" else "disabled",
        "团队部署设置 AGENTEVAL_AUTH_MODE=team，初始化管理员。" if settings.auth_mode != "team" else "", settings.auth_mode != "team")
    add("登录来源与 Cookie", "ready",
        "页面来源必须精确匹配 AGENTEVAL_SESSION_ORIGINS。团队 HTTPS 使用 Secure Cookie，本机 HTTP 只允许回环地址。修改后重启 API。",
        True)
    add("HTTP 允许清单", "ready" if settings.http_allowlist else "disabled",
        "接入前配置 AGENTEVAL_HTTP_ALLOWLIST 为精确主机:端口，然后重启 API 与 Worker。", True)
    add("凭据指纹密钥", "ready" if len(settings.credential_fingerprint_key) >= 32 else "disabled",
        "配置至少 32 字符的 AGENTEVAL_CREDENTIAL_FINGERPRINT_KEY，API 与 Worker 使用同一值。", True)
    configured = bool(settings.judge_endpoint and settings.judge_model)
    partial = bool(settings.judge_endpoint) != bool(settings.judge_model)
    add("语义 Judge", "error" if partial else "ready" if configured else "disabled",
        "配置 AGENTEVAL_JUDGE_ENDPOINT、AGENTEVAL_JUDGE_MODEL 和供应商所需的 AGENTEVAL_JUDGE_API_KEY，重启 API 与 Worker。配置检查不发送模型请求，首次语义评测核验实际可用性。",
        True)
    add("Web 管理界面", "ready" if (ROOT / "frontend/dist/index.html").is_file() else "error",
        "使用带前端资源的固定版本镜像，或完成本机构建。")
    return {"version": __version__, "execution_mode": settings.execution_mode,
            "origins": list(settings.session_origins), "http_allowlist": list(settings.http_allowlist),
            "checks": checks, "ready": not any(row["state"] == "error" for row in checks)}


def install(router, settings, sessions, database, get, serialize, create_run, health):
    @router.get("/operations/configuration")
    def configuration():
        return diagnostics(settings, sessions, health)

    @router.post("/onboarding/sample")
    def sample(request: Request, tasks: BackgroundTasks, session=Depends(database)):
        principal = request.state.principal
        if principal.kind not in ("user", "legacy_team"):
            raise HTTPException(403, detail={"code": "PERSONAL_SESSION_REQUIRED"})
        owner = principal.id or "legacy"
        lock_security(session)
        if session.bind.dialect.name == "postgresql":
            session.execute(text("select pg_advisory_xact_lock(:key)"),
                {"key": int(digest("sample:" + owner)[:15], 16)})
        workspace = session.scalar(select(SampleWorkspace).where(SampleWorkspace.owner_key == owner))
        if workspace is None:
            project = Project(name="订单 Agent 评测", description="离线样例项目 · 确定性插件与固定标签")
            session.add(project); session.flush()
            if principal.kind == "user":
                session.add(ProjectMembership(project_id=project.id, user_id=principal.id, role="evaluator"))
            agent = Agent(project_id=project.id, name="Order Assistant", description="离线版本回归样例", adapter_type="python")
            benchmark = Benchmark(project_id=project.id, name="订单查询 Golden Cases", description="确定性订单用例")
            session.add_all([agent, benchmark]); session.flush()
            document = json.loads((ROOT / "benchmarks/orders.json").read_text(encoding="utf-8"))
            cases = sorted(document["cases"], key=lambda c: c["case_key"])
            bv = BenchmarkVersion(benchmark_id=benchmark.id, version="1.0", case_count=len(cases),
                content_hash=digest({"schema_version": "0.1", "cases": cases}))
            from agenteval.contracts import ProfileCreate
            profile = ProfileCreate(project_id=project.id, name="订单质量评测", version="1.0",
                evaluators=[{"instance_id": "answer", "id": "exact_match"},
                    {"instance_id": "tools", "id": "tool_selection", "hard_constraint": True},
                    {"instance_id": "steps", "id": "trajectory"}],
                gate={"core_case_keys": ["order-1001"]})
            definition = profile.model_dump(exclude={"project_id", "name", "version", "description"})
            pv = ProfileVersion(project_id=project.id, name=profile.name, version=profile.version,
                definition=definition, content_hash=digest(definition))
            session.add_all([bv, pv]); session.flush()
            for case in cases:
                session.add(TestCase(benchmark_version_id=bv.id, case_key=case["case_key"], definition=case))
            runs = []
            session.info["defer_run_commit"] = True
            session.info["product_source"] = {"kinds": ["constructed"], "details": "平台离线订单示例：构造订单、确定性本地插件与开发标签；不调用真实模型，不是外部 Agent 业务验收。", "urls": []}
            try:
                for n in (1, 2):
                    config = {"plugin_id": f"example.order.v{n}"}
                    av = AgentVersion(agent_id=agent.id, version=f"{n}.0", configuration=config,
                        capabilities=["tool_calls", "workflow_steps", "retrieval_results"], effects="read_only",
                        content_hash=digest(config))
                    session.add(av); session.flush()
                    runs.append(create_run(RunCreate(agent_version_id=av.id, benchmark_version_id=bv.id,
                        profile_version_id=pv.id), tasks, None, session))
            finally:
                session.info.pop("defer_run_commit", None)
                session.info.pop("product_source", None)
            workspace = SampleWorkspace(owner_key=owner, project_id=project.id,
                resources={"agent_id": agent.id, "benchmark_version_id": bv.id, "run_ids": [r["id"] for r in runs]})
            session.add(workspace)
            session.commit()
            return {"project": serialize(project), "status": "running"}
        data = workspace.resources
        runs = [get(session, Run, key) for key in data["run_ids"]]
        batches = [session.scalar(select(GradingBatch).where(GradingBatch.run_id == run.id,
                   GradingBatch.revision == 0)) for run in runs]
        if not data.get("comparison_id") and all(batch.status == "completed" for batch in batches):
            comparison = Comparison(report=compare(session, *batches, "strict"))
            session.add(comparison); session.flush()
            session.add(BaselineSetting(project_id=workspace.project_id, agent_id=data["agent_id"],
                benchmark_version_id=data["benchmark_version_id"], grading_batch_id=batches[0].id,
                actor=principal.actor()))
            workspace.resources = {**data, "comparison_id": comparison.id}
            session.commit()
        value = {"project": serialize(get(session, Project, workspace.project_id)),
                 "run_ids": data["run_ids"], "status": "completed" if workspace.resources.get("comparison_id") else "running",
                 "comparison_id": workspace.resources.get("comparison_id")}
        session.commit()
        return value
