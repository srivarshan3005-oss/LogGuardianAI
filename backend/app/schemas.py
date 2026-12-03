from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict


class LoginRequest(BaseModel):
    username: str
    password: str


class RegisterRequest(BaseModel):
    username: str
    email: str
    password: str


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    username: str
    email: str
    role: str
    display_name: str = ""
    avatar_data: Optional[str] = None


class UpdateProfileRequest(BaseModel):
    display_name: Optional[str] = None
    email: Optional[str] = None


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str


class ForgotPasswordRequest(BaseModel):
    email: str


class ResetPasswordRequest(BaseModel):
    token: str
    new_password: str


class AvatarUploadRequest(BaseModel):
    avatar_data: str  # data: URL, e.g. "data:image/png;base64,...."


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    role: str = "user"


class RefreshRequest(BaseModel):
    refresh_token: str


class LogUploadRequest(BaseModel):
    text: str


class LogEntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    timestamp: datetime
    level: str
    service: str
    module: str
    message: str
    raw: str


class IncidentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    title: str
    service: str
    module: str
    severity: str
    count: int
    score: float
    first_seen: datetime
    last_seen: datetime
    sample_raw: str
    status: str


class AnalysisOut(BaseModel):
    root_cause: str
    severity: str
    business_impact: str
    affected_services: list[str]
    fix: str
    code_suggestion: str
    prevention: str
    recovery_steps: list[str]
    eta: str
    confidence: int
    source: str
    # --- Phase 1: full AIResponse contract fields (additive, all optional
    # with safe defaults so any existing caller of this schema is unaffected) ---
    what_happened: str = ""
    why_it_happened: str = ""
    technical_impact: str = ""
    alternative_fixes: list[str] = []
    evidence: list[dict] = []
    reasoning_summary: str = ""
    assumptions: list[str] = []
    limitations: list[str] = []
    related_incidents: list[str] = []
    related_documentation: list[str] = []
    difficulty_level: str = "moderate"
    estimated_fix_time: str = ""
    provider: str = "heuristic"


class RunbookOut(BaseModel):
    steps: list[str]
    source: str
    provider: str = "heuristic"


class ChatRequest(BaseModel):
    message: str


class ChatResponse(BaseModel):
    reply: str
    source: str
    provider: str = "heuristic"


class AIGovernanceSettingsOut(BaseModel):
    allow_external_ai: Optional[bool] = None
    allowed_providers: Optional[list[str]] = None
    consent_given_at: Optional[str] = None
    consent_given_by: Optional[str] = None
    has_consent: bool  # whether consent has ever been explicitly recorded for this org
    effective_external_ai_allowed: bool  # the resolved value actually in effect


class AIGovernanceSettingsUpdate(BaseModel):
    allow_external_ai: Optional[bool] = None
    allowed_providers: Optional[list[str]] = None
    give_consent: bool = False
    reset_to_default: bool = False  # explicitly clears allow_external_ai/allowed_providers back to "use app default"


class AuditLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    action: str
    entity_type: Optional[str] = None
    entity_id: Optional[str] = None
    actor_user_id: Optional[str] = None
    details: dict
    created_at: datetime


class ProviderStatusOut(BaseModel):
    name: str
    configured: bool


# --- System health (GET /api/health/system) ---

class ServiceStatusOut(BaseModel):
    name: str
    status: str
    latency_ms: Optional[float] = None
    detail: Optional[str] = None


class SystemHealthOut(BaseModel):
    cpu_pct: float
    memory_pct: float
    memory_used_mb: float
    memory_total_mb: float
    disk_pct: float
    disk_used_gb: float
    disk_total_gb: float
    uptime_seconds: int
    api_latency_ms: Optional[float] = None
    db_latency_ms: Optional[float] = None
    db_status: str
    services: list[ServiceStatusOut]


# --- Bring Your Own AI API Key (per-user, see app/services/user_ai_settings.py) ---

