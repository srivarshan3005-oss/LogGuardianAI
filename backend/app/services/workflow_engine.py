"""
Workflow Automation Engine.

A Workflow is a saved, ordered list of steps. Each step's `type` maps to a
handler below that calls straight into an existing Repository Intelligence
service — the engine never re-implements analysis, it only sequences it,
passes outputs between steps, evaluates per-step conditions, retries
failures, and persists everything as a WorkflowRun/WorkflowStepRun for the
Workflow Dashboard and execution-history API.

Execution model: `execute_run(run_id)` is launched as a fire-and-forget
asyncio task (see app/routers/workflows.py) and opens its OWN database
session (SessionLocal), never the request-scoped one — the request that
triggered the run returns immediately with the run's "running" status.
Cancellation is cooperative: the run's `cancel_requested` flag is checked
between steps (not mid-step, since a step call is not interruptible), which
is what "cancellation where safely possible" means in the spec this engine
implements.
"""
from __future__ import annotations

import re

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Any, Awaitable, Callable

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models import (
    AuditLog, Repository, Workflow, WorkflowRun, WorkflowStepRun,
)
from app.services import (
    code_intelligence, incident_prediction, multi_agent, repository_assistant,
    repository_health, semantic_search,
)

logger = logging.getLogger("logguardian.workflow_engine")

TERMINAL_RUN_STATUSES = {"completed", "failed", "cancelled"}
VALID_TRIGGER_TYPES = {"manual", "repository_sync", "commit", "scheduled", "incident_risk", "health_score"}

# Arbitrary but fixed 63-bit key for pg_try_advisory_lock, mirroring
# app/services/infrastructure/sync.py's SYNC_LOCK_KEY exactly — same
# rationale: a rolling deploy or any horizontally-scaled replica set would
# otherwise run this scheduler_loop once per process, double-firing (or
# n-tuple-firing) every due schedule and metric trigger. Deliberately a
# different integer from SYNC_LOCK_KEY (8821199) since these are two
# independent background loops that must not block each other — only
# concurrent *workflow-scheduler* iterations should serialize against one
# another. Must never change once deployed, or a rolling deploy could
# briefly run two overlapping scheduler iterations.
SCHEDULER_LOCK_KEY = 8821200


# ---------------------------------------------------------------------------
# Advisory locking — prevents duplicate scheduler work across multiple
# app processes/replicas. See infrastructure/sync.py's identical pattern.
# ---------------------------------------------------------------------------

def try_acquire_scheduler_lock(db: Session) -> bool:
    return bool(db.execute(text("SELECT pg_try_advisory_lock(:key)"), {"key": SCHEDULER_LOCK_KEY}).scalar())


def release_scheduler_lock(db: Session) -> None:
    try:
        db.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": SCHEDULER_LOCK_KEY})
    except Exception:  # noqa: BLE001 - releasing must never raise into the caller's finally block
        logger.exception("failed to release workflow scheduler advisory lock")


# ---------------------------------------------------------------------------
# Step handlers — every one of these calls an existing service function.
# Signature: (db, repo, config, context) -> dict (JSON-serializable output).
# `context` holds {"trigger": {...}, "steps": {step_id: {"output": ...}}}
# so a step's config can reference an earlier step's output (see
# `_resolve_config_refs`).
# ---------------------------------------------------------------------------

def _step_repository_analysis(db: Session, repo: Repository, config: dict, context: dict) -> dict:
    return repository_health.build_health_dashboard(db, repo.id)


class StepConfigError(ValueError):
    """A workflow step is mis-configured (e.g. a required config key is missing).

    The message is authored by this module (never derived from user data, SQL, paths or
    provider responses), so it is safe to surface to the workflow author. Every OTHER
    exception type stays redacted to its class name by the engine.
    """


def _step_source_search(db: Session, repo: Repository, config: dict, context: dict) -> dict:
    query = (config.get("query") or "").strip()
    if not query:
        raise StepConfigError("source_search step requires config.query")
    limit = int(config.get("limit", 50))
    results = code_intelligence.search_code(db, [repo.id], query, limit=limit)
    return {"query": query, "result_count": len(results), "results": results}


