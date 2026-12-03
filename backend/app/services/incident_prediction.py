"""
AI Incident Prediction Engine (Phase 2 cont.). Predicts which parts of a
connected repository are most likely to contribute to a future incident,
using ONLY signals Phase 2 already computes or caches during sync — no new
tables, no external ML service, no fabricated data. Consistent with the
rest of Repository Intelligence: heuristic, deterministic, and disclosed —
every score comes with the itemized factors that produced it.

Data sources reused as-is (nothing rebuilt):
  - repository_health.risk_hotspots / quality_score / code_metrics / density
    for per-file complexity, dependents, and existing composite risk.
  - commit_history.commit_hotspots / contributor_stats for churn signals,
    and the cached FileCommit rows directly for time-bucketed trend series.
  - code_intelligence._CONSTRUCT_PATTERNS-derived complexity score (via
    repository_health._complexity_score) for per-file complexity.

What this module adds on top of those signals:
  - failure probability / severity classification per file, module, and
    repository (a disclosed re-weighting of existing signals, not a new
    complexity metric).
  - commit-message risk triage ("fix", "revert", "hotfix", ...) as a proxy
    for how often a file's history correlates with corrective changes —
    there is no incident-to-file linkage in this codebase (Incident rows
    key on log `service`, not on repository/file), so this bug-fix-commit
    ratio is the closest honestly-derivable proxy for "this file tends to
    need firefighting" and is documented as exactly that, not as a report
    of actual incidents.
  - time-bucketed trend series (commit activity, bug-fix-flagged commit
    activity) from FileCommit.committed_at — the only real timestamped
    history available. There is no stored history of quality/risk scores
    over time (they're computed fresh per request), so "trend" here means
    a trend in commit/churn activity, not a replayed score history.
  - a lexical security-pattern scan (same lexical, no-AST-parse trade-off
    documented throughout Phase 2) for a short list of high-signal risky
    constructs.
  - deterministic, factor-traceable recommendations, same style as
    repository_health.recommendations.

Every "prediction" below is a heuristic estimate over historical repository
signals, not a guarantee and not a claim of foreknowledge — this is stated
directly in each payload's `disclaimer` field so API consumers see it too.
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.models import CodeFile, FileCommit
from app.services import commit_history, repository_health

DISCLAIMER = (
    "Heuristic estimate derived from commit churn, code complexity, and dependency "
    "signals already indexed for this repository — not a guarantee, and not based on "
    "actual incident records (this app has no incident-to-repository linkage)."
)

# --- Commit-message risk triage ---------------------------------------------

_BUGFIX_RE = re.compile(r"\b(fix|fixes|fixed|bug|bugfix|hotfix|patch|broken|crash|fail|failure|regression)\b", re.IGNORECASE)
_REVERT_RE = re.compile(r"\b(revert|rollback|roll back)\b", re.IGNORECASE)
_URGENT_RE = re.compile(r"\b(urgent|emergency|critical|outage|incident)\b", re.IGNORECASE)

# --- Lexical security scan ---------------------------------------------------
# Same disclosed trade-off as the rest of Phase 2's lexical heuristics: no
# AST/type resolution, so this can both false-positive (a string literal
# containing "eval") and false-negative (equivalent risk expressed another
# way). Kept to a short, high-signal list rather than a general linter.
_SECURITY_PATTERNS: list[tuple[str, str, re.Pattern]] = [
    ("dangerous_eval", "Use of eval()/exec() on potentially untrusted input",
     re.compile(r"\b(eval|exec)\s*\(")),
    ("shell_injection", "Shell command execution with shell=True or os.system",
     re.compile(r"(shell\s*=\s*True|os\.system\s*\()")),
    ("insecure_deserialize", "Deserialization of potentially untrusted data (pickle/yaml.load)",
     re.compile(r"(pickle\.loads?\s*\(|yaml\.load\s*\((?!.*Loader=yaml\.SafeLoader))")),
    ("weak_hash", "Use of a cryptographically weak hash (md5/sha1) for security-sensitive data",
     re.compile(r"\b(hashlib\.md5|hashlib\.sha1)\s*\(")),
    ("hardcoded_secret", "String literal assigned to a variable named like a credential",
     re.compile(r"\b(password|passwd|secret|api_key|apikey|access_token)\s*=\s*[\"'][^\"']{3,}[\"']", re.IGNORECASE)),
    ("sql_string_concat", "SQL-looking string built via concatenation/formatting rather than parameters",
     re.compile(r"(SELECT|INSERT|UPDATE|DELETE)\b.{0,40}[\"']\s*\+|f[\"'](SELECT|INSERT|UPDATE|DELETE)\b", re.IGNORECASE)),
]

_SEVERITY_THRESHOLDS = (
    (75, "critical"),
    (55, "high"),
    (30, "medium"),
    (0, "low"),
)

RECENT_WINDOW_DAYS = 30
TREND_WEEKS = 12


def _utcnow() -> datetime:
    """Single clock source for this module so tests can freeze time
    deterministically (monkeypatch `incident_prediction._utcnow`). In
    production this is just the current naive-UTC time, unchanged."""
    return datetime.utcnow()


def classify_severity(score: float) -> str:
    for threshold, label in _SEVERITY_THRESHOLDS:
        if score >= threshold:
            return label
    return "low"


def commit_risk_triage(message: str) -> dict:
    """Classifies a single commit message's risk signal. Not a claim the
    commit *caused* an incident — only that its message matches the kind of
    language typically used for corrective/urgent changes."""
    message = message or ""
    is_revert = bool(_REVERT_RE.search(message))
    is_bugfix = bool(_BUGFIX_RE.search(message))
    is_urgent = bool(_URGENT_RE.search(message))
    points = (25 if is_revert else 0) + (15 if is_bugfix else 0) + (20 if is_urgent else 0)
    return {
        "is_bugfix": is_bugfix, "is_revert": is_revert, "is_urgent": is_urgent,
        "points": min(points, 40),
    }


def _module_of(path: str, depth: int = 2) -> str:
    parts = path.split("/")[:-1]
    if not parts:
        return "(root)"
    return "/".join(parts[:depth])


def _file_commit_rows(db: Session, repository_id: str) -> list[FileCommit]:
    return db.query(FileCommit).filter(FileCommit.repository_id == repository_id).all()


def _per_file_commit_signals(db: Session, repository_id: str) -> dict[str, dict]:
    """One pass over cached commit rows -> per-path churn/bugfix/recency signals."""
    now = _utcnow()
    recent_cutoff = now - timedelta(days=RECENT_WINDOW_DAYS)
    prior_cutoff = now - timedelta(days=RECENT_WINDOW_DAYS * 2)

    signals: dict[str, dict] = defaultdict(lambda: {
        "commit_count": 0, "bugfix_count": 0, "revert_count": 0, "urgent_count": 0,
        "recent_commit_count": 0, "prior_commit_count": 0, "last_committed_at": None,
    })
    for row in _file_commit_rows(db, repository_id):
        s = signals[row.path]
        s["commit_count"] += 1
        triage = commit_risk_triage(row.message)
        if triage["is_bugfix"]:
            s["bugfix_count"] += 1
        if triage["is_revert"]:
            s["revert_count"] += 1
        if triage["is_urgent"]:
            s["urgent_count"] += 1
        if row.committed_at:
            if row.committed_at >= recent_cutoff:
                s["recent_commit_count"] += 1
            elif row.committed_at >= prior_cutoff:
                s["prior_commit_count"] += 1
            if s["last_committed_at"] is None or row.committed_at > s["last_committed_at"]:
                s["last_committed_at"] = row.committed_at
    return dict(signals)


def _trend_label(recent: int, prior: int) -> str:
    if recent == 0 and prior == 0:
        return "unknown"
    if prior == 0:
        return "accelerating" if recent > 0 else "steady"
    ratio = recent / prior
    if ratio >= 1.5:
        return "accelerating"
    if ratio <= 0.5:
        return "cooling"
    return "steady"


# --- File / module / repository risk scoring --------------------------------

def file_risk_scores(db: Session, repository_id: str, limit: int = 10_000) -> list[dict]:
    """Per-file failure-probability estimate. Builds on
    repository_health.risk_hotspots (churn + complexity + dependents) and
    layers in the bug-fix-commit ratio and recent-vs-prior churn trend,
    since those are signals risk_hotspots doesn't already fold in."""
    hotspot_data = repository_health.risk_hotspots(db, repository_id, limit=limit)
    commit_data_available = hotspot_data["commit_data_available"]
    commit_signals = _per_file_commit_signals(db, repository_id)

    out = []
    for h in hotspot_data["hotspots"]:
        sig = commit_signals.get(h["path"], {})
        commit_count = sig.get("commit_count", 0)
        bugfix_ratio = (sig.get("bugfix_count", 0) / commit_count) if commit_count else 0.0
        revert_count = sig.get("revert_count", 0)
        urgent_count = sig.get("urgent_count", 0)
        trend = _trend_label(sig.get("recent_commit_count", 0), sig.get("prior_commit_count", 0))

        # Base risk from the existing composite hotspot score (0-100),
        # nudged by bug-fix ratio, reverts/urgent commits, and an
        # accelerating churn trend — each contribution is itemized below so
        # the final number is never a black box.
        base = h["risk_score"]
        bugfix_bonus = round(min(bugfix_ratio * 20, 20), 1)
        revert_bonus = round(min(revert_count * 3, 10), 1)
        urgent_bonus = round(min(urgent_count * 2, 8), 1)
        trend_bonus = 6.0 if trend == "accelerating" else (-4.0 if trend == "cooling" else 0.0)
        failure_probability = round(max(0.0, min(100.0, base * 0.7 + bugfix_bonus + revert_bonus + urgent_bonus + trend_bonus)), 1)

        confidence = 55
        if commit_data_available and commit_count > 0:
            confidence += 25
        if commit_count >= 5:
            confidence += 10
        if h["dependents"] > 0:
            confidence += 10
        confidence = min(confidence, 95)

        factors = [
            {"factor": "commit_churn", "detail": f"{h['commit_count']} cached commit(s) touching this file", "points": round(base * 0.7 * 0.4, 1)},
            {"factor": "code_complexity", "detail": f"heuristic complexity score {h['complexity_score']}", "points": round(base * 0.7 * 0.35, 1)},
            {"factor": "dependents", "detail": f"{h['dependents']} file(s) depend on this one", "points": round(base * 0.7 * 0.25, 1)},
            {"factor": "bugfix_commit_ratio", "detail": f"{round(bugfix_ratio * 100, 1)}% of its commits look like fixes", "points": bugfix_bonus},
            {"factor": "reverts", "detail": f"{revert_count} revert-looking commit(s)", "points": revert_bonus},
            {"factor": "urgent_language", "detail": f"{urgent_count} commit(s) using urgent/incident language", "points": urgent_bonus},
            {"factor": "churn_trend", "detail": f"commit activity is {trend} vs. the prior {RECENT_WINDOW_DAYS} days", "points": trend_bonus},
        ]

        out.append({
            "file_id": h["file_id"], "path": h["path"], "language": h["language"],
            "risk_score": h["risk_score"], "failure_probability": failure_probability,
            "severity": classify_severity(failure_probability),
            "confidence": confidence,
            "complexity_score": h["complexity_score"], "commit_count": h["commit_count"],
            "dependents": h["dependents"], "bugfix_commit_ratio": round(bugfix_ratio, 3),
            "churn_trend": trend, "factors": factors,
        })

    out.sort(key=lambda d: d["failure_probability"], reverse=True)
    return out