class UserAISettingOut(BaseModel):
    configured: bool
    provider: Optional[str] = None
    masked_key: Optional[str] = None  # never the real key — see user_ai_settings._mask


class UserAISettingUpdate(BaseModel):
    provider: str
    api_key: str


# --- Phase 2: Code Intelligence ---

class RepositoryConnectRequest(BaseModel):
    owner: str
    name: str
    branch: Optional[str] = None  # defaults to the repo's actual default branch if omitted


class RepositoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    provider: str
    owner: str
    name: str
    default_branch: str
    description: str
    language: str
    connected_at: datetime
    last_synced_at: Optional[datetime] = None
    last_sync_status: str
    last_sync_error: str
    file_count: int


class CodeFileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    path: str
    language: str
    size_bytes: int
    sha: str
    indexed_at: datetime


class CodeFileContentOut(CodeFileOut):
    content: Optional[str] = None


class CodeSearchResultOut(BaseModel):
    file_id: str
    repository_id: str
    path: str
    language: str
    line_number: int
    line_text: str
    match_context: list[str] = []


class SymbolOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    file_id: str
    repository_id: str
    name: str
    kind: str
    line_number: int
    signature: str
    file_path: Optional[str] = None


class RepositoryStatsOut(BaseModel):
    repository_id: str
    file_count: int
    total_lines: int
    total_size_bytes: int
    language_breakdown: dict[str, int]   # language -> file count
    symbol_count: int
    largest_files: list[dict]   # [{path, lines_of_code}]


class ReferenceResultOut(BaseModel):
    file_id: str
    repository_id: str
    path: str
    language: str
    line_number: int
    line_text: str
    is_declaration: bool = False


class DependencyEdgeOut(BaseModel):
    from_path: str
    to_path: Optional[str] = None
    import_raw: str
    resolved: bool


class DependencyGraphNodeOut(BaseModel):
    id: str
    path: str
    language: str


class DependencyGraphEdgeOut(BaseModel):
    source: str   # file_id
    target: str   # file_id (only present when resolved)
    resolved: bool
    import_raw: str


class DependencyGraphOut(BaseModel):
    repository_id: str
    nodes: list[DependencyGraphNodeOut]
    edges: list[DependencyGraphEdgeOut]
    unresolved_count: int


class CallGraphNodeOut(BaseModel):
    id: str
    name: str
    kind: str
    file_path: str


class CallGraphEdgeOut(BaseModel):
    source: str   # caller symbol id
    target: str   # callee symbol id
    callee_name: str
    line_number: int


class CallGraphOut(BaseModel):
    repository_id: str
    nodes: list[CallGraphNodeOut]
    edges: list[CallGraphEdgeOut]


class FileCommitOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    sha: str
    author_name: str
    author_email: str
    message: str
    committed_at: Optional[datetime] = None


class CommitHotspotOut(BaseModel):
    path: str
    commit_count: int
    last_modified: Optional[datetime] = None


class RecentChangeOut(BaseModel):
    path: str
    sha: str
    author_name: str
    message: str
    committed_at: Optional[datetime] = None


class ContributorStatOut(BaseModel):
    author_name: str
    author_email: str
    commit_count: int
    files_touched: int
    last_commit_at: Optional[datetime] = None


class CommitAnalysisOut(BaseModel):
    repository_id: str
    hotspots: list[CommitHotspotOut]
    recent_changes: list[RecentChangeOut]
    contributors: list[ContributorStatOut]


class SemanticSearchResultOut(BaseModel):
    file_id: str
    repository_id: str
    path: str
    language: str
    score: float
    snippet: str


class ExplainCodeRequest(BaseModel):
    code: str
    language: Optional[str] = ""


class ExplainCodeOut(BaseModel):
    line_count: int
    constructs_detected: list[dict]
    explanation: str


