import uuid
from datetime import datetime

from sqlalchemy import Column, String, Integer, DateTime, Float, ForeignKey, Text, Boolean, Index, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship

from app.database import Base


def gen_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


# ---------------------------------------------------------------------------
# Phase 1 foundation: organizations, audit log
# ---------------------------------------------------------------------------

class Organization(Base):
    """
    Multi-tenant skeleton (Amendment 1/2). Every org-scoped table below gets an
    `organization_id`. Full enforcement (RBAC, cross-org isolation middleware,
    org-management UI) is Phase 4 work — Phase 1 only ensures the schema is
    already shaped correctly so Phase 4 does not have to retrofit it.
    """
    __tablename__ = "organizations"

    id = Column(String, primary_key=True, default=lambda: gen_id("ORG"))
    slug = Column(String, unique=True, index=True, nullable=False)
    name = Column(String, nullable=False)
    # AI Data Governance Layer settings (Amendment 4), stored per-org:
    # {"allow_external_ai": bool, "allowed_providers": [str], "consent_given_at": iso-str|None,
    #  "consent_given_by": user_id|None}
    ai_settings = Column(JSONB, default=dict)
    created_at = Column(DateTime, default=datetime.utcnow)


class AuditLog(Base):
    """
    Append-only audit trail. Populated from Phase 1 onward for every AI
    request and every write action, plus security events (login attempts,
    registration, password changes, admin actions — see
    app/services/security_audit.py) and workspace/workflow activity.
    Exposed to org admins, scoped to their own organization, via
    GET /api/audit-log (see app/routers/audit.py).
    """
    __tablename__ = "audit_log"

    id = Column(String, primary_key=True, default=lambda: gen_id("AUD"))
    organization_id = Column(String, ForeignKey("organizations.id"), index=True, nullable=True)
    actor_user_id = Column(String, ForeignKey("users.id"), nullable=True)
    action = Column(String, index=True, nullable=False)   # e.g. "ai.request", "auth.login", "incident.rebuild"
    entity_type = Column(String, nullable=True)           # e.g. "incident", "ai_response"
    entity_id = Column(String, nullable=True)
    details = Column(JSONB, default=dict)                 # structured, action-specific metadata
    created_at = Column(DateTime, default=datetime.utcnow, index=True)


# ---------------------------------------------------------------------------
# Existing domain models — preserved, extended with organization_id and JSONB
# ---------------------------------------------------------------------------

class User(Base):
    __tablename__ = "users"

    id = Column(String, primary_key=True, default=lambda: gen_id("USR"))
    organization_id = Column(String, ForeignKey("organizations.id"), index=True, nullable=True)
    username = Column(String, unique=True, index=True, nullable=False)
    email = Column(String, unique=True, index=True, nullable=False)
    password_hash = Column(String, nullable=False)
    role = Column(String, default="user")  # "user" | "admin"
    display_name = Column(String, default="")
    avatar_data = Column(Text, nullable=True)  # data: URL (base64), small avatars only
    reset_token_hash = Column(String, nullable=True)
    reset_token_expires = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class LogEntry(Base):
    __tablename__ = "log_entries"

    id = Column(String, primary_key=True, default=lambda: gen_id("log"))
    organization_id = Column(String, ForeignKey("organizations.id"), index=True, nullable=True)
    timestamp = Column(DateTime, default=datetime.utcnow, index=True)
    level = Column(String, index=True)          # FATAL | CRITICAL | ERROR | WARNING | INFO
    service = Column(String, index=True)
    module = Column(String, default="")
    message = Column(Text)
    raw = Column(Text)
    incident_id = Column(String, ForeignKey("incidents.id", ondelete="SET NULL"), nullable=True)

    incident = relationship("Incident", back_populates="entries")


class Incident(Base):
    __tablename__ = "incidents"

    id = Column(String, primary_key=True, default=lambda: gen_id("INC"))
    organization_id = Column(String, ForeignKey("organizations.id"), index=True, nullable=True)
    title = Column(String)
    service = Column(String, index=True)
    module = Column(String, default="")
    severity = Column(String)                   # FATAL | CRITICAL | ERROR
    count = Column(Integer, default=0)
    score = Column(Float, default=0.0)
    first_seen = Column(DateTime)
    last_seen = Column(DateTime)
    sample_raw = Column(Text, default="")
    status = Column(String, default="open")      # open | resolved

    entries = relationship("LogEntry", back_populates="incident")


class AnalysisResult(Base):
    """
    Cached AI analysis for an incident, so repeat requests don't re-call the
    AI. Phase 1 extends this table (rather than replacing it) with the full
    AIResponse contract fields — every original column is preserved so any
    existing reader keeps working unmodified.
    """
    __tablename__ = "analysis_results"

    id = Column(String, primary_key=True, default=lambda: gen_id("ANL"))
    organization_id = Column(String, ForeignKey("organizations.id"), index=True, nullable=True)
    incident_id = Column(String, ForeignKey("incidents.id", ondelete="CASCADE"), index=True)

    # --- original fields (preserved) ---
    root_cause = Column(Text)
    severity = Column(String)
    business_impact = Column(Text)
    affected_services = Column(JSONB, default=list)   # was Text/json.dumps — now native JSONB
    fix = Column(Text)
    code_suggestion = Column(Text, default="")
    prevention = Column(Text)
    recovery_steps = Column(JSONB, default=list)      # was Text/json.dumps — now native JSONB
    eta = Column(String, default="")
    confidence = Column(Integer, default=80)
    source = Column(String, default="heuristic")     # "ai" | "heuristic"
    created_at = Column(DateTime, default=datetime.utcnow)

    # --- Phase 1: full AIResponse contract fields (additive) ---
    what_happened = Column(Text, default="")
    why_it_happened = Column(Text, default="")
    technical_impact = Column(Text, default="")
    alternative_fixes = Column(JSONB, default=list)
    evidence = Column(JSONB, default=list)  # [{kind, reference, excerpt}, ...] — denormalized from EvidenceLink
    reasoning_summary = Column(Text, default="")
    assumptions = Column(JSONB, default=list)
    limitations = Column(JSONB, default=list)
    related_incidents = Column(JSONB, default=list)
    related_documentation = Column(JSONB, default=list)
    difficulty_level = Column(String, default="moderate")
    estimated_fix_time = Column(String, default="")
    provider = Column(String, default="heuristic")   # which provider actually answered
    ai_response_id = Column(String, ForeignKey("ai_responses.id"), nullable=True)