def module_risk_scores(db: Session, repository_id: str, depth: int = 2) -> list[dict]:
    """Aggregates file_risk_scores by module (directory prefix)."""
    files = file_risk_scores(db, repository_id)
    groups: dict[str, list[dict]] = defaultdict(list)
    for f in files:
        groups[_module_of(f["path"], depth=depth)].append(f)

    out = []
    for module, members in groups.items():
        avg = round(sum(m["failure_probability"] for m in members) / len(members), 1)
        total_commits = sum(m["commit_count"] for m in members)
        worst = max(members, key=lambda m: m["failure_probability"])
        out.append({
            "module": module, "file_count": len(members), "average_risk_score": avg,
            "severity": classify_severity(avg), "total_commits": total_commits,
            "highest_risk_file": worst["path"], "highest_risk_score": worst["failure_probability"],
        })
    out.sort(key=lambda d: d["average_risk_score"], reverse=True)
    return out


def repository_risk_score(db: Session, repository_id: str) -> dict:
    """Repository-wide risk score (0-100, higher = riskier) — a disclosed
    re-weighting of quality_score's inverse plus the aggregate of file-level
    failure probabilities, so a repo can score risky either because its
    overall code health is poor OR because a small number of files are very
    hot, even if the rest of the repo is fine."""
    metrics = repository_health.code_metrics(db, repository_id)
    if metrics["file_count"] == 0:
        return {"score": 0.0, "severity": "low", "factors": [],
                "note": "No indexed files yet — sync the repository first.", "disclaimer": DISCLAIMER}

    quality = repository_health.quality_score(db, repository_id, metrics=metrics)
    files = file_risk_scores(db, repository_id)
    top_n = files[:10]
    avg_top_risk = round(sum(f["failure_probability"] for f in top_n) / len(top_n), 1) if top_n else 0.0
    critical_count = sum(1 for f in files if f["severity"] == "critical")
    high_count = sum(1 for f in files if f["severity"] == "high")

    inverse_quality = round(100 - quality["score"], 1) if quality["score"] is not None else 0.0
    score = round(min(100.0, inverse_quality * 0.4 + avg_top_risk * 0.5 + min(critical_count * 5, 10) * 1.0), 1)

    factors = [
        {"factor": "inverse_quality_score", "detail": f"repository quality score is {quality['score']} ({quality['grade']})", "points": round(inverse_quality * 0.4, 1)},
        {"factor": "top_file_risk_average", "detail": f"average failure probability across the {len(top_n)} riskiest files", "points": round(avg_top_risk * 0.5, 1)},
        {"factor": "critical_high_files", "detail": f"{critical_count} critical-risk and {high_count} high-risk file(s)", "points": round(min(critical_count * 5, 10), 1)},
    ]
    return {"score": score, "severity": classify_severity(score), "factors": factors, "note": None, "disclaimer": DISCLAIMER}