def _step_semantic_search(db: Session, repo: Repository, config: dict, context: dict) -> dict:
    query = (config.get("query") or "").strip()
    if not query:
        raise StepConfigError("semantic_search step requires config.query")
    limit = int(config.get("limit", 20))
    results = semantic_search.semantic_search(db, [repo.id], query, limit=limit)
    return {"query": query, "result_count": len(results), "results": results}


def _step_repository_health(db: Session, repo: Repository, config: dict, context: dict) -> dict:
    metrics = repository_health.code_metrics(db, repo.id)
    return repository_health.quality_score(db, repo.id, metrics=metrics)


def _step_incident_prediction(db: Session, repo: Repository, config: dict, context: dict) -> dict:
    limit = int(config.get("limit", 15))
    risk = incident_prediction.repository_risk_score(db, repo.id)
    predicted = incident_prediction.predicted_incidents(db, repo.id, limit=limit)
    return {"risk": risk, "predicted_incidents": predicted}


def _step_security_analysis(db: Session, repo: Repository, config: dict, context: dict) -> dict:
    limit = int(config.get("limit", 50))
    findings = incident_prediction.security_findings(db, repo.id, limit=limit)
    return {"finding_count": len(findings), "findings": findings}


def _step_performance_analysis(db: Session, repo: Repository, config: dict, context: dict) -> dict:
    limit = int(config.get("limit", 10))
    return {
        "most_complex_files": repository_health.most_complex_files(db, repo.id, limit=limit),
        "circular_dependencies": repository_health.circular_dependencies(db, repo.id, limit=limit),
    }


def _step_assistant_query(db: Session, repo: Repository, config: dict, context: dict) -> dict:
    question = (config.get("question") or "").strip()
    if not question:
        raise StepConfigError("assistant_query step requires config.question")
    ctx = repository_assistant.build_context(db, repo.id, question=question, path=config.get("path"))
    return repository_assistant.heuristic_answer(db, repo.id, question, ctx)


async def _step_multi_agent(db: Session, repo: Repository, config: dict, context: dict) -> dict:
    message = (config.get("message") or "").strip()
    if not message:
        raise StepConfigError("multi_agent step requires config.message")
    result = await multi_agent.coordinator.run(
        db, repo, message, path=config.get("path"), force_agents=config.get("force_agents"),
    )
    return {
        "answer": result["answer"], "confidence": result["confidence"], "agents_used": result["agents_used"],
    }


def _step_notification(db: Session, repo: Repository, config: dict, context: dict) -> dict:
    """Explicit in-workflow notification step. Reuses the existing
    AuditLog append-only trail rather than a bespoke table or a fake
    email/SMS integration — see `_log_workflow_event`."""
    message = (config.get("message") or "Workflow notification").strip()
    severity = config.get("severity", "info")
    db.add(AuditLog(
        organization_id=repo.organization_id, action="workflow.notification",
        entity_type="repository", entity_id=repo.id,
        details={"message": message, "severity": severity},
    ))
    db.flush()
    return {"message": message, "severity": severity, "delivered_via": "audit_log"}




def _step_agent_tool(db: Session, repo: Repository, config: dict, context: dict) -> dict:
    """Opt-in plugin execution through the same human-approved Agent Tool Gateway.

    A pending approval fails this run. After an administrator approves the exact
    input, an operator reruns the workflow with approval_id in this step config.
    No awaiting_approval workflow state is created.
    """
    from app.services import agent_tool_gateway
    plugin_id = (config.get("plugin_id") or "").strip()
    tool_name = (config.get("tool_name") or "").strip()
    tool_input = config.get("input") or {}
    if not plugin_id or not tool_name or not isinstance(tool_input, dict):
        raise StepConfigError("agent_tool requires plugin_id, tool_name and object input")
    principal = agent_tool_gateway.get_internal_principal(db, repo.organization_id, "workflow")
    approval_id = config.get("approval_id")
    runtime_approval_id = config.get("runtime_approval_id")
    try:
        if approval_id:
            result = agent_tool_gateway.execute_approved(db, principal, approval_id, plugin_id,
                tool_name, tool_input, runtime_approval_id)
        else:
            result = agent_tool_gateway.request_action(db, principal, plugin_id, tool_name, tool_input,
                                                       initiated_by=context.get("initiator_user_id"))
    except Exception as exc:
        # Only our authored service errors are surfaced; provider/plugin output
        # is never interpolated into workflow error text.
        from app.plugins.runtime.errors import ServiceError
        if isinstance(exc, ServiceError):
            raise StepConfigError("Agent Tool Gateway blocked the step (" + str(exc.status) + ")") from None
        raise
    if result.get("status") == "approval_required":
        raise StepConfigError("Agent tool requires human approval. Approval ID: " + str(result.get("approval_id", "unavailable")))
    return result