class KnowledgeBaseEntry(Base):
    __tablename__ = "knowledge_base"

    id = Column(String, primary_key=True, default=lambda: gen_id("KB"))
    organization_id = Column(String, ForeignKey("organizations.id"), index=True, nullable=True)
    title = Column(String)
    service = Column(String, index=True)
    severity = Column(String)
    root_cause = Column(Text)
    fix = Column(Text)
    recovery_steps = Column(JSONB, default=list)
    eta = Column(String, default="")
    confidence = Column(Integer, default=80)
    tags = Column(JSONB, default=list)
    resolved_at = Column(DateTime, default=datetime.utcnow)


# ---------------------------------------------------------------------------
# Phase 1: AI Response Contract persistence (evidence, SLA, governance audit)
# ---------------------------------------------------------------------------

class AIResponseRecord(Base):
    """
    Persisted copy of every structured AI response the orchestrator produces
    — independent of which feature (analysis/chat/comms/runbook) triggered
    it. Incident analysis is persisted by routers/analysis.py directly (so
    it can link AnalysisResult.ai_response_id to the cached analysis row);
    runbook/chat/comms — which have no dedicated cache table of their own —
    are persisted directly by app/ai/orchestrator.py via
    app/ai/persistence.py's save_ai_response(). Every AI-touching task ends
    up with a row here either way.
    """
    __tablename__ = "ai_responses"

    id = Column(String, primary_key=True, default=lambda: gen_id("AIR"))
    organization_id = Column(String, ForeignKey("organizations.id"), index=True, nullable=True)
    user_id = Column(String, ForeignKey("users.id"), nullable=True)
    task = Column(String, index=True)             # "analyze_incident" | "runbook" | "chat" | "comms"
    entity_type = Column(String, nullable=True)   # "incident" | None
    entity_id = Column(String, nullable=True)
    provider = Column(String, default="heuristic")
    confidence_score = Column(Integer, default=0)
    response_json = Column(JSONB, default=dict)   # full AIResponseContract, serialized
    created_at = Column(DateTime, default=datetime.utcnow, index=True)

    evidence_links = relationship("EvidenceLink", back_populates="ai_response")


class EvidenceLink(Base):
    """One row per evidence citation attached to an AIResponseRecord."""
    __tablename__ = "evidence_links"

    id = Column(String, primary_key=True, default=lambda: gen_id("EVD"))
    ai_response_id = Column(String, ForeignKey("ai_responses.id"), index=True)
    kind = Column(String, default="other")   # "log" | "incident" | "knowledge_base" | "prior_analysis" | "other"
    reference = Column(String, default="")
    excerpt = Column(Text, default="")

    ai_response = relationship("AIResponseRecord", back_populates="evidence_links")


class ServiceSLA(Base):
    """Per-service business config powering the Cost-of-Downtime Translator."""
    __tablename__ = "service_sla"

    id = Column(String, primary_key=True, default=lambda: gen_id("SLA"))
    organization_id = Column(String, ForeignKey("organizations.id"), index=True, nullable=True)
    service = Column(String, index=True, nullable=False)
    revenue_per_minute = Column(Float, default=0.0)
    sla_tier = Column(String, default="standard")   # e.g. "critical" | "standard" | "internal"
    owner_team = Column(String, default="")


# ---------------------------------------------------------------------------
# Phase 2: Code Intelligence & Repository Understanding (read-only)
# ---------------------------------------------------------------------------

class Repository(Base):
    """
    A connected, read-only-indexed source repository. Public GitHub repos
    only in Phase 2 (no OAuth/write access) — see app/integrations/github.py.
    """
    __tablename__ = "repositories"

    id = Column(String, primary_key=True, default=lambda: gen_id("REPO"))
    organization_id = Column(String, ForeignKey("organizations.id"), index=True, nullable=True)
    provider = Column(String, default="github")   # only "github" supported in Phase 2
    owner = Column(String, nullable=False)
    name = Column(String, nullable=False)
    default_branch = Column(String, default="main")
    description = Column(Text, default="")
    language = Column(String, default="")
    connected_by = Column(String, ForeignKey("users.id"), nullable=True)
    connected_at = Column(DateTime, default=datetime.utcnow)
    last_synced_at = Column(DateTime, nullable=True)
    last_sync_status = Column(String, default="never_synced")  # never_synced | syncing | ok | error
    last_sync_error = Column(Text, default="")
    file_count = Column(Integer, default=0)

    files = relationship("CodeFile", back_populates="repository", cascade="all, delete-orphan")


class CodeFile(Base):
    """One indexed file's metadata + content within a connected repository."""
    __tablename__ = "code_files"

    id = Column(String, primary_key=True, default=lambda: gen_id("CF"))
    repository_id = Column(String, ForeignKey("repositories.id", ondelete="CASCADE"), index=True)
    path = Column(String, index=True, nullable=False)
    language = Column(String, default="")
    size_bytes = Column(Integer, default=0)
    lines_of_code = Column(Integer, default=0)
    sha = Column(String, default="")          # GitHub blob SHA — used to detect changed files on re-sync
    content = Column(Text, nullable=True)     # populated for text files under the size cap; None otherwise
    indexed_at = Column(DateTime, default=datetime.utcnow)

    repository = relationship("Repository", back_populates="files")
    symbols = relationship("Symbol", back_populates="file", cascade="all, delete-orphan")


class Symbol(Base):
    """
    A function/class/method declaration extracted from an indexed file via
    lightweight per-language regex patterns (see app/services/symbol_extractor.py).
    This is intentionally NOT a full AST parse — it's a pragmatic, fast,
    dependency-free extractor covering common declaration syntax across
    Python/JS/TS/Java/Go/Rust/Ruby. It will miss unusual formatting and
    doesn't resolve types/references — documented as a real, disclosed
    limitation rather than presented as a full language server.
    """
    __tablename__ = "symbols"

    id = Column(String, primary_key=True, default=lambda: gen_id("SYM"))
    file_id = Column(String, ForeignKey("code_files.id", ondelete="CASCADE"), index=True)
    repository_id = Column(String, ForeignKey("repositories.id", ondelete="CASCADE"), index=True)
    name = Column(String, index=True, nullable=False)
    kind = Column(String, default="function")   # "function" | "class" | "method"
    line_number = Column(Integer, default=0)
    signature = Column(String, default="")

    file = relationship("CodeFile", back_populates="symbols")


# ---------------------------------------------------------------------------
# Phase 2 (cont.): Repository Intelligence — dependency graph, call graph,
# commit history/analysis, semantic search embeddings. All additive; every
# table below cascades on repository delete via FK ondelete=CASCADE, same
# pattern as CodeFile/Symbol above.
# ---------------------------------------------------------------------------