# --- Predicted incidents -----------------------------------------------------

def predicted_incidents(db: Session, repository_id: str, limit: int = 15) -> list[dict]:
    """Top-risk files framed as predicted-incident candidates, with a
    root-cause factor ranking and a qualitative timeline label. This is a
    ranking of existing repository signals, not a forecast of a specific
    future event."""
    files = file_risk_scores(db, repository_id, limit=limit * 4)
    out = []
    for f in files[:limit]:
        if f["failure_probability"] <= 0:
            continue
        ranked_factors = sorted(
            [fac for fac in f["factors"] if fac["points"] > 0],
            key=lambda fac: fac["points"], reverse=True,
        )
        window = "elevated near-term risk (recent commit activity is accelerating)" \
            if f["churn_trend"] == "accelerating" else "ongoing risk (no recent acceleration detected)"
        actions = []
        if f["bugfix_commit_ratio"] >= 0.3:
            actions.append("Prioritize regression tests — a large share of this file's history is fix-shaped commits.")
        if f["dependents"] >= 3:
            actions.append("Review before merging — multiple files depend on this one, widening the blast radius.")
        if f["complexity_score"] >= 20:
            actions.append("Consider refactoring into smaller units to reduce complexity-driven risk.")
        if not actions:
            actions.append("Add to code-review focus list; no single dominant risk factor, but composite score is elevated.")

        out.append({
            "file_id": f["file_id"], "path": f["path"], "language": f["language"],
            "risk_score": f["risk_score"], "failure_probability": f["failure_probability"],
            "severity": f["severity"], "confidence": f["confidence"],
            "predicted_window": window,
            "root_cause_factors": ranked_factors[:5],
            "recommended_actions": actions,
        })
    return out