STEP_HANDLERS: dict[str, Callable[..., Any]] = {
    "repository_analysis": _step_repository_analysis,
    "source_search": _step_source_search,
    "semantic_search": _step_semantic_search,
    "repository_health": _step_repository_health,
    "incident_prediction": _step_incident_prediction,
    "security_analysis": _step_security_analysis,
    "performance_analysis": _step_performance_analysis,
    "assistant_query": _step_assistant_query,
    "multi_agent": _step_multi_agent,
    "agent_tool": _step_agent_tool,
    "notification": _step_notification,
}

STEP_TYPES = sorted(STEP_HANDLERS.keys())


# ---------------------------------------------------------------------------
# Config value references — a step's config can reference another step's
# output with the string "${steps.<step_id>.output.<dotted.path>}", resolved
# right before that step executes.
# ---------------------------------------------------------------------------

def _get_path(data: Any, path: str) -> Any:
    node = data
    for part in path.split("."):
        if isinstance(node, dict):
            node = node.get(part)
        elif isinstance(node, list):
            try:
                node = node[int(part)]
            except (ValueError, IndexError):
                return None
        else:
            return None
    return node


def _resolve_config_refs(value: Any, context: dict) -> Any:
    if isinstance(value, str) and value.startswith("${") and value.endswith("}"):
        path = value[2:-1].strip()
        return _get_path(context, path)
    if isinstance(value, dict):
        return {k: _resolve_config_refs(v, context) for k, v in value.items()}
    if isinstance(value, list):
        return [_resolve_config_refs(v, context) for v in value]
    return value


_OPERATORS: dict[str, Callable[[Any, Any], bool]] = {
    ">=": lambda a, b: a is not None and a >= b,
    ">": lambda a, b: a is not None and a > b,
    "<=": lambda a, b: a is not None and a <= b,
    "<": lambda a, b: a is not None and a < b,
    "==": lambda a, b: a == b,
    "!=": lambda a, b: a != b,
    "contains": lambda a, b: isinstance(a, (list, str, dict)) and b in a,
    "not_empty": lambda a, b: bool(a),
    "empty": lambda a, b: not bool(a),
}


def evaluate_condition(condition: dict | None, context: dict) -> bool:
    """A condition is {"field": "steps.<id>.output.<path>", "operator": ...,
    "value": ...}. `field` is resolved against the run's context dict (same
    dotted-path resolver as config refs). Missing/malformed conditions are
    treated as satisfied so a workflow without conditions always runs every
    step."""
    if not condition:
        return True
    field = condition.get("field")
    operator = condition.get("operator", "==")
    if field is None or operator not in _OPERATORS:
        return True
    actual = _get_path(context, field)
    return _OPERATORS[operator](actual, condition.get("value"))


# ---------------------------------------------------------------------------
# Execution engine
# ---------------------------------------------------------------------------

def _log_workflow_event(db: Session, workflow: Workflow, run: WorkflowRun, event: str, details: dict | None = None) -> None:
    db.add(AuditLog(
        organization_id=workflow.organization_id, action=f"workflow.{event}",
        entity_type="workflow_run", entity_id=run.id,
        details={"workflow_id": workflow.id, "workflow_name": workflow.name, **(details or {})},
    ))