class FileDependency(Base):
    """
    One row per import/include/using statement found in an indexed file.
    `to_file_id` is populated only when the import could be resolved to
    another indexed file in the same repository (see
    app/services/dependency_parser.py) — unresolved imports (third-party
    packages, unindexed paths) are still recorded with `resolved=False` so
    the dependency graph can show "this file imports X" even when X isn't
    one of ours.
    """
    __tablename__ = "file_dependencies"

    id = Column(String, primary_key=True, default=lambda: gen_id("DEP"))
    repository_id = Column(String, ForeignKey("repositories.id", ondelete="CASCADE"), index=True)
    from_file_id = Column(String, ForeignKey("code_files.id", ondelete="CASCADE"), index=True)
    to_file_id = Column(String, ForeignKey("code_files.id", ondelete="CASCADE"), nullable=True, index=True)
    from_path = Column(String, nullable=False)
    to_path = Column(String, nullable=True)     # resolved indexed path, or the raw unresolved target
    import_raw = Column(String, default="")     # the raw import/include/using text as written
    resolved = Column(Boolean, default=False)


class CallEdge(Base):
    """
    One row per detected function/method call from one indexed symbol to
    another. Only ever links to a symbol we actually extracted elsewhere in
    the repo (see app/services/call_graph_builder.py) — calls to
    stdlib/third-party code are never fabricated as edges.
    """
    __tablename__ = "call_edges"

    id = Column(String, primary_key=True, default=lambda: gen_id("CALL"))
    repository_id = Column(String, ForeignKey("repositories.id", ondelete="CASCADE"), index=True)
    caller_symbol_id = Column(String, ForeignKey("symbols.id", ondelete="CASCADE"), index=True)
    caller_name = Column(String, default="")
    callee_symbol_id = Column(String, ForeignKey("symbols.id", ondelete="CASCADE"), nullable=True, index=True)
    callee_name = Column(String, index=True, default="")
    file_id = Column(String, ForeignKey("code_files.id", ondelete="CASCADE"), index=True)
    line_number = Column(Integer, default=0)


class FileCommit(Base):
    """
    Cached commit history for one indexed file, fetched from GitHub's
    per-path commits endpoint (app/integrations/github.py::fetch_file_commits).
    Cached rather than fetched live on every request both to stay within
    GitHub's rate limits and to keep the Repository UI's history/hotspot
    views fast.
    """
    __tablename__ = "file_commits"

    id = Column(String, primary_key=True, default=lambda: gen_id("COM"))
    repository_id = Column(String, ForeignKey("repositories.id", ondelete="CASCADE"), index=True)
    path = Column(String, index=True, nullable=False)
    sha = Column(String, index=True, nullable=False)
    author_name = Column(String, default="")
    author_email = Column(String, default="")
    message = Column(Text, default="")
    committed_at = Column(DateTime, nullable=True)
    cached_at = Column(DateTime, default=datetime.utcnow)


class CodeEmbedding(Base):
    """
    Lightweight semantic-search index for one indexed file. There is no
    vector-database or external embedding-API dependency here (Phase 2 has
    neither) — `vector` is a sparse hashed bag-of-words representation
    (hashing trick, see app/services/semantic_search.py) good enough for
    "find files about X" style natural-language queries without requiring
    any additional infrastructure or API key. Documented as a pragmatic
    approximation of semantic search, not a transformer embedding.
    """
    __tablename__ = "code_embeddings"

    id = Column(String, primary_key=True, default=lambda: gen_id("EMB"))
    file_id = Column(String, ForeignKey("code_files.id", ondelete="CASCADE"))
    repository_id = Column(String, ForeignKey("repositories.id", ondelete="CASCADE"), index=True)
    vector = Column(JSONB, default=dict)   # {bucket_index_str: weight}
    norm = Column(Float, default=0.0)
    updated_at = Column(DateTime, default=datetime.utcnow)

    __table_args__ = (UniqueConstraint("file_id", name="uq_code_embeddings_file_id"),
                      Index("ix_code_embeddings_file_id", "file_id", unique=True))


# ---------------------------------------------------------------------------
# Phase 2 (cont.): AI Repository Assistant — multi-turn conversation storage.
# Every other Repository Intelligence feature above is stateless (computed
# at query time); the Assistant is the first one that needs durable state
# across turns, so it gets its own two tables rather than overloading
# AIResponseRecord (which models one-shot request/response pairs, not a
# threaded conversation). Cascades on repository delete, same pattern as
# every other Phase 2 table.
# ---------------------------------------------------------------------------

class AssistantConversation(Base):
    """One multi-turn AI Repository Assistant conversation, scoped to a
    single connected repository. Stateless single-shot Q&A (see
    app/routers/repository_assistant.py's /assistant/ask) never creates one
    of these — conversations exist only for the multi-turn history/"context
    memory" feature."""
    __tablename__ = "assistant_conversations"

    id = Column(String, primary_key=True, default=lambda: gen_id("CONV"))
    repository_id = Column(String, ForeignKey("repositories.id", ondelete="CASCADE"), index=True, nullable=False)
    organization_id = Column(String, ForeignKey("organizations.id"), index=True, nullable=True)
    user_id = Column(String, ForeignKey("users.id"), nullable=True)
    title = Column(String, default="")
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow)

    messages = relationship(
        "AssistantMessage", back_populates="conversation",
        cascade="all, delete-orphan", order_by="AssistantMessage.created_at",
    )


class AssistantMessage(Base):
    """One turn (user question or assistant reply) in an
    AssistantConversation. `citations` holds the files/symbols the assistant
    referenced when answering — always a real indexed file/symbol id, never
    a fabricated reference (same discipline as EvidenceLink elsewhere)."""
    __tablename__ = "assistant_messages"

    id = Column(String, primary_key=True, default=lambda: gen_id("MSG"))
    conversation_id = Column(String, ForeignKey("assistant_conversations.id", ondelete="CASCADE"), index=True, nullable=False)
    role = Column(String, nullable=False)   # "user" | "assistant"
    content = Column(Text, default="")
    citations = Column(JSONB, default=list)   # [{"type": "file"|"symbol", "path", "file_id"|"symbol_id", "name", "line_number"}]
    provider = Column(String, default="heuristic")
    confidence = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)

    conversation = relationship("AssistantConversation", back_populates="messages")