class FileSummaryOut(BaseModel):
    file_id: str
    path: str
    language: str
    lines_of_code: int
    symbol_count: int
    symbol_breakdown: dict
    import_count: int
    incoming_dependents: int
    outgoing_dependencies: int
    documentation: str
    summary: str


class SymbolSummaryOut(BaseModel):
    symbol_id: str
    name: str
    kind: str
    signature: str
    file_path: str
    line_number: int
    documentation: str
    summary: str
    caller_count: int
    callee_count: int


class RelatedFileOut(BaseModel):
    file_id: str
    path: str
    language: str
    relationship: str


class ImpactedFileOut(BaseModel):
    file_id: str
    path: str
    language: str
    hops: int


class NavigateResultOut(BaseModel):
    intent: str
    target: str
    results: list[dict]
    note: Optional[str] = None


class ContextGraphNodeOut(BaseModel):
    id: str
    type: str
    label: str
    language: Optional[str] = None
    kind: Optional[str] = None
    file_path: Optional[str] = None
    commit_count: Optional[int] = None
    hops: Optional[int] = None


class ContextGraphEdgeOut(BaseModel):
    source: str
    target: str
    type: str


class ContextGraphOverviewOut(BaseModel):
    repository_id: str
    nodes: list[ContextGraphNodeOut]
    edges: list[ContextGraphEdgeOut]
    file_count: int
    symbol_count: int
    truncated: bool


class ContextGraphNeighborsOut(BaseModel):
    node: Optional[ContextGraphNodeOut] = None
    neighbors: list[ContextGraphNodeOut]


class ContextGraphPathOut(BaseModel):
    path: list[ContextGraphNodeOut]
    found: bool


class DependencyChainEntryOut(BaseModel):
    file_id: str
    path: str
    depth: int


class DependencyChainOut(BaseModel):
    file_id: str
    chain: list[DependencyChainEntryOut]
    max_depth_reached: bool


class ImpactGraphNodeOut(BaseModel):
    file_id: str
    path: str
    depth: int


class ImpactGraphEdgeOut(BaseModel):
    source: str
    target: str


class ImpactGraphOut(BaseModel):
    file_id: str
    nodes: list[ImpactGraphNodeOut]
    edges: list[ImpactGraphEdgeOut]
    max_depth_reached: bool


# ---------------------------------------------------------------------------
# Repository Health Dashboard (Phase 2 cont.) — all derived at query time
# from tables Phase 2 already builds; no new tables/columns.
# ---------------------------------------------------------------------------

class CodeMetricsOut(BaseModel):
    file_count: int
    total_lines: int
    total_size_bytes: int
    symbol_count: int
    language_breakdown: dict[str, int]
    average_file_size_bytes: float
    average_lines_per_file: float
    average_symbols_per_file: float
    large_file_count: int
    large_file_threshold: int


class LargeFileOut(BaseModel):
    file_id: str
    path: str
    language: str
    lines_of_code: int
    size_bytes: int


class ComplexFileOut(BaseModel):
    file_id: str
    path: str
    language: str
    lines_of_code: int
    complexity_score: int


class ConnectedFileOut(BaseModel):
    path: str
    in_degree: int
    out_degree: int
    total_degree: int


class DependencyDensityOut(BaseModel):
    file_count: int
    resolved_edge_count: int
    unresolved_edge_count: int
    average_dependencies_per_file: float
    density_ratio: float
    most_connected_files: list[ConnectedFileOut]


class CircularDependencyOut(BaseModel):
    length: int
    files: list[str]


class DuplicateSymbolLocationOut(BaseModel):
    symbol_id: str
    file_path: str
    line_number: int


class DuplicateSymbolOut(BaseModel):
    name: str
    kind: str
    occurrence_count: int
    locations: list[DuplicateSymbolLocationOut]


class UnusedSymbolOut(BaseModel):
    symbol_id: str
    name: str
    kind: str
    file_path: str
    line_number: int