async def _run_step_handler(handler: Callable, db: Session, repo: Repository, config: dict, context: dict) -> dict:
    if asyncio.iscoroutinefunction(handler):
        return await handler(db, repo, config, context)
    return handler(db, repo, config, context)


async def execute_run(run_id: str) -> None:
    """Executes one WorkflowRun to completion (or failure/cancellation).
    Opens its own DB session — must never share a session with the request
    that scheduled it, since this runs as a detached background task."""
    db = SessionLocal()
    try:
        run = db.query(WorkflowRun).filter(WorkflowRun.id == run_id).first()
        if not run:
            return
        workflow = db.query(Workflow).filter(Workflow.id == run.workflow_id).first()
        if not workflow:
            run.status = "failed"
            run.error = "Parent workflow no longer exists."
            run.completed_at = datetime.utcnow()
            db.commit()
            return
        repo = db.query(Repository).filter(Repository.id == run.repository_id).first()
        if not repo:
            run.status = "failed"
            run.error = "Repository no longer exists."
            run.completed_at = datetime.utcnow()
            db.commit()
            return

        run.status = "running"
        run.started_at = datetime.utcnow()
        _log_workflow_event(db, workflow, run, "started", {"trigger_type": run.trigger_type})
        db.add(run)
        db.commit()

        # "initiator_user_id" is server-set from the run record, never from user-editable config.
        context: dict[str, Any] = {"trigger": run.trigger_context or {}, "steps": {},
                                   "initiator_user_id": run.triggered_by_user_id}
        run_failed = False  # only set when a failed step's on_failure == "stop" (the default);
        # a step with on_failure == "continue" still records status="failed" on that
        # WorkflowStepRun, but does not fail the overall WorkflowRun.
        requires_attention = False

        ordered_steps = order_workflow_steps(workflow.steps or [])
        for sequence, step_def in enumerate(ordered_steps):
            db.refresh(run)
            if run.cancel_requested:
                run.status = "cancelled"
                run.completed_at = datetime.utcnow()
                _log_workflow_event(db, workflow, run, "cancelled", {"stopped_before_step": step_def.get("id")})
                db.commit()
                return

            step_id = step_def.get("id") or f"step-{sequence}"
            step_type = step_def.get("type")
            name = step_def.get("name") or step_type or step_id
            handler = STEP_HANDLERS.get(step_type)

            step_row = WorkflowStepRun(
                run_id=run.id, step_id=step_id, step_type=step_type or "unknown", name=name,
                sequence=sequence, status="pending",
            )
            db.add(step_row)
            db.flush()

            if handler is None:
                step_row.status = "failed"
                step_row.error = f"Unknown step type: {step_type!r}. Valid types: {STEP_TYPES}"
                step_row.completed_at = datetime.utcnow()
                db.commit()
                if step_def.get("on_failure", "stop") != "continue":
                    run_failed = True
                    break
                continue

            dependencies = step_def.get("depends_on") or []
            unmet = [dep for dep in dependencies if context.get("steps", {}).get(dep, {}).get("status") != "completed"]
            if unmet:
                step_row.status = "skipped"
                step_row.error = "Dependencies did not complete: " + ", ".join(unmet)
                step_row.started_at = datetime.utcnow()
                step_row.completed_at = datetime.utcnow()
                db.commit()
                context["steps"][step_id] = {"status": "skipped", "output": {}, "error": step_row.error}
                continue

            if not evaluate_condition(step_def.get("condition"), context):
                step_row.status = "skipped"
                step_row.started_at = datetime.utcnow()
                step_row.completed_at = datetime.utcnow()
                db.commit()
                context["steps"][step_id] = {"status": "skipped", "output": {}}
                continue

            raw_config = step_def.get("config") or {}
            try:
                resolved_config = _resolve_config_refs(raw_config, context)
            except Exception as exc:  # noqa: BLE001
                resolved_config = raw_config
                logger.warning("workflow %s step %s: failed to resolve config refs: %s", workflow.id, step_id, exc)

            step_row.input = resolved_config
            step_row.status = "running"
            step_row.started_at = datetime.utcnow()
            db.commit()

            max_attempts = max(1, int(step_def.get("max_attempts", 1) or 1))
            retry_delay = max(0, int(step_def.get("retry_delay_seconds", 0) or 0))

            attempt = 0
            last_error: str | None = None
            output: dict | None = None
            while attempt < max_attempts:
                attempt += 1
                step_row.attempts = attempt
                try:
                    output = await asyncio.wait_for(
                        _run_step_handler(handler, db, repo, resolved_config, context), timeout=300,
                    )
                    last_error = None
                    break
                except Exception as exc:  # noqa: BLE001 - one step's failure must not crash the engine
                    if isinstance(exc, StepConfigError):
                        last_error = f"Step configuration error: {exc}"
                    else:
                        last_error = f"Step execution failed ({type(exc).__name__}); see server logs for request correlation."
                    logger.warning("workflow %s step %s attempt %s/%s failed (%s)",
                                   workflow.id, step_id, attempt, max_attempts, type(exc).__name__)
                    if attempt < max_attempts and retry_delay:
                        await asyncio.sleep(retry_delay)

            step_row.completed_at = datetime.utcnow()
            if last_error is not None:
                step_row.status = "failed"
                step_row.error = last_error
                context["steps"][step_id] = {"status": "failed", "output": {}, "error": last_error}
                db.commit()
                if step_def.get("on_failure", "stop") != "continue":
                    run_failed = True
                    break
            else:
                step_row.status = "completed"
                step_row.output = output or {}
                context["steps"][step_id] = {"status": "completed", "output": output or {}}
                if isinstance(output, dict) and (
                    output.get("requires_attention")
                    or (output.get("risk") or {}).get("severity") in ("high", "critical")
                    or output.get("finding_count", 0) and step_type == "security_analysis"
                ):
                    requires_attention = True
                db.commit()

        db.refresh(run)
        if run.status == "cancelled":
            return
        run.completed_at = datetime.utcnow()
        run.status = "failed" if run_failed else "completed"
        db.add(run)
        _log_workflow_event(db, workflow, run, run.status, {"requires_attention": requires_attention})
        if requires_attention and not run_failed:
            _log_workflow_event(db, workflow, run, "requires_attention")
        db.commit()
    except Exception as exc:  # noqa: BLE001 - the engine itself must never crash the process
        logger.exception("workflow_engine.execute_run crashed for run %s", run_id)
        try:
            run = db.query(WorkflowRun).filter(WorkflowRun.id == run_id).first()
            if run and run.status not in TERMINAL_RUN_STATUSES:
                run.status = "failed"
                run.error = f"Workflow engine failed ({type(exc).__name__}); see server logs for diagnostics."
                run.completed_at = datetime.utcnow()
                db.commit()
        except Exception:  # noqa: BLE001
            db.rollback()
    finally:
        db.close()