# ---------------------------------------------------------------------------
# AI Multi-Agent Framework (Phase 2 cont.) — a Planner Agent decomposes a
# request into subtasks, an Agent Coordinator routes each subtask to a
# specialist agent (Repository / Code Analysis / Security / Performance /
# Incident), and every run is persisted for the Multi-Agent Dashboard
# (active agents, execution timeline, task status, reasoning, outputs) and
# for multi-turn "Conversation Memory". No agent has its own SQL beyond
# these tables — every specialist reuses an existing Repository Intelligence
# service (repository_assistant, repository_health, incident_prediction,
# context_graph, semantic_search) rather than re-implementing analysis, the
# same discipline AssistantConversation/AssistantMessage above established.
# ---------------------------------------------------------------------------

class AgentSession(Base):
    """One multi-turn multi-agent conversation, scoped to a single
    connected repository. Mirrors AssistantConversation's shape so the
    frontend/API surface stays consistent; stateless single-shot requests
    (POST /agents/ask) never create one of these."""
    __tablename__ = "agent_sessions"

    id = Column(String, primary_key=True, default=lambda: gen_id("ASESS"))
    repository_id = Column(String, ForeignKey("repositories.id", ondelete="CASCADE"), index=True, nullable=False)
    organization_id = Column(String, ForeignKey("organizations.id"), index=True, nullable=True)
    user_id = Column(String, ForeignKey("users.id"), nullable=True)
    title = Column(String, default="")
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow)

    messages = relationship(
        "AgentSessionMessage", back_populates="session",
        cascade="all, delete-orphan", order_by="AgentSessionMessage.created_at",
    )
    runs = relationship(
        "AgentRun", back_populates="session", cascade="all, delete-orphan", order_by="AgentRun.created_at",
    )


class AgentSessionMessage(Base):
    """One turn (user request or coordinator reply) in an AgentSession.
    `run_id` links an assistant-role message back to the AgentRun that
    produced it, so a conversation turn can be expanded into its full
    execution timeline in the dashboard."""
    __tablename__ = "agent_session_messages"

    id = Column(String, primary_key=True, default=lambda: gen_id("AMSG"))
    session_id = Column(String, ForeignKey("agent_sessions.id", ondelete="CASCADE"), index=True, nullable=False)
    run_id = Column(String, ForeignKey("agent_runs.id", ondelete="SET NULL"), nullable=True)
    role = Column(String, nullable=False)   # "user" | "coordinator"
    content = Column(Text, default="")
    created_at = Column(DateTime, default=datetime.utcnow, index=True)

    session = relationship("AgentSession", back_populates="messages")


class AgentRun(Base):
    """One Agent Coordinator invocation: the Planner Agent's subtask plan,
    which specialist agents ran, and the merged final answer. `session_id`
    is nullable — the stateless fallback (POST /agents/ask) creates a run
    with no session, exactly like AssistantConversation's stateless /ask."""
    __tablename__ = "agent_runs"

    id = Column(String, primary_key=True, default=lambda: gen_id("ARUN"))
    repository_id = Column(String, ForeignKey("repositories.id", ondelete="CASCADE"), index=True, nullable=False)
    session_id = Column(String, ForeignKey("agent_sessions.id", ondelete="CASCADE"), index=True, nullable=True)
    organization_id = Column(String, ForeignKey("organizations.id"), index=True, nullable=True)
    user_id = Column(String, ForeignKey("users.id"), nullable=True)
    request_text = Column(Text, default="")
    plan = Column(JSONB, default=list)          # [{"agent", "subtask", "order"}], Planner Agent's output
    agents_used = Column(JSONB, default=list)   # deduplicated agent names actually executed
    status = Column(String, default="pending", index=True)  # pending | running | completed | failed
    answer = Column(Text, default="")
    confidence = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)
    completed_at = Column(DateTime, nullable=True)

    session = relationship("AgentSession", back_populates="runs")
    tasks = relationship(
        "AgentTaskExecution", back_populates="run", cascade="all, delete-orphan", order_by="AgentTaskExecution.sequence",
    )


class AgentTaskExecution(Base):
    """One specialist agent's execution within an AgentRun — the unit the
    Multi-Agent Dashboard's execution timeline and task-status view render.
    `reasoning_summary` is a short, always-present explanation of why the
    agent reached its output (never fabricated — derived from the same
    data the agent's `output` cites), independent of whether an external AI
    provider was used."""
    __tablename__ = "agent_task_executions"

    id = Column(String, primary_key=True, default=lambda: gen_id("ATASK"))
    run_id = Column(String, ForeignKey("agent_runs.id", ondelete="CASCADE"), index=True, nullable=False)
    agent_name = Column(String, nullable=False, index=True)  # planner | repository | code_analysis | security | performance | incident
    subtask = Column(Text, default="")
    sequence = Column(Integer, default=0)
    status = Column(String, default="pending", index=True)  # pending | running | completed | failed
    reasoning_summary = Column(Text, default="")
    output = Column(JSONB, default=dict)
    error = Column(Text, nullable=True)
    started_at = Column(DateTime, default=datetime.utcnow)
    completed_at = Column(DateTime, nullable=True)

    run = relationship("AgentRun", back_populates="tasks")


# ---------------------------------------------------------------------------
# Workflow Automation Engine — user-defined automations that chain existing
# Repository Intelligence services (repository health, incident prediction,
# semantic search, the Repository Assistant, the Multi-Agent Framework,
# etc.) into a sequential pipeline, triggered manually, on repository sync,
# on commit, on a schedule, or when a risk/health metric crosses a
# threshold. No step type re-implements analysis — every step handler in
# app/services/workflow_engine.py calls straight into an existing service
# function, the same "extend, don't duplicate" discipline the Multi-Agent
# Framework above established. Workflow lifecycle events (started/
# completed/failed/requires_attention) are recorded as AuditLog rows
# (action="workflow.<event>") rather than a bespoke notifications table,
# reusing the append-only audit trail that already exists for this purpose.
# ---------------------------------------------------------------------------