# --- Hotspot prediction -------------------------------------------------------

def hotspot_predictions(db: Session, repository_id: str, limit: int = 15) -> dict:
    """risk_hotspots augmented with a churn-trend label (accelerating /
    steady / cooling / unknown) so a hotspot list can be triaged by whether
    risk is currently rising, not just its current magnitude."""
    hotspot_data = repository_health.risk_hotspots(db, repository_id, limit=limit)
    commit_signals = _per_file_commit_signals(db, repository_id)
    out = []
    for h in hotspot_data["hotspots"]:
        sig = commit_signals.get(h["path"], {})
        recent = sig.get("recent_commit_count", 0)
        prior = sig.get("prior_commit_count", 0)
        out.append({
            **h,
            "trend": _trend_label(recent, prior),
            "recent_commit_count": recent,
            "prior_commit_count": prior,
        })
    return {"hotspots": out, "commit_data_available": hotspot_data["commit_data_available"]}


def dependency_risk_analysis(db: Session, repository_id: str, limit: int = 15) -> list[dict]:
    """Files ranked by dependents x risk — approximates "how much damage
    could this file's instability cause elsewhere", reusing the same
    dependent counts repository_health.dependency_density already computes."""
    files = file_risk_scores(db, repository_id)
    out = []
    for f in files:
        if f["dependents"] <= 0:
            continue
        dependency_risk = round(f["failure_probability"] * (1 + min(f["dependents"], 20) / 10), 1)
        out.append({
            "file_id": f["file_id"], "path": f["path"], "dependents": f["dependents"],
            "risk_score": f["failure_probability"], "dependency_risk_score": dependency_risk,
        })
    out.sort(key=lambda d: d["dependency_risk_score"], reverse=True)
    return out[:limit]