class RiskHotspotOut(BaseModel):
    file_id: str
    path: str
    language: str
    complexity_score: int
    commit_count: int
    dependents: int
    risk_score: float


class HotspotSectionOut(BaseModel):
    hotspots: list[RiskHotspotOut]
    commit_data_available: bool


class QualityFactorOut(BaseModel):
    factor: str
    detail: str
    points: float


class QualityScoreOut(BaseModel):
    score: float
    grade: str
    factors: list[QualityFactorOut]
    note: Optional[str] = None


class HealthRecommendationOut(BaseModel):
    severity: str
    title: str
    description: str
    related_paths: list[str]


class RepositoryHealthOut(BaseModel):
    repository_id: str
    metrics: CodeMetricsOut
    largest_files: list[LargeFileOut]
    most_complex_files: list[ComplexFileOut]
    dependency_density: DependencyDensityOut
    circular_dependencies: list[CircularDependencyOut]
    duplicate_symbols: list[DuplicateSymbolOut]
    unused_symbols: list[UnusedSymbolOut]
    dead_symbols: list[UnusedSymbolOut]
    hotspots: HotspotSectionOut
    quality_score: QualityScoreOut
    recommendations: list[HealthRecommendationOut]


# ---------------------------------------------------------------------------
# AI Incident Prediction Engine (Phase 2 cont.) — heuristic failure-risk
# prediction built entirely on top of Repository Health / commit history
# signals. See app/services/incident_prediction.py for the full disclosure
# of what each score/trend is and isn't.
# ---------------------------------------------------------------------------

class RiskFactorOut(BaseModel):
    factor: str
    detail: str
    points: float


class FileRiskOut(BaseModel):
    file_id: str
    path: str
    language: str
    risk_score: float
    failure_probability: float
    severity: str
    confidence: int
    complexity_score: int
    commit_count: int
    dependents: int
    bugfix_commit_ratio: float
    churn_trend: str
    factors: list[RiskFactorOut]


class ModuleRiskOut(BaseModel):
    module: str
    file_count: int
    average_risk_score: float
    severity: str
    total_commits: int
    highest_risk_file: str
    highest_risk_score: float


class RepositoryRiskOut(BaseModel):
    score: float
    severity: str
    factors: list[RiskFactorOut]
    note: Optional[str] = None
    disclaimer: str


class PredictedIncidentOut(BaseModel):
    file_id: str
    path: str
    language: str
    risk_score: float
    failure_probability: float
    severity: str
    confidence: int
    predicted_window: str
    root_cause_factors: list[RiskFactorOut]
    recommended_actions: list[str]


class HotspotPredictionOut(BaseModel):
    file_id: str
    path: str
    language: str
    complexity_score: int
    commit_count: int
    dependents: int
    risk_score: float
    trend: str
    recent_commit_count: int
    prior_commit_count: int


class HotspotPredictionSectionOut(BaseModel):
    hotspots: list[HotspotPredictionOut]
    commit_data_available: bool


class DependencyRiskOut(BaseModel):
    file_id: str
    path: str
    dependents: int
    risk_score: float
    dependency_risk_score: float


class TrendPointOut(BaseModel):
    period_start: datetime
    commit_count: int
    bugfix_commit_count: int


class PredictionTrendsOut(BaseModel):
    commit_activity: list[TrendPointOut]
    commit_data_available: bool
    contributor_trend: list[ContributorStatOut]
    accelerating_files: list[HotspotPredictionOut]


class SecurityFindingOut(BaseModel):
    file_id: str
    path: str
    pattern: str
    description: str
    line_number: int


class PredictionRecommendationOut(BaseModel):
    category: str
    severity: str
    title: str
    description: str
    related_paths: list[str]


