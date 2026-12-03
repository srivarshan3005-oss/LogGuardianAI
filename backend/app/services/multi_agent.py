"""
AI Multi-Agent Framework (Phase 2 cont.). A Planner Agent breaks a natural-
language request into subtasks, an Agent Coordinator routes each subtask to
one of five specialist agents, and every agent answers by calling an
*existing* Repository Intelligence service — this module has no independent
analysis logic of its own, only routing, aggregation, and explanation.

Specialist agents and what each one reuses:
  - RepositoryAgent    -> app.ai.orchestrator.ask_repository_assistant /
                          app.services.repository_assistant
  - CodeAnalysisAgent  -> app.services.repository_health (hotspots, quality,
                          recommendations) + app.services.incident_prediction
                          (module_risk_scores) for "risky modules"
  - SecurityAgent      -> app.services.incident_prediction.security_findings
                          + prediction_recommendations (security category)
  - PerformanceAgent   -> app.services.repository_assistant.intelligent_suggestions
                          (performance category) + repository_health metrics
  - IncidentAgent      -> app.services.incident_prediction (predicted_incidents,
                          hotspot_predictions, prediction_recommendations)
  - InfrastructureAgent -> app.services.infrastructure.aggregator (live
                          Docker/Kubernetes/CI-CD state + deployment
                          timeline/correlation), reusing Incident Prediction
                          for repository risk exactly like IncidentAgent does

SharedContext memoizes every one of those calls per repository within a
single coordinator run, so if two agents need the same underlying signal
(e.g. both CodeAnalysisAgent and IncidentAgent read module risk scores) it
is computed once. The Agent Coordinator also deduplicates the *plan*
itself — if the Planner routes the same agent twice for one request, only
one execution happens (see AgentCoordinator._dedupe_plan).
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy.orm import Session

from app.models import CodeFile, Repository
from app.services import code_intelligence, incident_prediction, repository_assistant, repository_health, semantic_search

logger = logging.getLogger("logguardian.multi_agent")

AGENT_NAMES = ["repository", "code_analysis", "security", "performance", "incident", "infrastructure"]
MAX_AGENTS_PER_RUN = 6
ASYNC_AGENT_TIMEOUT_SECONDS = 120

_KEYWORDS: dict[str, tuple[str, ...]] = {
    "security": ("secur", "vulnerab", "cve", "exploit", "injection", "credential", "secret", "auth"),
    "performance": ("perform", "slow", "latency", "bottleneck", "optimi", "n+1", "scal", "speed"),
    "incident": ("incident", "predict", "outage", "risk of failure", "failure risk", "will break", "reliab"),
    "code_analysis": ("technical debt", "tech debt", "hotspot", "risky module", "code quality", "refactor",
                       "complexity", "dead code", "duplicate"),
    "infrastructure": ("deploy", "container", "docker", "kubernetes", "k8s", "pod", "cluster", "pipeline",
                        "ci/cd", "cicd", "build fail", "rollback", "restart", "crashloop", "infrastructure"),
}


# ---------------------------------------------------------------------------
# Shared Context — memoized repository signals reused across agents within
# one coordinator run. Nothing here recomputes what another service already
# owns; it only caches the return values.
# ---------------------------------------------------------------------------

@dataclass
class SharedContext:
    db: Session
    repository: Repository

    _metrics: dict | None = field(default=None, init=False, repr=False)
    _hotspots: dict | None = field(default=None, init=False, repr=False)
    _quality: dict | None = field(default=None, init=False, repr=False)
    _recommendations: list[dict] | None = field(default=None, init=False, repr=False)
    _module_risks: list[dict] | None = field(default=None, init=False, repr=False)
    _file_risks: list[dict] | None = field(default=None, init=False, repr=False)
    _security_findings: list[dict] | None = field(default=None, init=False, repr=False)
    _prediction_dashboard: dict | None = field(default=None, init=False, repr=False)
    _semantic_cache: dict[str, list[dict]] = field(default_factory=dict, init=False, repr=False)

    @property
    def repository_id(self) -> str:
        return self.repository.id

    def metrics(self) -> dict:
        if self._metrics is None:
            self._metrics = repository_health.code_metrics(self.db, self.repository_id)
        return self._metrics

    def hotspots(self, limit: int = 15) -> dict:
        if self._hotspots is None:
            self._hotspots = repository_health.risk_hotspots(self.db, self.repository_id, limit=limit)
        return self._hotspots

    def quality(self) -> dict:
        if self._quality is None:
            self._quality = repository_health.quality_score(self.db, self.repository_id, metrics=self.metrics())
        return self._quality

    def health_recommendations(self) -> list[dict]:
        if self._recommendations is None:
            self._recommendations = repository_health.recommendations(self.db, self.repository_id, metrics=self.metrics())
        return self._recommendations

    def module_risks(self) -> list[dict]:
        if self._module_risks is None:
            self._module_risks = incident_prediction.module_risk_scores(self.db, self.repository_id)
        return self._module_risks

    def file_risks(self) -> list[dict]:
        if self._file_risks is None:
            self._file_risks = incident_prediction.file_risk_scores(self.db, self.repository_id)
        return self._file_risks

    def security_findings(self) -> list[dict]:
        if self._security_findings is None:
            self._security_findings = incident_prediction.security_findings(self.db, self.repository_id)
        return self._security_findings

    def prediction_dashboard(self) -> dict:
        if self._prediction_dashboard is None:
            self._prediction_dashboard = incident_prediction.build_prediction_dashboard(self.db, self.repository_id)
        return self._prediction_dashboard

    def semantic_hits(self, query: str, limit: int = 6) -> list[dict]:
        key = f"{query.strip().lower()}::{limit}"
        if key not in self._semantic_cache:
            self._semantic_cache[key] = (
                semantic_search.semantic_search(self.db, [self.repository_id], query, limit=limit)
                if query.strip() else []
            )
        return self._semantic_cache[key]


# ---------------------------------------------------------------------------
# Planner Agent — breaks a request into an ordered list of subtasks, each
# assigned to one specialist agent. Reuses nothing analytical itself (that's
# the point of a planner); it only decides *what* to run and in what order.
# ---------------------------------------------------------------------------

class PlannerAgent:
    name = "planner"

    def plan(self, message: str, *, force_agents: list[str] | None = None) -> list[dict]:
        """Returns an ordered subtask list: [{"agent", "subtask", "order"}].
        `force_agents` (if given) short-circuits keyword detection — used
        by dashboard/report-style requests that explicitly want specific
        agents rather than a routed guess."""
        if force_agents:
            seen: list[str] = []
            for a in force_agents:
                if a in AGENT_NAMES and a not in seen:
                    seen.append(a)
            agents = seen or ["repository"]
        else:
            lowered = message.lower()
            matched = [name for name, kws in _KEYWORDS.items() if any(kw in lowered for kw in kws)]
            if not matched:
                # No specialist keyword matched — this is a general
                # repository question, so the Repository Agent alone
                # answers it (the common case for plain Q&A).
                matched = ["repository"]
            agents = matched

        # Coordination order: Repository Agent first (it seeds general
        # context), then the specialists, incident last (it synthesizes
        # risk from signals the others may also touch).
        order_priority = {"repository": 0, "code_analysis": 1, "security": 2, "performance": 3, "incident": 4,
                           "infrastructure": 5}
        agents.sort(key=lambda a: order_priority.get(a, 9))

        return [
            {"agent": agent, "subtask": _SUBTASK_DESCRIPTIONS.get(agent, agent), "order": i}
            for i, agent in enumerate(agents)
        ]


_SUBTASK_DESCRIPTIONS = {
    "repository": "Answer the repository-specific question using indexed code, dependency, and semantic context.",
    "code_analysis": "Analyze the repository for technical debt, hotspots, and risky modules.",
    "security": "Analyze the repository for security findings and produce recommendations.",
    "performance": "Identify performance bottlenecks and suggest optimizations.",
    "incident": "Reuse incident predictions to explain risk and recommend mitigations.",
    "infrastructure": "Reuse live Docker/Kubernetes/CI-CD collection and the deployment timeline to explain infrastructure state and risk.",
}


# ---------------------------------------------------------------------------
# Specialist agents — one class each, one `run()` entry point each, always
# returning {"answer", "reasoning_summary", "output", "confidence"}.
# ---------------------------------------------------------------------------

class RepositoryAgent:
    name = "repository"

    async def run(self, ctx: SharedContext, message: str, *, path: str | None = None,
                   history: list[dict] | None = None, organization_id: str | None = None,
                   actor_user_id: str | None = None) -> dict:
        from app.ai import orchestrator
        result = await orchestrator.ask_repository_assistant(
            ctx.db, ctx.repository, message, path=path, history=history,
            organization_id=organization_id, actor_user_id=actor_user_id,
        )
        reasoning = (
            f"Answered from the Repository Assistant's context bundle "
            f"({len(result['cited_files'])} cited file(s), {len(result['cited_symbols'])} cited symbol(s)) "
            f"via the {result['provider']} provider."
        )
        return {
            "answer": result["answer"],
            "reasoning_summary": reasoning,
            "output": {
                "cited_files": result["cited_files"],
                "cited_symbols": result["cited_symbols"],
                "provider": result["provider"],
                "source": result["source"],
            },
            "confidence": result["confidence"],
        }


class CodeAnalysisAgent:
    name = "code_analysis"

    def run(self, ctx: SharedContext) -> dict:
        metrics = ctx.metrics()
        if metrics["file_count"] == 0:
            return {
                "answer": "No indexed files yet — sync this repository before running code analysis.",
                "reasoning_summary": "Repository has zero indexed files.",
                "output": {"technical_debt": [], "hotspots": [], "risky_modules": []},
                "confidence": 10,
            }

        quality = ctx.quality()
        debt = [r for r in ctx.health_recommendations() if r["title"] not in
                ("No indexed files", "No significant issues detected")]
        hotspots = ctx.hotspots(limit=10)["hotspots"]
        risky_modules = [m for m in ctx.module_risks() if m["severity"] in ("critical", "high")][:10]

        parts = [
            f"Code quality score is {quality['score']} ({quality['grade']}) across {metrics['file_count']} indexed file(s)."
        ]
        if debt:
            parts.append(f"{len(debt)} technical-debt item(s) detected, top: {debt[0]['title']}.")
        if hotspots:
            parts.append(f"Highest-risk hotspot: `{hotspots[0]['path']}` (risk score {hotspots[0]['risk_score']}).")
        if risky_modules:
            parts.append(
                f"{len(risky_modules)} module(s) at elevated risk, worst: `{risky_modules[0]['module']}` "
                f"(avg risk {risky_modules[0]['average_risk_score']})."
            )
        else:
            parts.append("No modules currently score as critical/high risk.")

        return {
            "answer": " ".join(parts),
            "reasoning_summary": (
                f"Derived from repository_health.quality_score ({len(quality['factors'])} penalty factor(s)), "
                f"risk_hotspots, recommendations, and incident_prediction.module_risk_scores — "
                f"no independent analysis performed."
            ),
            "output": {
                "quality_score": quality,
                "technical_debt": debt[:15],
                "hotspots": hotspots,
                "risky_modules": risky_modules,
            },
            "confidence": 70 if metrics["file_count"] else 10,
        }


class SecurityAgent:
    name = "security"

    def run(self, ctx: SharedContext) -> dict:
        findings = ctx.security_findings()
        recs = incident_prediction.prediction_recommendations(
            ctx.db, ctx.repository_id, file_risks=ctx.file_risks(), security=findings,
        )
        security_recs = [r for r in recs if r["category"] == "security"]

        if not findings:
            answer = "No lexical security-pattern findings were detected in the indexed code."
        else:
            by_pattern: dict[str, int] = {}
            for f in findings:
                by_pattern[f["pattern"]] = by_pattern.get(f["pattern"], 0) + 1
            top_pattern = max(by_pattern.items(), key=lambda kv: kv[1])
            answer = (
                f"{len(findings)} potential security finding(s) across {len(set(f['path'] for f in findings))} "
                f"file(s). Most common pattern: {top_pattern[0]} ({top_pattern[1]} occurrence(s)). "
                f"Example: `{findings[0]['path']}` line {findings[0]['line_number']} — {findings[0]['description']}"
            )

        return {
            "answer": answer,
            "reasoning_summary": (
                "Derived from incident_prediction.security_findings (lexical pattern scan) and "
                "prediction_recommendations' security category — a pattern match, not a confirmed vulnerability; "
                "verify each finding manually."
            ),
            "output": {"findings": findings, "recommendations": security_recs},
            "confidence": 60 if findings else 55,
        }


class PerformanceAgent:
    name = "performance"

    def run(self, ctx: SharedContext) -> dict:
        suggestions = repository_assistant.intelligent_suggestions(ctx.db, ctx.repository_id)
        perf_findings = [s for s in suggestions if s["category"] == "performance"]
        large_files = repository_health.largest_files(ctx.db, ctx.repository_id, limit=5)

        if not perf_findings and not large_files:
            answer = "No performance bottleneck patterns or unusually large files were detected."
        else:
            parts = []
            if perf_findings:
                parts.append(f"{len(perf_findings)} performance finding(s), e.g. {perf_findings[0]['description']}")
            if large_files:
                parts.append(
                    f"Largest indexed file is `{large_files[0]['path']}` "
                    f"({large_files[0]['lines_of_code']} lines) — a candidate for splitting."
                )
            answer = " ".join(parts)

        optimizations = [
            {"path": f["related_paths"][0] if f["related_paths"] else None, "suggestion": f["description"]}
            for f in perf_findings
        ]

        return {
            "answer": answer,
            "reasoning_summary": (
                "Derived from repository_assistant.intelligent_suggestions' performance category "
                "(nested-loop / I/O-in-loop lexical scan) plus repository_health.largest_files — "
                "no independent static analysis performed."
            ),
            "output": {"findings": perf_findings, "optimizations": optimizations, "largest_files": large_files},
            "confidence": 55 if (perf_findings or large_files) else 45,
        }


class IncidentAgent:
    name = "incident"

    def run(self, ctx: SharedContext) -> dict:
        dashboard = ctx.prediction_dashboard()
        repo_risk = dashboard["repository_risk"]
        incidents = dashboard["predicted_incidents"][:5]
        recs = [r for r in dashboard["recommendations"] if r["category"] == "preventive"]

        if not incidents:
            answer = f"Repository-wide risk score is {repo_risk['score']} ({repo_risk['severity']}). No elevated-risk files currently stand out as predicted-incident candidates."
        else:
            top = incidents[0]
            answer = (
                f"Repository-wide risk score is {repo_risk['score']} ({repo_risk['severity']}). "
                f"Top predicted-incident candidate: `{top['path']}` "
                f"(failure probability {top['failure_probability']}, {top['severity']})."
            )

        mitigations = [
            {"title": r["title"], "description": r["description"], "related_paths": r["related_paths"]}
            for r in recs
        ]

        return {
            "answer": answer,
            "reasoning_summary": (
                "Derived entirely from incident_prediction.build_prediction_dashboard "
                "(repository_risk_score, predicted_incidents, prediction_recommendations) — "
                "a ranking of existing repository signals, not a forecast of a specific future event."
            ),
            "output": {
                "repository_risk": repo_risk,
                "predicted_incidents": incidents,
                "mitigations": mitigations,
                "disclaimer": dashboard["disclaimer"],
            },
            "confidence": 65 if incidents else 40,
        }


class InfrastructureAgent:
    """
    Answers infrastructure questions (deployments, container/pod health,
    CI/CD failures, "why did this deployment fail", "what changed before
    this incident") by calling the Phase 5 aggregator, which itself only
    orchestrates the existing Docker/Kubernetes/CI-CD collectors and the
    existing Incident Prediction service — this agent adds no analysis
    logic of its own, only routing and explanation, matching every other
    agent in this file. Async like RepositoryAgent, since the underlying
    collectors make live network/socket calls.
    """
    name = "infrastructure"

    async def run(self, ctx: SharedContext) -> dict:
        from app.services.infrastructure import aggregator

        organization_id = ctx.repository.organization_id
        overview = await aggregator.infrastructure_overview(ctx.db, organization_id)
        timeline = aggregator.deployment_timeline(
            ctx.db, organization_id, repository_id=ctx.repository_id, limit=5,
        )

        docker_risks = overview["docker"].get("risks", [])
        k8s_risks = overview["kubernetes"].get("risks", [])
        all_risks = docker_risks + k8s_risks

        if overview["total_connections"] == 0:
            answer = "No infrastructure connections are configured for this organization yet."
            confidence = 20
        elif overview["connected_sources"] == 0:
            answer = (
                f"{overview['unavailable_sources']} infrastructure connection(s) are configured but none are "
                "currently reachable — infrastructure state is unavailable, not fabricated."
            )
            confidence = 30
        elif all_risks:
            top = all_risks[0]
            answer = (
                f"{len(all_risks)} infrastructure risk(s) detected. Most urgent: {top['detail']} "
                f"({top['severity']})."
            )
            confidence = 60
        else:
            answer = (
                f"{overview['connected_sources']} infrastructure source(s) connected; no active risks detected "
                f"across Docker/Kubernetes. {overview['active_incidents']} open incident(s) in this repository's org."
            )
            confidence = 55

        if timeline:
            latest = timeline[0]
            answer += f" Most recent deployment: {latest.get('message') or latest['id']} at {latest['occurred_at']}."

        return {
            "answer": answer,
            "reasoning_summary": (
                "Derived from app.services.infrastructure.aggregator.infrastructure_overview and "
                "deployment_timeline (live Docker/Kubernetes/CI-CD collection plus stored infrastructure "
                "events), reusing Incident Prediction's repository_risk_score for correlation — no "
                "independent infrastructure analysis logic."
            ),
            "output": {
                "connected_sources": overview["connected_sources"],
                "unavailable_sources": overview["unavailable_sources"],
                "risks": all_risks[:10],
                "active_incidents": overview["active_incidents"],
                "recent_deployments": timeline[:5],
            },
            "confidence": confidence,
        }


AGENTS: dict[str, object] = {
    "repository": RepositoryAgent(),
    "code_analysis": CodeAnalysisAgent(),
    "security": SecurityAgent(),
    "performance": PerformanceAgent(),
    "incident": IncidentAgent(),
    "infrastructure": InfrastructureAgent(),
}


# ---------------------------------------------------------------------------
# Agent Coordinator — runs a Planner-produced plan, deduplicates it,
# executes each agent (passing the same SharedContext to every one),
# and merges outputs into one final answer. Persistence (AgentRun /
# AgentTaskExecution / session messages) lives in the router, which is
# consistent with how AssistantConversation persistence lives in
# routers/repository_assistant.py rather than in the service layer.
# ---------------------------------------------------------------------------

class AgentCoordinator:
    def __init__(self) -> None:
        self.planner = PlannerAgent()

    @staticmethod
    def _dedupe_plan(plan: list[dict]) -> list[dict]:
        """Prevents duplicate work: if the plan names the same agent more
        than once, keep only its first (lowest-order) occurrence."""
        seen: set[str] = set()
        deduped = []
        for step in plan:
            if step["agent"] in seen:
                continue
            seen.add(step["agent"])
            deduped.append(step)
        return deduped

    async def run(
        self, db: Session, repo: Repository, message: str, *,
        path: str | None = None, history: list[dict] | None = None,
        force_agents: list[str] | None = None,
        organization_id: str | None = None, actor_user_id: str | None = None,
    ) -> dict:
        """Executes the full plan -> agents -> merge pipeline. Returns
        {"plan", "agents_used", "task_executions", "answer", "confidence"}
        where task_executions is a list of per-agent execution records
        ready to persist as AgentTaskExecution rows."""
        raw_plan = self.planner.plan(message, force_agents=force_agents)
        plan = self._dedupe_plan(raw_plan)[:MAX_AGENTS_PER_RUN]
        if not plan:
            plan = self.planner.plan(message, force_agents=["repository"])
        ctx = SharedContext(db=db, repository=repo)

        task_executions: list[dict] = []
        for step in plan:
            agent_name = step["agent"]
            agent = AGENTS[agent_name]
            started_at = datetime.utcnow()
            try:
                if agent_name == "repository":
                    result = await asyncio.wait_for(agent.run(
                        ctx, message, path=path, history=history,
                        organization_id=organization_id, actor_user_id=actor_user_id,
                    ), timeout=ASYNC_AGENT_TIMEOUT_SECONDS)
                elif agent_name == "infrastructure":
                    result = await asyncio.wait_for(agent.run(ctx), timeout=ASYNC_AGENT_TIMEOUT_SECONDS)
                else:
                    result = agent.run(ctx)
                task_executions.append({
                    "agent_name": agent_name,
                    "subtask": step["subtask"],
                    "sequence": step["order"],
                    "status": "completed",
                    "reasoning_summary": result["reasoning_summary"],
                    "output": result["output"],
                    "answer": result["answer"],
                    "confidence": result["confidence"],
                    "error": None,
                    "started_at": started_at,
                    "completed_at": datetime.utcnow(),
                })
            except Exception as exc:  # noqa: BLE001 - one agent's failure must not break the run
                logger.exception("multi-agent run: agent %s failed on subtask %r", agent_name, step["subtask"])
                task_executions.append({
                    "agent_name": agent_name,
                    "subtask": step["subtask"],
                    "sequence": step["order"],
                    "status": "failed",
                    "reasoning_summary": f"{agent_name} agent raised an unexpected error.",
                    "output": {},
                    "answer": "",
                    "confidence": 0,
                    "error": f"Agent execution failed ({type(exc).__name__}); details are retained only in server logs.",
                    "started_at": started_at,
                    "completed_at": datetime.utcnow(),
                })

        answer, confidence = self._merge(task_executions)
        return {
            "plan": plan,
            "agents_used": [t["agent_name"] for t in task_executions],
            "task_executions": task_executions,
            "answer": answer,
            "confidence": confidence,
        }

    @staticmethod
    def _merge(task_executions: list[dict]) -> tuple[str, int]:
        """Merges every completed agent's answer into one coherent
        response, and averages confidence across completed agents (a
        failed agent contributes neither text nor to the average)."""
        completed = [t for t in task_executions if t["status"] == "completed" and t["answer"]]
        if not completed:
            return "No agent could produce an answer for this request.", 0

        if len(completed) == 1:
            return completed[0]["answer"], completed[0]["confidence"]

        parts = []
        label = {
            "repository": "Repository", "code_analysis": "Code Analysis", "security": "Security",
            "performance": "Performance", "incident": "Incident", "infrastructure": "Infrastructure",
        }
        for t in completed:
            parts.append(f"[{label.get(t['agent_name'], t['agent_name'])}] {t['answer']}")
        confidence = round(sum(t["confidence"] for t in completed) / len(completed))
        return " ".join(parts), confidence


coordinator = AgentCoordinator()


def invoke_registered_agent_tool(db: Session, organization_id: str, agent_name: str,
                                 plugin_id: str, tool_name: str, tool_input: dict,
                                 approval_id: str | None = None,
                                 runtime_approval_id: str | None = None,
                                 initiated_by: str | None = None) -> dict:
    """Explicit opt-in plugin-tool adapter; never called by analytical specialists implicitly.

    Only the built-in specialist names (or "workflow") may be used, so a caller can
    never mint an arbitrary privileged internal identity."""
    from app.services import agent_tool_gateway
    from app.plugins.runtime.errors import ServiceError
    if agent_name not in AGENT_NAMES and agent_name != "workflow":
        raise ServiceError("unknown internal agent", 422)
    principal = agent_tool_gateway.get_internal_principal(db, organization_id, agent_name)
    if approval_id:
        return agent_tool_gateway.execute_approved(db, principal, approval_id, plugin_id,
            tool_name, tool_input, runtime_approval_id)
    return agent_tool_gateway.request_action(db, principal, plugin_id, tool_name, tool_input, initiated_by)