def _schedule_execution(run_id: str) -> None:
    """Schedule locally in development; production leaves the durable run
    pending for the separately supervised database-polling worker.  A
    request-scoped asyncio task is not a durable queue and must not be used
    as the production execution guarantee."""
    from app.config import settings
    if settings.environment.lower() == "production":
        logger.info("workflow run %s queued for the production worker", run_id)
        return
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        asyncio.run(execute_run(run_id))
    else:
        asyncio.create_task(execute_run(run_id))


def start_run(db: Session, workflow: Workflow, *, trigger_type: str, trigger_context: dict | None = None,
              user_id: str | None = None) -> WorkflowRun:
    """Creates a pending WorkflowRun row and schedules its execution as a
    detached asyncio task. Returns immediately with the run in "pending"/
    "running" state — callers must not assume the run is finished."""
    run = WorkflowRun(
        workflow_id=workflow.id, repository_id=workflow.repository_id, organization_id=workflow.organization_id,
        triggered_by_user_id=user_id, trigger_type=trigger_type, trigger_context=trigger_context or {},
        status="pending",
    )
    db.add(run)
    workflow.last_triggered_at = datetime.utcnow()
    db.add(workflow)
    db.commit()
    db.refresh(run)

    _schedule_execution(run.id)
    return run


def order_workflow_steps(steps: list[dict]) -> list[dict]:
    """Stable topological ordering for validated workflow dependency edges."""
    emitted: set[str] = set()
    ordered: list[dict] = []
    while len(ordered) < len(steps):
        ready = [step for step in steps if step.get("id") not in emitted
                 and all(dep in emitted for dep in (step.get("depends_on") or []))]
        if not ready:
            raise ValueError("Workflow dependency graph contains a cycle or unknown dependency.")
        for step in ready:
            emitted.add(step.get("id"))
            ordered.append(step)
    return ordered