class PredictionDashboardOut(BaseModel):
    repository_id: str
    repository_risk: RepositoryRiskOut
    file_risks: list[FileRiskOut]
    module_risks: list[ModuleRiskOut]
    predicted_incidents: list[PredictedIncidentOut]
    hotspot_predictions: HotspotPredictionSectionOut
    dependency_risks: list[DependencyRiskOut]
    trends: PredictionTrendsOut
    security_findings: list[SecurityFindingOut]
    recommendations: list[PredictionRecommendationOut]
    disclaimer: str


# ---------------------------------------------------------------------------
# Repository Diff Engine (Phase 2 cont.) — compares any two refs (branch,
# tag, or commit SHA) via the GitHub compare API plus content-level diffing
# built on the same extractors sync already uses.
# ---------------------------------------------------------------------------

class BranchOut(BaseModel):
    name: str
    sha: str


class CommitRefOut(BaseModel):
    sha: str
    message: str
    author_name: str
    committed_at: str


class DiffFileOut(BaseModel):
    path: str
    previous_path: Optional[str] = None
    status: str
    additions: int
    deletions: int
    changes: int
    patch: Optional[str] = None


class DiffMetricsOut(BaseModel):
    files_changed: int
    files_added: int
    files_removed: int
    files_modified: int
    files_renamed: int
    total_additions: int
    total_deletions: int
    net_line_change: int


class SymbolDiffEntryOut(BaseModel):
    name: str
    kind: str
    change: str  # added | removed | modified
    before_signature: Optional[str] = None
    after_signature: Optional[str] = None
    before_line: Optional[int] = None
    after_line: Optional[int] = None


class DependencyDiffOut(BaseModel):
    added: list[str]
    removed: list[str]


class CallDiffOut(BaseModel):
    added: list[str]
    removed: list[str]


class FileDiffDetailOut(BaseModel):
    path: str
    previous_path: Optional[str] = None
    language: str
    status: str
    patch: Optional[str] = None
    base_content: Optional[str] = None
    head_content: Optional[str] = None
    symbol_diff: list[SymbolDiffEntryOut]
    dependency_diff: DependencyDiffOut
    call_diff: CallDiffOut
    semantic_similarity: Optional[float] = None
    significant_semantic_change: bool


class ApiImpactItemOut(BaseModel):
    path: str
    name: str
    kind: str
    change: str
    note: str


class DiffAiSummaryOut(BaseModel):
    summary: str
    highlights: list[str]
    risk_level: str


class RepositoryDiffOut(BaseModel):
    repository_id: str
    base: str
    head: str
    status: str
    ahead_by: int
    behind_by: int
    total_commits: int
    metrics: DiffMetricsOut
    status_breakdown: dict[str, int]
    files: list[DiffFileOut]
    file_diffs: list[FileDiffDetailOut]
    api_impact: list[ApiImpactItemOut]
    ai_summary: DiffAiSummaryOut
    truncated: bool


# ---------------------------------------------------------------------------
# AI Repository Assistant (Phase 2 cont.) — Q&A, architecture/code
# understanding, intelligent suggestions, navigation, the context builder,
# and the multi-turn conversation API.
# ---------------------------------------------------------------------------

class AssistantAskRequest(BaseModel):
    question: str
    path: Optional[str] = None   # optional: focus the answer on one indexed file


class AssistantCitedFileOut(BaseModel):
    file_id: str
    path: str
    language: str = ""


class AssistantCitedSymbolOut(BaseModel):
    symbol_id: str
    name: str
    kind: str = ""
    file_path: str = ""
    line_number: int = 0


class AssistantAskResponseOut(BaseModel):
    answer: str
    cited_files: list[AssistantCitedFileOut]
    cited_symbols: list[AssistantCitedSymbolOut]
    confidence: int
    source: str
    provider: str = "heuristic"


class AssistantContextOut(BaseModel):
    repository_id: str
    question: str = ""
    path: Optional[str] = None
    semantic_hits: list[dict] = []
    focused_file: Optional[dict] = None
    focused_symbols: list[dict] = []
    related_files: list[dict] = []
    impacted_files: list[dict] = []
    metrics: dict = {}
    hotspots: list[dict] = []