class Workflow(Base):
    """A saved, reusable automation definition. `steps` is JSONB rather
    than a normalized child table — same shape choice as AgentRun.plan
    above — because the Workflow Editor UI always saves/replaces a
    workflow's steps as one unit, never patches a single step in place."""
    __tablename__ = "workflows"

    id = Column(String, primary_key=True, default=lambda: gen_id("WF"))
    organization_id = Column(String, ForeignKey("organizations.id"), index=True, nullable=True)
    repository_id = Column(String, ForeignKey("repositories.id", ondelete="CASCADE"), index=True, nullable=False)
    created_by = Column(String, ForeignKey("users.id"), nullable=True)

    name = Column(String, nullable=False)
    description = Column(Text, default="")
    is_active = Column(Boolean, default=True, index=True)

    # [{"id", "type", "name", "config": {...}, "condition": {...}|None,
    #   "on_failure": "stop"|"continue", "max_attempts": int, "retry_delay_seconds": int}, ...]
    steps = Column(JSONB, default=list)

    # manual | repository_sync | commit | scheduled | incident_risk | health_score
    trigger_type = Column(String, default="manual", index=True)
    # scheduled: {"interval_minutes": int}
    # incident_risk / health_score: {"operator": ">="|">"|"<="|"<"|"==", "value": number, "cooldown_minutes": int}
    trigger_config = Column(JSONB, default=dict)

    schedule_enabled = Column(Boolean, default=False)
    schedule_next_run_at = Column(DateTime, nullable=True)
    schedule_last_run_at = Column(DateTime, nullable=True)
    schedule_last_run_status = Column(String, nullable=True)

    last_triggered_at = Column(DateTime, nullable=True)  # cooldown bookkeeping for metric-based triggers

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow)

    runs = relationship("WorkflowRun", back_populates="workflow", cascade="all, delete-orphan")


class WorkflowRun(Base):
    """One execution of a Workflow — the durable record the Workflow
    Dashboard, execution history, and cancellation endpoint operate on.
    Mirrors AgentRun's header/child-rows shape."""
    __tablename__ = "workflow_runs"

    id = Column(String, primary_key=True, default=lambda: gen_id("WFRUN"))
    workflow_id = Column(String, ForeignKey("workflows.id", ondelete="CASCADE"), index=True, nullable=False)
    repository_id = Column(String, ForeignKey("repositories.id", ondelete="CASCADE"), index=True, nullable=False)
    organization_id = Column(String, ForeignKey("organizations.id"), index=True, nullable=True)
    triggered_by_user_id = Column(String, ForeignKey("users.id"), nullable=True)

    trigger_type = Column(String, default="manual")
    trigger_context = Column(JSONB, default=dict)

    status = Column(String, default="pending", index=True)  # pending|running|completed|failed|cancelled
    error = Column(Text, nullable=True)
    cancel_requested = Column(Boolean, default=False)

    started_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)

    workflow = relationship("Workflow", back_populates="runs")
    steps = relationship(
        "WorkflowStepRun", back_populates="run", cascade="all, delete-orphan", order_by="WorkflowStepRun.sequence",
    )


class WorkflowStepRun(Base):
    """One step's execution within a WorkflowRun — including every retry
    attempt's final outcome (only the last attempt is persisted as a row;
    intermediate retry attempts are summarized in `error`/`output`)."""
    __tablename__ = "workflow_step_runs"

    id = Column(String, primary_key=True, default=lambda: gen_id("WFSTEP"))
    run_id = Column(String, ForeignKey("workflow_runs.id", ondelete="CASCADE"), index=True, nullable=False)
    step_id = Column(String, nullable=False)   # matches Workflow.steps[i]["id"]
    step_type = Column(String, nullable=False, index=True)
    name = Column(String, default="")
    sequence = Column(Integer, default=0)
    status = Column(String, default="pending", index=True)  # pending|running|completed|failed|skipped
    attempts = Column(Integer, default=0)
    input = Column(JSONB, default=dict)
    output = Column(JSONB, default=dict)
    error = Column(Text, nullable=True)
    started_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)

    run = relationship("WorkflowRun", back_populates="steps")


# ---------------------------------------------------------------------------
# Collaboration Workspace: workspaces, membership, discussions, reviews.
# Activity/notifications reuse the existing AuditLog table (see
# app/services/workspace_service.py) rather than a new table — same pattern
# already established by the Workflow Engine's notification feed.
# ---------------------------------------------------------------------------

WORKSPACE_ROLES = ("owner", "admin", "member", "viewer")