# --- Trend analysis -----------------------------------------------------------

def _week_start(dt: datetime) -> datetime:
    d = dt - timedelta(days=dt.weekday())
    return datetime(d.year, d.month, d.day)


def commit_activity_trend(db: Session, repository_id: str, weeks: int = TREND_WEEKS) -> dict:
    """Weekly commit-count and bug-fix-flagged-commit-count series from
    cached commit history — the only real timestamped history this app has
    for a repository. Doubles as the "incident/failure trend" and
    "repository health trend" proxy since there's no direct incident-to-
    repository link and no stored history of quality scores over time."""
    rows = _file_commit_rows(db, repository_id)
    dated = [r for r in rows if r.committed_at]
    if not dated:
        return {"points": [], "commit_data_available": False}

    now = _utcnow()
    horizon_start = _week_start(now - timedelta(weeks=weeks - 1))
    buckets: dict[datetime, dict] = {
        horizon_start + timedelta(weeks=i): {"commit_count": 0, "bugfix_commit_count": 0}
        for i in range(weeks)
    }
    for r in dated:
        wk = _week_start(r.committed_at)
        if wk not in buckets:
            continue
        buckets[wk]["commit_count"] += 1
        if commit_risk_triage(r.message)["is_bugfix"]:
            buckets[wk]["bugfix_commit_count"] += 1

    points = [
        {"period_start": wk, "commit_count": v["commit_count"], "bugfix_commit_count": v["bugfix_commit_count"]}
        for wk, v in sorted(buckets.items())
    ]
    return {"points": points, "commit_data_available": True}