class ArchitectureModuleOut(BaseModel):
    name: str
    file_count: int
    total_lines: int
    languages: dict[str, int]
    depends_on: list[str]
    depended_on_by: list[str]
    entrypoint: bool


class ArchitectureEntrypointOut(BaseModel):
    path: str
    language: str = ""


class ArchitectureFlowOut(BaseModel):
    entrypoint: str
    sequence: list[str]


class ArchitectureOut(BaseModel):
    repository_id: str
    modules: list[ArchitectureModuleOut]
    entrypoints: list[ArchitectureEntrypointOut]
    flow: list[ArchitectureFlowOut]
    summary: str


class SuggestionItemOut(BaseModel):
    category: str   # related_files | impacted_files | refactoring | missing_tests | performance | security | documentation
    severity: str   # info | low | medium | high
    title: str
    description: str
    related_paths: list[str] = []


class AssistantSuggestionsOut(BaseModel):
    repository_id: str
    path: Optional[str] = None
    suggestions: list[SuggestionItemOut]


class AssistantMessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    role: str
    content: str
    citations: list[dict] = []
    provider: str = "heuristic"
    confidence: int = 0
    created_at: datetime


class AssistantConversationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    repository_id: str
    title: str = ""
    created_at: datetime
    updated_at: datetime
    message_count: int = 0


class AssistantConversationDetailOut(AssistantConversationOut):
    messages: list[AssistantMessageOut] = []


class AssistantConversationCreateRequest(BaseModel):
    title: Optional[str] = None


class AssistantConversationMessageRequest(BaseModel):
    message: str
    path: Optional[str] = None


class KnowledgeBaseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    title: str
    service: str
    severity: str
    root_cause: str
    fix: str
    recovery_steps: list[str]
    eta: str
    confidence: int
    tags: list[str]
    resolved_at: datetime


class SimilarIncidentOut(KnowledgeBaseOut):
    score: int


class DashboardStats(BaseModel):
    total_logs: int
    critical: int
    warnings: int
    errors: int
    incidents: int
    resolved: int
    pending: int
    ai_confidence: int
    system_health: int
    crash_probability: int


class CommsRequest(BaseModel):
    channel: str  # email | slack | teams | discord | github | jira
    enhance: bool = False


# ---------------------------------------------------------------------------
# AI Multi-Agent Framework (Phase 2 cont.) — Planner Agent, specialist
# agents (Repository/Code Analysis/Security/Performance/Incident), Agent
# Coordinator, stateless requests, multi-turn sessions, and the Multi-Agent
# Dashboard.
# ---------------------------------------------------------------------------

class AgentPlanStepOut(BaseModel):
    agent: str
    subtask: str
    order: int


class AgentTaskExecutionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    agent_name: str
    subtask: str
    sequence: int
    status: str
    reasoning_summary: str = ""
    output: dict = {}
    error: Optional[str] = None
    started_at: datetime
    completed_at: Optional[datetime] = None


class AgentAskRequest(BaseModel):
    message: str
    path: Optional[str] = None
    force_agents: Optional[list[str]] = None   # explicit agent names, skips Planner keyword routing


class AgentRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    repository_id: str
    session_id: Optional[str] = None
    request_text: str
    plan: list[AgentPlanStepOut] = []
    agents_used: list[str] = []
    status: str
    answer: str = ""
    confidence: int = 0
    created_at: datetime
    completed_at: Optional[datetime] = None


class AgentRunDetailOut(AgentRunOut):
    tasks: list[AgentTaskExecutionOut] = []


class AgentSessionMessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    role: str
    content: str
    run_id: Optional[str] = None
    created_at: datetime


class AgentSessionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    repository_id: str
    title: str = ""
    created_at: datetime
    updated_at: datetime
    message_count: int = 0