_AGENT_TOOL_CONFIG_KEYS = {"plugin_id", "tool_name", "input", "approval_id", "runtime_approval_id"}
_PLUGIN_ID_RE = re.compile(r"^[a-z][a-z0-9-]{2,63}$")
_TOOL_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


def _validate_agent_tool_step(i: int, step: dict) -> list[str]:
    """Save-time validation of an agent_tool step. Execution-time validation
    (registration, verification, package/tool binding, approval) still happens in the gateway."""
    from app.services.agent_tool_gateway import canonical_input
    label = f"Step {i} ({step.get('id', '?')})"
    cfg = step.get("config")
    if not isinstance(cfg, dict):
        return [f"{label}: agent_tool requires a config object"]
    errs: list[str] = []
    unknown = sorted(set(cfg) - _AGENT_TOOL_CONFIG_KEYS)
    if unknown:
        errs.append(f"{label}: unsupported agent_tool config keys {unknown}")
    if not isinstance(cfg.get("plugin_id"), str) or not _PLUGIN_ID_RE.match(cfg["plugin_id"]):
        errs.append(f"{label}: agent_tool plugin_id is missing or malformed")
    if not isinstance(cfg.get("tool_name"), str) or not _TOOL_NAME_RE.match(cfg["tool_name"]):
        errs.append(f"{label}: agent_tool tool_name is missing or malformed")
    tool_input = cfg.get("input", {})
    if not isinstance(tool_input, dict):
        errs.append(f"{label}: agent_tool input must be an object")
    else:
        try:
            canonical_input(tool_input)  # enforces finite numbers and the 8 KB limit
        except Exception:
            errs.append(f"{label}: agent_tool input is not canonicalisable or exceeds 8 KB")
    for key in ("approval_id", "runtime_approval_id"):
        if key in cfg and (not isinstance(cfg[key], str) or not 1 <= len(cfg[key]) <= 64):
            errs.append(f"{label}: {key} must be a string of at most 64 characters")
    return errs