def contributor_trend(db: Session, repository_id: str, limit: int = 20) -> list[dict]:
    """Pass-through of commit_history.contributor_stats — Phase 2 already
    computes this; the prediction dashboard reuses it rather than
    recomputing an equivalent aggregate."""
    return commit_history.contributor_stats(db, repository_id, limit=limit)


def accelerating_files(db: Session, repository_id: str, limit: int = 10) -> list[dict]:
    """Files whose recent commit activity is at least 1.5x their prior-period
    activity — the "unstable modules trending worse right now" view."""
    predictions = hotspot_predictions(db, repository_id, limit=10_000)
    accelerating = [h for h in predictions["hotspots"] if h["trend"] == "accelerating"]
    accelerating.sort(key=lambda h: h["risk_score"], reverse=True)
    return accelerating[:limit]


# --- Security signal scan -----------------------------------------------------

def security_findings(db: Session, repository_id: str, limit: int = 50) -> list[dict]:
    """Short-list lexical scan for high-signal risky constructs. Same
    disclosed no-AST-parse trade-off as the rest of Phase 2 — a pattern
    match, not a security audit."""
    files = db.query(CodeFile).filter(
        CodeFile.repository_id == repository_id, CodeFile.content.isnot(None)
    ).all()
    out = []
    for f in files:
        for pattern_id, description, pattern in _SECURITY_PATTERNS:
            for match in pattern.finditer(f.content):
                line_number = f.content.count("\n", 0, match.start()) + 1
                out.append({
                    "file_id": f.id, "path": f.path, "pattern": pattern_id,
                    "description": description, "line_number": line_number,
                })
                break  # one finding per pattern per file keeps this a triage list, not a full report
    out.sort(key=lambda d: d["path"])
    return out[:limit]


# --- Recommendations ----------------------------------------------------------