class AgentSessionDetailOut(AgentSessionOut):
    messages: list[AgentSessionMessageOut] = []


class AgentSessionCreateRequest(BaseModel):
    title: Optional[str] = None


class AgentSessionMessageRequest(BaseModel):
    message: str
    path: Optional[str] = None
    force_agents: Optional[list[str]] = None


class AgentDashboardTaskStatusOut(BaseModel):
    agent_name: str
    completed: int
    failed: int
    average_confidence: float


class AgentDashboardRunSummaryOut(BaseModel):
    id: str
    request_text: str
    status: str
    agents_used: list[str]
    confidence: int
    created_at: datetime
    completed_at: Optional[datetime] = None


class AgentDashboardOut(BaseModel):
    repository_id: str
    active_agents: list[str]
    total_runs: int
    task_status: list[AgentDashboardTaskStatusOut]
    execution_timeline: list[AgentDashboardRunSummaryOut]
    recent_runs: list[AgentDashboardRunSummaryOut]


# --- Workflow Automation Engine -----------------------------------------------

class WorkflowStepDefinition(BaseModel):
    id: str
    type: str
    name: Optional[str] = None
    config: dict = {}
    condition: Optional[dict] = None
    depends_on: list[str] = []
    on_failure: str = "stop"          # "stop" | "continue"
    max_attempts: int = 1
    retry_delay_seconds: int = 0


class WorkflowCreateRequest(BaseModel):
    repository_id: str
    name: str
    description: Optional[str] = ""
    steps: list[WorkflowStepDefinition] = []
    trigger_type: str = "manual"
    trigger_config: dict = {}
    is_active: bool = True
    schedule_enabled: bool = False