class Workspace(Base):
    __tablename__ = "workspaces"

    id = Column(String, primary_key=True, default=lambda: gen_id("WS"))
    organization_id = Column(String, ForeignKey("organizations.id"), index=True, nullable=True)
    name = Column(String, nullable=False)
    description = Column(Text, default="")
    repository_id = Column(String, ForeignKey("repositories.id", ondelete="SET NULL"), index=True, nullable=True)
    owner_user_id = Column(String, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    members = relationship("WorkspaceMember", back_populates="workspace", cascade="all, delete-orphan")
    discussions = relationship("Discussion", back_populates="workspace", cascade="all, delete-orphan")
    reviews = relationship("Review", back_populates="workspace", cascade="all, delete-orphan")


class WorkspaceMember(Base):
    __tablename__ = "workspace_members"

    id = Column(String, primary_key=True, default=lambda: gen_id("WSM"))
    workspace_id = Column(String, ForeignKey("workspaces.id", ondelete="CASCADE"), index=True, nullable=False)
    user_id = Column(String, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    role = Column(String, default="member", nullable=False)  # owner | admin | member | viewer
    joined_at = Column(DateTime, default=datetime.utcnow)

    workspace = relationship("Workspace", back_populates="members")

    __table_args__ = (
        UniqueConstraint("workspace_id", "user_id", name="uq_workspace_member"),
    )


class Discussion(Base):
    __tablename__ = "discussions"

    id = Column(String, primary_key=True, default=lambda: gen_id("DSC"))
    workspace_id = Column(String, ForeignKey("workspaces.id", ondelete="CASCADE"), index=True, nullable=False)
    repository_id = Column(String, ForeignKey("repositories.id", ondelete="SET NULL"), index=True, nullable=True)
    title = Column(String, nullable=False)
    body = Column(Text, default="")
    file_path = Column(String, nullable=True)       # mentioned file, if any
    symbol_id = Column(String, ForeignKey("symbols.id", ondelete="SET NULL"), nullable=True)  # mentioned symbol
    created_by = Column(String, ForeignKey("users.id"), nullable=False)
    status = Column(String, default="open", index=True)  # open | resolved
    created_at = Column(DateTime, default=datetime.utcnow, index=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    workspace = relationship("Workspace", back_populates="discussions")
    replies = relationship(
        "DiscussionReply", back_populates="discussion", cascade="all, delete-orphan",
        order_by="DiscussionReply.created_at",
    )


class DiscussionReply(Base):
    __tablename__ = "discussion_replies"

    id = Column(String, primary_key=True, default=lambda: gen_id("DSR"))
    discussion_id = Column(String, ForeignKey("discussions.id", ondelete="CASCADE"), index=True, nullable=False)
    author_id = Column(String, ForeignKey("users.id"), nullable=False)
    body = Column(Text, nullable=False)
    is_deleted = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)
    edited_at = Column(DateTime, nullable=True)

    discussion = relationship("Discussion", back_populates="replies")


class Review(Base):
    """Code review scoped to a workspace + repository. Diffing itself is
    delegated entirely to the existing Repository Diff Engine
    (app/services/repository_diff.py) — this table only stores the review's
    own metadata (which base/head it points at, status, participants)."""
    __tablename__ = "reviews"

    id = Column(String, primary_key=True, default=lambda: gen_id("REV"))
    workspace_id = Column(String, ForeignKey("workspaces.id", ondelete="CASCADE"), index=True, nullable=False)
    repository_id = Column(String, ForeignKey("repositories.id", ondelete="CASCADE"), index=True, nullable=False)
    title = Column(String, nullable=False)
    description = Column(Text, default="")
    base_ref = Column(String, nullable=False)
    head_ref = Column(String, nullable=False)
    status = Column(String, default="open", index=True)  # open | changes_requested | approved | merged | closed
    created_by = Column(String, ForeignKey("users.id"), nullable=False)
    reviewer_id = Column(String, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    workspace = relationship("Workspace", back_populates="reviews")
    comments = relationship(
        "ReviewComment", back_populates="review", cascade="all, delete-orphan",
        order_by="ReviewComment.created_at",
    )


class ReviewComment(Base):
    __tablename__ = "review_comments"

    id = Column(String, primary_key=True, default=lambda: gen_id("RVC"))
    review_id = Column(String, ForeignKey("reviews.id", ondelete="CASCADE"), index=True, nullable=False)
    author_id = Column(String, ForeignKey("users.id"), nullable=False)
    body = Column(Text, nullable=False)
    file_path = Column(String, nullable=True)
    symbol_id = Column(String, ForeignKey("symbols.id", ondelete="SET NULL"), nullable=True)
    line_number = Column(Integer, nullable=True)
    resolved = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    review = relationship("Review", back_populates="comments")


# ---------------------------------------------------------------------------
# Bring Your Own AI API Key: an optional, per-user personal AI provider key
# that overrides the server-managed key (settings.anthropic_api_key etc.)
# for that user's own AI-touching requests only. See
# app/services/user_ai_settings.py and app/services/encryption.py. One row
# per user (a user has exactly one personal key configured at a time,
# matching the single "provider"/"masked_key" shape the settings UI shows).
# ---------------------------------------------------------------------------

class InfrastructureConnection(Base):
    """
    Phase 5 — Infrastructure Intelligence. Org-scoped, read-only-by-design
    connection to an external infrastructure source (Docker daemon,
    Kubernetes cluster, or a CI/CD provider). Secrets (API tokens, kubeconfig
    contents, etc.) are Fernet-encrypted via app.services.encryption
    (the same service user_ai_settings.py already uses for BYOK provider
    keys) and are never serialized back out via the API — only
    `secret_configured` (bool) is exposed, never `encrypted_secret` itself.
    """
    __tablename__ = "infrastructure_connections"

    id = Column(String, primary_key=True, default=lambda: gen_id("INF"))
    organization_id = Column(String, ForeignKey("organizations.id"), index=True, nullable=False)
    name = Column(String, nullable=False)
    # docker | kubernetes | github_actions | gitlab_ci | jenkins
    connection_type = Column(String, nullable=False, index=True)
    # Non-secret configuration: e.g. {"base_url": "unix:///var/run/docker.sock"} for docker,
    # {"context": "...", "namespace": "..."} for kubernetes,
    # {"owner": "...", "repo": "..."} for github_actions,
    # {"base_url": "...", "project_id": "..."} for gitlab_ci,
    # {"base_url": "...", "job_names": [...]} for jenkins.
    config = Column(JSONB, default=dict)
    encrypted_secret = Column(Text, nullable=True)
    # connected | unavailable | invalid | disabled
    status = Column(String, default="unavailable", nullable=False)
    status_detail = Column(Text, nullable=True)
    enabled = Column(Boolean, default=True, nullable=False)
    last_checked_at = Column(DateTime, nullable=True)
    # Phase 6 — automatic background sync health tracking. `consecutive_failures`
    # resets to 0 on any successful check and drives connection-failure /
    # recovery notification transitions (see app.services.infrastructure.sync).
    # Never fabricated: only updated by an actual check_connection/collect call.
    consecutive_failures = Column(Integer, default=0, nullable=False)
    last_success_at = Column(DateTime, nullable=True)
    last_failure_at = Column(DateTime, nullable=True)
    created_by_user_id = Column(String, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        Index("ix_infra_connections_org_type", "organization_id", "connection_type"),
    )


class InfrastructureEvent(Base):
    """
    Phase 5 — normalized infrastructure event storage. Populated by the
    Docker/Kubernetes/CI-CD collectors (app.services.infrastructure.*) and
    read by the aggregator, the deployment timeline, and the Infrastructure
    Agent. Never fabricated: a collector that can't reach its source writes
    no rows at all rather than a synthetic one.
    """
    __tablename__ = "infrastructure_events"

    id = Column(String, primary_key=True, default=lambda: gen_id("IEV"))
    organization_id = Column(String, ForeignKey("organizations.id"), index=True, nullable=False)
    connection_id = Column(String, ForeignKey("infrastructure_connections.id", ondelete="SET NULL"), index=True, nullable=True)
    # docker | kubernetes | github_actions | gitlab_ci | jenkins
    source = Column(String, nullable=False, index=True)
    # deployment | build | test | rollback | container_restart | pod_restart |
    # scaling | health_change | cicd_failure | infrastructure_failure
    event_type = Column(String, nullable=False, index=True)
    severity = Column(String, default="info", nullable=False)  # info | warning | critical
    status = Column(String, nullable=True)  # success | failure | pending | running | unhealthy | ...
    repository_id = Column(String, ForeignKey("repositories.id", ondelete="SET NULL"), nullable=True, index=True)
    environment = Column(String, nullable=True)
    service = Column(String, nullable=True)
    resource = Column(String, nullable=True)   # container or pod name
    namespace = Column(String, nullable=True)  # k8s namespace, when applicable
    commit_sha = Column(String, nullable=True, index=True)
    branch = Column(String, nullable=True)
    message = Column(Text, nullable=True)
    event_metadata = Column(JSONB, default=dict)
    # Phase 6 — deterministic dedup key for automatic/polling-driven event
    # creation: `source:connection_id:event_type:resource:namespace`. Two
    # polls of an unchanged state must never both write a row; see
    # app.services.infrastructure.events.record_event_if_changed, which is
    # the only writer that sets this (manual/on-demand event creation still
    # leaves it null).
    fingerprint = Column(String, nullable=True, index=True)
    occurred_at = Column(DateTime, default=datetime.utcnow, index=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    __table_args__ = (
        Index("ix_infra_events_org_occurred", "organization_id", "occurred_at"),
        Index("ix_infra_events_org_type", "organization_id", "event_type"),
        Index("ix_infra_events_org_fingerprint", "organization_id", "fingerprint"),
    )


class UserAISetting(Base):
    __tablename__ = "user_ai_settings"

    id = Column(String, primary_key=True, default=lambda: gen_id("UAS"))
    user_id = Column(String, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    provider = Column(String, nullable=False)  # "claude" | "openai" | "gemini" — see SUPPORTED_PROVIDERS
    encrypted_api_key = Column(Text, nullable=False)  # never plaintext — see app/services/encryption.py
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (UniqueConstraint("user_id", name="uq_user_ai_settings_user_id"),
                      Index("ix_user_ai_settings_user_id", "user_id", unique=True))


# ---------------------------------------------------------------------------
# Milestone 1: Universal chat — folders, conversations, messages.
# Every row is owned by exactly one user (user_id) inside an organization;
# every query in app/services/chat_conversations.py filters on BOTH, which is
# what prevents cross-user access (a foreign id is indistinguishable from a
# missing one: 404). Separate from AssistantConversation, which is the
# repository-scoped assistant's history and is untouched.
# ---------------------------------------------------------------------------

class ChatFolder(Base):
    __tablename__ = "chat_folders"

    id = Column(String, primary_key=True, default=lambda: gen_id("FLD"))
    organization_id = Column(String, ForeignKey("organizations.id"), index=True, nullable=True)
    user_id = Column(String, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    name = Column(String(80), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    __table_args__ = (UniqueConstraint("user_id", "name", name="uq_chat_folders_user_name"),)


class ChatConversation(Base):
    __tablename__ = "chat_conversations"

    id = Column(String, primary_key=True, default=lambda: gen_id("CHAT"))
    organization_id = Column(String, ForeignKey("organizations.id"), index=True, nullable=True)
    user_id = Column(String, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    folder_id = Column(String, ForeignKey("chat_folders.id", ondelete="SET NULL"), index=True, nullable=True)
    title = Column(String(200), nullable=False, default="New conversation")
    title_is_custom = Column(Boolean, nullable=False, default=False)  # True once the user renamed it
    pinned = Column(Boolean, nullable=False, default=False)
    last_provider = Column(String, nullable=True)
    last_model = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, index=True)

    messages = relationship(
        "ChatConversationMessage", back_populates="conversation",
        cascade="all, delete-orphan", order_by="ChatConversationMessage.created_at",
    )

    __table_args__ = (Index("ix_chat_conversations_user_updated", "user_id", "updated_at"),)


class ChatConversationMessage(Base):
    """`status`: complete | stopped (user pressed Stop; partial text kept) | error
    (provider failed mid-stream; partial text kept). Token counts are what the
    provider REPORTED; NULL means the provider did not report them."""
    __tablename__ = "chat_conversation_messages"

    id = Column(String, primary_key=True, default=lambda: gen_id("CMSG"))
    conversation_id = Column(String, ForeignKey("chat_conversations.id", ondelete="CASCADE"), index=True, nullable=False)
    role = Column(String(16), nullable=False)  # "user" | "assistant"
    content = Column(Text, nullable=False, default="")
    status = Column(String(16), nullable=False, default="complete")
    provider = Column(String, nullable=True)
    model = Column(String, nullable=True)
    prompt_tokens = Column(Integer, nullable=True)
    completion_tokens = Column(Integer, nullable=True)
    error_kind = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)

    conversation = relationship("ChatConversation", back_populates="messages")
    attachments = relationship("ChatAttachment", back_populates="message")


class ChatAttachment(Base):
    """An uploaded file belonging to one conversation (and one user). The original
    bytes live on disk under settings.upload_dir/<storage_name> (a random name;
    the user-supplied filename is display-only metadata). `extracted_text` is what
    the model may be shown; it is UNTRUSTED content and is always delimited."""
    __tablename__ = "chat_attachments"

    id = Column(String, primary_key=True, default=lambda: gen_id("ATT"))
    organization_id = Column(String, ForeignKey("organizations.id"), index=True, nullable=True)
    user_id = Column(String, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    conversation_id = Column(String, ForeignKey("chat_conversations.id", ondelete="CASCADE"), index=True, nullable=False)
    message_id = Column(String, ForeignKey("chat_conversation_messages.id", ondelete="SET NULL"), index=True, nullable=True)
    filename = Column(String(255), nullable=False)
    kind = Column(String(16), nullable=False)          # pdf docx xlsx pptx csv text code zip image
    content_type = Column(String(100), nullable=False)
    size_bytes = Column(Integer, nullable=False)
    sha256 = Column(String(64), nullable=False)
    storage_name = Column(String(64), nullable=False)
    extracted_text = Column(Text, nullable=False, default="")
    text_chars = Column(Integer, nullable=False, default=0)
    page_count = Column(Integer, nullable=True)
    truncated = Column(Boolean, nullable=False, default=False)
    warnings = Column(JSONB, nullable=False, default=list)
    meta = Column(JSONB, nullable=False, default=dict)
    created_at = Column(DateTime, default=datetime.utcnow)

    message = relationship("ChatConversationMessage", back_populates="attachments")


class GeneratedFile(Base):
    """A generated artifact stored under a random server-side name and ownership-scoped."""
    __tablename__ = "generated_files"

    id = Column(String, primary_key=True, default=lambda: gen_id("GEN"))
    organization_id = Column(String, ForeignKey("organizations.id"), index=True, nullable=True)
    user_id = Column(String, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    conversation_id = Column(String, ForeignKey("chat_conversations.id", ondelete="CASCADE"), index=True, nullable=False)
    filename = Column(String(128), nullable=False)
    storage_name = Column(String(64), unique=True, nullable=False)
    content_type = Column(String(120), nullable=False)
    size_bytes = Column(Integer, nullable=False)
    purpose = Column(String(24), nullable=False, default="export")
    created_at = Column(DateTime, default=datetime.utcnow, index=True)


# ---------------------------------------------------------------------------
# Milestone 4: isolated coding projects, immutable versions and repair history
# ---------------------------------------------------------------------------
class CodingProject(Base):
    __tablename__ = "coding_projects"
    id = Column(String, primary_key=True, default=lambda: gen_id("PRJ"))
    organization_id = Column(String, ForeignKey("organizations.id"), index=True, nullable=False)
    owner_user_id = Column(String, ForeignKey("users.id"), index=True, nullable=False)
    name = Column(String(255), nullable=False)
    original_archive = Column(String(128), nullable=False)
    workspace_name = Column(String(128), nullable=False)
    current_version = Column(Integer, nullable=False, default=1)
    analysis = Column(JSONB, nullable=False, default=dict)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)


class CodingProjectVersion(Base):
    __tablename__ = "coding_project_versions"
    id = Column(String, primary_key=True, default=lambda: gen_id("PV"))
    project_id = Column(String, ForeignKey("coding_projects.id", ondelete="CASCADE"), index=True, nullable=False)
    version = Column(Integer, nullable=False)
    workspace_name = Column(String(128), nullable=False)
    manifest = Column(JSONB, nullable=False, default=dict)
    created_by = Column(String, ForeignKey("users.id"), nullable=False)
    reason = Column(String(255), nullable=False, default="import")
    created_at = Column(DateTime, default=datetime.utcnow)
    __table_args__ = (UniqueConstraint("project_id", "version", name="uq_coding_project_version"),)


class CodingCheckpoint(Base):
    __tablename__ = "coding_checkpoints"
    id = Column(String, primary_key=True, default=lambda: gen_id("CP"))
    project_id = Column(String, ForeignKey("coding_projects.id", ondelete="CASCADE"), index=True, nullable=False)
    version = Column(Integer, nullable=False)
    manifest = Column(JSONB, nullable=False, default=dict)
    repair_id = Column(String, nullable=True)
    test_results = Column(JSONB, nullable=False, default=dict)
    created_by = Column(String, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)


class CodingFinding(Base):
    __tablename__ = "coding_findings"
    id = Column(String, primary_key=True, default=lambda: gen_id("FND"))
    project_id = Column(String, ForeignKey("coding_projects.id", ondelete="CASCADE"), index=True, nullable=False)
    organization_id = Column(String, ForeignKey("organizations.id"), index=True, nullable=False)
    file_path = Column(String(1024), nullable=False, default="")
    line_number = Column(Integer, nullable=True)
    category = Column(String(32), nullable=False)
    severity = Column(String(16), nullable=False)
    description = Column(Text, nullable=False)
    root_cause = Column(Text, nullable=False, default="")
    evidence = Column(Text, nullable=False, default="")
    suggested_fix = Column(Text, nullable=False, default="")
    verification_status = Column(String(32), nullable=False, default="unverified")
    confirmed = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)


class CodingExecution(Base):
    __tablename__ = "coding_executions"
    id = Column(String, primary_key=True, default=lambda: gen_id("EXE"))
    project_id = Column(String, ForeignKey("coding_projects.id", ondelete="CASCADE"), index=True, nullable=False)
    organization_id = Column(String, ForeignKey("organizations.id"), index=True, nullable=False)
    version = Column(Integer, nullable=False)
    command_id = Column(String(64), nullable=False)
    ecosystem = Column(String(32), nullable=False)
    status = Column(String(24), nullable=False, default="pending")
    exit_code = Column(Integer, nullable=True)
    stdout = Column(Text, nullable=False, default="")
    stderr = Column(Text, nullable=False, default="")
    output_truncated = Column(Boolean, nullable=False, default=False)
    duration_ms = Column(Integer, nullable=True)
    sandbox_config = Column(JSONB, nullable=False, default=dict)
    started_at = Column(DateTime, default=datetime.utcnow)
    finished_at = Column(DateTime, nullable=True)


class CodingPatch(Base):
    __tablename__ = "coding_patches"
    id = Column(String, primary_key=True, default=lambda: gen_id("PAT"))
    project_id = Column(String, ForeignKey("coding_projects.id", ondelete="CASCADE"), index=True, nullable=False)
    organization_id = Column(String, ForeignKey("organizations.id"), index=True, nullable=False)
    base_version = Column(Integer, nullable=False)
    unified_diff = Column(Text, nullable=False)
    status = Column(String(24), nullable=False, default="proposed")
    validation = Column(JSONB, nullable=False, default=dict)
    approved_by = Column(String, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class CodingRepair(Base):
    __tablename__ = "coding_repairs"
    id = Column(String, primary_key=True, default=lambda: gen_id("RPR"))
    project_id = Column(String, ForeignKey("coding_projects.id", ondelete="CASCADE"), index=True, nullable=False)
    organization_id = Column(String, ForeignKey("organizations.id"), index=True, nullable=False)
    patch_id = Column(String, ForeignKey("coding_patches.id"), nullable=True)
    baseline_execution_id = Column(String, ForeignKey("coding_executions.id"), nullable=True)
    verification_execution_id = Column(String, ForeignKey("coding_executions.id"), nullable=True)
    status = Column(String(24), nullable=False, default="proposed")
    summary = Column(Text, nullable=False, default="")
    created_by = Column(String, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

# ---------------------------------------------------------------------------
# Milestone 5: conversation intelligence, opt-in memory and personal settings
# ---------------------------------------------------------------------------
class ConversationSummary(Base):
    __tablename__ = "conversation_summaries"
    id = Column(String, primary_key=True, default=lambda: gen_id("CSUM"))
    conversation_id = Column(String, ForeignKey("chat_conversations.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(String, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    organization_id = Column(String, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True, index=True)
    level = Column(Integer, nullable=False, default=1)
    through_message_id = Column(String, nullable=False)
    covered_count = Column(Integer, nullable=False, default=0)
    content = Column(Text, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    __table_args__ = (UniqueConstraint("conversation_id", "level", name="uq_conversation_summary_level"),)


class UserMemory(Base):
    __tablename__ = "user_memories"
    id = Column(String, primary_key=True, default=lambda: gen_id("MEM"))
    user_id = Column(String, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    organization_id = Column(String, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True, index=True)
    content = Column(String(1200), nullable=False)
    category = Column(String(32), nullable=False, default="preference")
    source_conversation_id = Column(String, ForeignKey("chat_conversations.id", ondelete="SET NULL"), nullable=True)
    expires_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class UserPreference(Base):
    __tablename__ = "user_preferences"
    id = Column(String, primary_key=True, default=lambda: gen_id("PREF"))
    user_id = Column(String, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True, index=True)
    organization_id = Column(String, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True, index=True)
    settings = Column(JSONB, nullable=False, default=dict)
    memory_enabled = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