def validate_workflow_definition(steps: list[dict], trigger_type: str, trigger_config: dict | None) -> list[str]:
    """Returns a list of human-readable validation errors (empty = valid).
    Used both by the explicit "validate before execution" endpoint and by
    create/update so an invalid workflow can never be saved active."""
    errors: list[str] = []
    if trigger_type not in VALID_TRIGGER_TYPES:
        errors.append(f"Unknown trigger_type {trigger_type!r}. Valid: {sorted(VALID_TRIGGER_TYPES)}")
    if trigger_type == "scheduled":
        interval = (trigger_config or {}).get("interval_minutes")
        if not isinstance(interval, int) or interval < 1:
            errors.append("scheduled trigger requires trigger_config.interval_minutes >= 1")
    if trigger_type in ("incident_risk", "health_score"):
        cfg = trigger_config or {}
        if cfg.get("operator") not in _OPERATORS:
            errors.append(f"{trigger_type} trigger requires a valid trigger_config.operator")
        if not isinstance(cfg.get("value"), (int, float)):
            errors.append(f"{trigger_type} trigger requires a numeric trigger_config.value")

    if not steps:
        errors.append("Workflow must have at least one step.")
    if len(steps) > 50:
        errors.append("Workflow cannot contain more than 50 steps.")
    seen_ids: set[str] = set()
    for i, step in enumerate(steps or []):
        step_id = step.get("id")
        if not step_id:
            errors.append(f"Step {i}: missing 'id'")
        elif step_id in seen_ids:
            errors.append(f"Step {i}: duplicate id {step_id!r}")
        else:
            seen_ids.add(step_id)
        if step.get("type") not in STEP_HANDLERS:
            errors.append(f"Step {i} ({step.get('id', '?')}): unknown type {step.get('type')!r}. Valid: {STEP_TYPES}")
        max_attempts = step.get("max_attempts", 1)
        retry_delay = step.get("retry_delay_seconds", 0)
        if not isinstance(max_attempts, int) or not 1 <= max_attempts <= 3:
            errors.append(f"Step {i} ({step.get('id', '?')}): max_attempts must be between 1 and 3")
        if not isinstance(retry_delay, int) or not 0 <= retry_delay <= 60:
            errors.append(f"Step {i} ({step.get('id', '?')}): retry_delay_seconds must be between 0 and 60")
        on_failure = step.get("on_failure", "stop")
        if on_failure not in ("stop", "continue"):
            errors.append(f"Step {i} ({step.get('id', '?')}): on_failure must be 'stop' or 'continue'")
        dependencies = step.get("depends_on") or []
        if not isinstance(dependencies, list) or any(not isinstance(dep, str) for dep in dependencies):
            errors.append(f"Step {i} ({step.get('id', '?')}): depends_on must be a list of step IDs")
        elif step_id in dependencies:
            errors.append(f"Step {i} ({step.get('id', '?')}): a step cannot depend on itself")
        condition = step.get("condition")
        if condition is not None:
            if not isinstance(condition, dict) or "field" not in condition or "operator" not in condition:
                errors.append(f"Step {i} ({step.get('id', '?')}): condition must have 'field' and 'operator'")
            elif condition.get("operator") not in _OPERATORS:
                errors.append(f"Step {i} ({step.get('id', '?')}): unknown condition operator {condition.get('operator')!r}")
    for i, step in enumerate(steps or []):
        if step.get("type") == "agent_tool":
            errors.extend(_validate_agent_tool_step(i, step))
    known_ids = {step.get("id") for step in steps or [] if step.get("id")}
    for i, step in enumerate(steps or []):
        dependencies = step.get("depends_on") or []
        if isinstance(dependencies, list):
            for dep in dependencies:
                if dep not in known_ids:
                    errors.append(f"Step {i} ({step.get('id', '?')}): unknown dependency {dep!r}")
    if not errors:
        try:
            order_workflow_steps(steps or [])
        except ValueError:
            errors.append("Workflow dependencies must form an acyclic directed graph.")
    return errors


# ---------------------------------------------------------------------------
# Trigger dispatch — called from other routers/services when a real event
# happens (repository sync, commit history sync), and from the scheduler
# loop below for scheduled/metric-based triggers. Never fabricates a
# trigger firing: only actually-configured, matching workflows run.
# ---------------------------------------------------------------------------

def fire_event_triggers(db: Session, repo: Repository, trigger_type: str, trigger_context: dict | None = None) -> list[WorkflowRun]:
    """Starts a run for every active workflow on `repo` whose trigger_type
    matches (repository_sync / commit). Failures starting one workflow must
    never break the caller (repo sync, commit sync) — caught and logged."""
    workflows = db.query(Workflow).filter(
        Workflow.repository_id == repo.id, Workflow.is_active.is_(True), Workflow.trigger_type == trigger_type,
    ).all()
    started = []
    for wf in workflows:
        try:
            started.append(start_run(db, wf, trigger_type=trigger_type, trigger_context=trigger_context))
        except Exception:  # noqa: BLE001
            logger.exception("failed to start workflow %s on trigger %s", wf.id, trigger_type)
    return started


def _cooldown_ok(workflow: Workflow, cooldown_minutes: int) -> bool:
    if not workflow.last_triggered_at:
        return True
    return datetime.utcnow() - workflow.last_triggered_at >= timedelta(minutes=cooldown_minutes)