class WorkflowUpdateRequest(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    steps: Optional[list[WorkflowStepDefinition]] = None
    trigger_type: Optional[str] = None
    trigger_config: Optional[dict] = None
    is_active: Optional[bool] = None
    schedule_enabled: Optional[bool] = None


class WorkflowOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    repository_id: str
    name: str
    description: str = ""
    is_active: bool
    steps: list[dict] = []
    trigger_type: str
    trigger_config: dict = {}
    schedule_enabled: bool = False
    schedule_next_run_at: Optional[datetime] = None
    schedule_last_run_at: Optional[datetime] = None
    schedule_last_run_status: Optional[str] = None
    last_triggered_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime


class WorkflowValidationResult(BaseModel):
    valid: bool
    errors: list[str] = []


class WorkflowStepRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    step_id: str
    step_type: str
    name: str = ""
    sequence: int
    status: str
    attempts: int = 0
    input: dict = {}
    output: dict = {}
    error: Optional[str] = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None


class WorkflowRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    workflow_id: str
    repository_id: str
    trigger_type: str
    trigger_context: dict = {}
    status: str
    error: Optional[str] = None
    cancel_requested: bool = False
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    created_at: datetime


class WorkflowRunDetailOut(WorkflowRunOut):
    steps: list[WorkflowStepRunOut] = []


class WorkflowRunRequest(BaseModel):
    trigger_context: Optional[dict] = None


class WorkflowDashboardSummaryOut(BaseModel):
    total_workflows: int
    active_workflows: int
    inactive_workflows: int
    running_runs: int
    failed_runs_24h: int
    success_rate_pct: float
    recent_runs: list[WorkflowRunOut] = []
    failed_workflows: list[WorkflowRunOut] = []
    running_workflows: list[WorkflowRunOut] = []


class WorkflowNotificationOut(BaseModel):
    id: str
    action: str
    entity_id: Optional[str] = None
    details: dict = {}
    created_at: datetime


# ---------------------------------------------------------------------------
# Collaboration Workspace
# ---------------------------------------------------------------------------

class WorkspaceMemberOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    user_id: str
    username: str = ""
    role: str
    joined_at: datetime


class WorkspaceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name: str
    description: str = ""
    repository_id: Optional[str] = None
    owner_user_id: str
    my_role: str = ""
    member_count: int = 0
    created_at: datetime
    updated_at: datetime


class WorkspaceDetailOut(WorkspaceOut):
    members: list[WorkspaceMemberOut] = []


class WorkspaceCreateRequest(BaseModel):
    name: str
    description: str = ""
    repository_id: Optional[str] = None


class WorkspaceUpdateRequest(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    repository_id: Optional[str] = None


class WorkspaceMemberAddRequest(BaseModel):
    username: str
    role: str = "member"


class WorkspaceMemberRoleUpdateRequest(BaseModel):
    role: str


class DiscussionReplyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    discussion_id: str
    author_id: str
    author_username: str = ""
    body: str
    is_deleted: bool = False
    created_at: datetime
    edited_at: Optional[datetime] = None


class DiscussionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    workspace_id: str
    repository_id: Optional[str] = None
    title: str
    body: str = ""
    file_path: Optional[str] = None
    symbol_id: Optional[str] = None
    created_by: str
    created_by_username: str = ""
    status: str
    reply_count: int = 0
    created_at: datetime
    updated_at: datetime


class DiscussionDetailOut(DiscussionOut):
    replies: list[DiscussionReplyOut] = []


class DiscussionCreateRequest(BaseModel):
    title: str
    body: str = ""
    file_path: Optional[str] = None
    symbol_id: Optional[str] = None


class DiscussionReplyCreateRequest(BaseModel):
    body: str


class DiscussionReplyUpdateRequest(BaseModel):
    body: str


class ReviewCommentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    review_id: str
    author_id: str
    author_username: str = ""
    body: str
    file_path: Optional[str] = None
    symbol_id: Optional[str] = None
    line_number: Optional[int] = None
    resolved: bool = False
    created_at: datetime
    updated_at: datetime


class ReviewOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    workspace_id: str
    repository_id: str
    title: str
    description: str = ""
    base_ref: str
    head_ref: str
    status: str
    created_by: str
    reviewer_id: Optional[str] = None
    comment_count: int = 0
    created_at: datetime
    updated_at: datetime


class ReviewDetailOut(ReviewOut):
    comments: list[ReviewCommentOut] = []


class ReviewCreateRequest(BaseModel):
    title: str
    description: str = ""
    base_ref: str
    head_ref: str
    reviewer_id: Optional[str] = None


class ReviewUpdateRequest(BaseModel):
    status: Optional[str] = None
    reviewer_id: Optional[str] = None
    title: Optional[str] = None
    description: Optional[str] = None


class ReviewCommentCreateRequest(BaseModel):
    body: str
    file_path: Optional[str] = None
    symbol_id: Optional[str] = None
    line_number: Optional[int] = None


class WorkspaceActivityOut(BaseModel):
    id: str
    action: str
    entity_type: Optional[str] = None
    entity_id: Optional[str] = None
    actor_user_id: Optional[str] = None
    details: dict = {}
    created_at: datetime


class WorkspaceNotificationOut(WorkspaceActivityOut):
    pass


class SharedAIAnalysisRequest(BaseModel):
    kind: str  # assistant | multi_agent | health | context_graph | semantic_search | incident_prediction
    question: Optional[str] = None
    path: Optional[str] = None
    query: Optional[str] = None


class SharedAIAnalysisOut(BaseModel):
    kind: str
    repository_id: str
    result: dict
    activity_id: Optional[str] = None


class WorkspaceDashboardOut(BaseModel):
    workspace: WorkspaceOut
    members: list[WorkspaceMemberOut] = []
    recent_activity: list[WorkspaceActivityOut] = []
    open_discussions: list[DiscussionOut] = []
    open_reviews: list[ReviewOut] = []
    recent_ai_activity: list[WorkspaceActivityOut] = []
    repository_health: Optional[dict] = None
    incident_predictions: Optional[dict] = None
    notifications: list[WorkspaceNotificationOut] = []