def prediction_recommendations(db: Session, repository_id: str, *, file_risks: list[dict] | None = None,
                                security: list[dict] | None = None,
                                dep_risk: list[dict] | None = None) -> list[dict]:
    """Deterministic, factor-traceable recommendations across the six
    categories requested: preventive actions, refactoring, testing,
    documentation, performance, security. Every item traces back to a
    specific computed signal, same discipline as repository_health."""
    file_risks = file_risks if file_risks is not None else file_risk_scores(db, repository_id)
    if not file_risks:
        return [{"category": "preventive", "severity": "info", "title": "No indexed files",
                  "description": "Sync this repository to generate incident predictions.", "related_paths": []}]

    security = security if security is not None else security_findings(db, repository_id)
    dep_risk = dep_risk if dep_risk is not None else dependency_risk_analysis(db, repository_id)

    top_risk = [f for f in file_risks if f["severity"] in ("critical", "high")][:10]
    out = []

    if top_risk:
        out.append({
            "category": "preventive", "severity": "high",
            "title": f"{len(top_risk)} file(s) at elevated failure risk",
            "description": "These files combine high commit churn, complexity, and/or dependents. "
                            "Route changes to these files through an extra reviewer and avoid bundling "
                            "them with unrelated changes.",
            "related_paths": [f["path"] for f in top_risk],
        })

    bugfix_heavy = [f for f in file_risks if f["bugfix_commit_ratio"] >= 0.3][:10]
    if bugfix_heavy:
        out.append({
            "category": "testing", "severity": "medium",
            "title": f"{len(bugfix_heavy)} file(s) with a high fix-commit ratio",
            "description": "A large share of these files' commit history looks like corrective changes. "
                            "Add or expand regression tests around them before their next modification.",
            "related_paths": [f["path"] for f in bugfix_heavy],
        })

    complex_risky = [f for f in file_risks if f["complexity_score"] >= 20 and f["severity"] in ("critical", "high")][:10]
    if complex_risky:
        out.append({
            "category": "refactoring", "severity": "medium",
            "title": f"{len(complex_risky)} high-risk file(s) are also high-complexity",
            "description": "Splitting these into smaller, single-purpose units would reduce both their "
                            "complexity score and the blast radius of future changes.",
            "related_paths": [f["path"] for f in complex_risky],
        })

    undocumented_risky = []
    for f in file_risks:
        if f["severity"] not in ("critical", "high"):
            continue
        row = db.query(CodeFile).filter(CodeFile.id == f["file_id"]).first()
        if row and row.content and not re.search(r"(#|//|/\*|\"\"\"|''')", row.content[:2000]):
            undocumented_risky.append(f["path"])
    if undocumented_risky:
        out.append({
            "category": "documentation", "severity": "low",
            "title": f"{len(undocumented_risky)} high-risk file(s) have no detected comments/docstrings",
            "description": "No comment or docstring markers were found near the top of these files. "
                            "Documenting intent and known edge cases reduces the risk of an incident "
                            "caused by a misunderstood change.",
            "related_paths": undocumented_risky[:10],
        })

    high_dep_risk = [d for d in dep_risk if d["dependents"] >= 3][:10]
    if high_dep_risk:
        out.append({
            "category": "performance", "severity": "medium",
            "title": f"{len(high_dep_risk)} file(s) are high-risk dependency chokepoints",
            "description": "These files are depended on by several others and carry elevated risk scores. "
                            "A regression here has an outsized blast radius — consider caching, "
                            "load-testing, or isolating them behind a stable interface.",
            "related_paths": [d["path"] for d in high_dep_risk],
        })

    if security:
        by_path = defaultdict(list)
        for s in security:
            by_path[s["path"]].append(s["description"])
        out.append({
            "category": "security", "severity": "high",
            "title": f"{len(security)} potential security-risk pattern(s) detected",
            "description": "Lexical scan matches for risky constructs (dangerous eval/exec, shell "
                            "injection, insecure deserialization, weak hashing, hardcoded-looking "
                            "credentials, or string-built SQL). Verify each manually — this is a "
                            "pattern match, not a confirmed vulnerability.",
            "related_paths": list(by_path.keys())[:10],
        })

    if not out:
        out.append({
            "category": "preventive", "severity": "info",
            "title": "No elevated-risk signals detected",
            "description": "This repository's current signals don't indicate any file at elevated "
                            "failure risk.",
            "related_paths": [],
        })
    return out


# --- Dashboard orchestration ---------------------------------------------------

def build_prediction_dashboard(db: Session, repository_id: str) -> dict:
    """Orchestrates the full AI Incident Prediction Engine payload, computing
    each shared signal once and reusing it across sections — same pattern as
    repository_health.build_health_dashboard."""
    file_risks = file_risk_scores(db, repository_id)
    repo_risk = repository_risk_score(db, repository_id)
    module_risks = module_risk_scores(db, repository_id)
    incidents = predicted_incidents(db, repository_id)
    hotspots = hotspot_predictions(db, repository_id)
    dep_risk = dependency_risk_analysis(db, repository_id)
    trend = commit_activity_trend(db, repository_id)
    contributors = contributor_trend(db, repository_id)
    accelerating = accelerating_files(db, repository_id)
    security = security_findings(db, repository_id)
    recs = prediction_recommendations(db, repository_id, file_risks=file_risks, security=security, dep_risk=dep_risk)

    return {
        "repository_id": repository_id,
        "repository_risk": repo_risk,
        "file_risks": file_risks[:25],
        "module_risks": module_risks,
        "predicted_incidents": incidents,
        "hotspot_predictions": hotspots,
        "dependency_risks": dep_risk,
        "trends": {
            "commit_activity": trend["points"],
            "commit_data_available": trend["commit_data_available"],
            "contributor_trend": contributors,
            "accelerating_files": accelerating,
        },
        "security_findings": security,
        "recommendations": recs,
        "disclaimer": DISCLAIMER,
    }