def check_due_schedules(db: Session) -> list[WorkflowRun]:
    """Scheduled trigger: runs every workflow whose schedule_next_run_at
    has passed, then advances next_run_at by its configured interval."""
    now = datetime.utcnow()
    due = db.query(Workflow).filter(
        Workflow.is_active.is_(True), Workflow.trigger_type == "scheduled",
        Workflow.schedule_enabled.is_(True), Workflow.schedule_next_run_at.isnot(None),
        Workflow.schedule_next_run_at <= now,
    ).all()
    started = []
    for wf in due:
        interval = (wf.trigger_config or {}).get("interval_minutes", 60)
        wf.schedule_last_run_at = now
        wf.schedule_next_run_at = now + timedelta(minutes=interval)
        try:
            run = start_run(db, wf, trigger_type="scheduled")
            wf.schedule_last_run_status = "started"
            started.append(run)
        except Exception as exc:  # noqa: BLE001
            wf.schedule_last_run_status = "failed_to_start"
            logger.exception("failed to start scheduled workflow %s", wf.id)
        db.add(wf)
    if due:
        db.commit()
    return started


def check_metric_triggers(db: Session) -> list[WorkflowRun]:
    """incident_risk / health_score triggers: periodically evaluates the
    configured metric for each active workflow's repository and starts a
    run when the threshold condition is met and the cooldown has elapsed."""
    workflows = db.query(Workflow).filter(
        Workflow.is_active.is_(True), Workflow.trigger_type.in_(["incident_risk", "health_score"]),
    ).all()
    started = []
    for wf in workflows:
        cfg = wf.trigger_config or {}
        operator = cfg.get("operator")
        threshold = cfg.get("value")
        cooldown = int(cfg.get("cooldown_minutes", 60))
        if operator not in _OPERATORS or threshold is None or not _cooldown_ok(wf, cooldown):
            continue
        repo = db.query(Repository).filter(Repository.id == wf.repository_id).first()
        if not repo:
            continue
        try:
            if wf.trigger_type == "incident_risk":
                metric_value = incident_prediction.repository_risk_score(db, repo.id)["score"]
            else:
                metrics = repository_health.code_metrics(db, repo.id)
                metric_value = repository_health.quality_score(db, repo.id, metrics=metrics)["score"]
        except Exception:  # noqa: BLE001
            logger.exception("failed to evaluate %s metric for workflow %s", wf.trigger_type, wf.id)
            continue
        if _OPERATORS[operator](metric_value, threshold):
            try:
                started.append(start_run(
                    db, wf, trigger_type=wf.trigger_type,
                    trigger_context={"metric_value": metric_value, "operator": operator, "threshold": threshold},
                ))
            except Exception:  # noqa: BLE001
                logger.exception("failed to start metric-triggered workflow %s", wf.id)
    return started


async def scheduler_loop(interval_seconds: int = 60) -> None:
    """In-process periodic checker, started once from the app's lifespan
    (see app/main.py). This is the project's own asyncio event loop being
    reused for scheduling — deliberately not a new external scheduler
    process/service, per the spec's "do not introduce an external
    scheduler unless genuinely required".

    Guarded by SCHEDULER_LOCK_KEY (a PostgreSQL advisory lock) so that if
    this process is ever horizontally scaled — multiple replicas, or a
    rolling deploy briefly running old and new pods together — only one
    instance actually processes due schedules/metric triggers per tick;
    every other instance's pg_try_advisory_lock call returns false
    immediately (non-blocking) and that instance simply skips the tick,
    which is not an error. Mirrors infrastructure/sync.py's sync_loop.
    """
    while True:
        try:
            db = SessionLocal()
            try:
                if try_acquire_scheduler_lock(db):
                    try:
                        check_due_schedules(db)
                        check_metric_triggers(db)
                    finally:
                        release_scheduler_lock(db)
                # else: another worker already holds the lock this cycle — skip, not an error.
            finally:
                db.close()
        except Exception:  # noqa: BLE001
            logger.exception("workflow scheduler_loop iteration failed")
        await asyncio.sleep(interval_seconds)
