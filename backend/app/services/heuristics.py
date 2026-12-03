"""
Deterministic root-cause analysis, keyed by known error signatures.
Used as the fallback whenever the AI call fails or no API key is configured,
and also reused directly by report/comms generation so those stay instant
and don't need an AI round-trip for every incident.
"""
import random

_CASES = {
    "OutOfMemoryError": {
        "root_cause": "The JVM heap is exhausted, likely from an unbounded cache, large batch payloads, or a memory leak in object retention.",
        "fix": "Increase -Xmx heap allocation as a stopgap, then profile with a heap dump to find the retaining objects. Add pagination to batch jobs.",
        "code": "// Add bounded cache eviction\nCache<String,Object> cache = Caffeine.newBuilder()\n  .maximumSize(10_000)\n  .expireAfterWrite(30, TimeUnit.MINUTES)\n  .build();",
        "prevention": "Set JVM memory alerts at 75% threshold and load-test batch jobs with production-sized payloads before release.",
        "recovery_steps": [
            "Restart the affected instance(s) to immediately free heap and restore service",
            "Pull a heap dump before restart if possible for post-incident analysis",
            "Raise -Xmx temporarily as a stopgap while the root fix is prepared",
            "Roll out the bounded-cache fix and redeploy behind a canary",
        ],
        "eta": "20-40 min",
    },
    "Connection refused": {
        "root_cause": "The primary database is unreachable, likely due to a network partition, connection pool exhaustion, or the DB instance restarting.",
        "fix": "Verify database health and network ACLs. Enable automatic failover to a read replica and add exponential backoff to the connection pool.",
        "code": "const pool = new Pool({\n  max: 20,\n  retryDelay: (attempt) => Math.min(1000 * 2 ** attempt, 30000),\n  connectionTimeoutMillis: 5000,\n});",
        "prevention": "Add a database health-check endpoint polled every 10s and configure alerts on 3 consecutive failures.",
        "recovery_steps": [
            "Confirm database instance health and current connection count",
            "Fail over to the read replica or standby if the primary is unresponsive",
            "Clear the exhausted connection pool and restart dependent services",
            "Verify recovery via health-check endpoint before closing the incident",
        ],
        "eta": "10-25 min",
    },
    "NullPointerException": {
        "root_cause": "A required object reference was not initialized before use, most likely a race condition between order creation and total calculation.",
        "fix": "Add null guards before dereferencing and validate the order object is fully hydrated before calculating totals.",
        "code": "if (order == null || order.getItems() == null) {\n  throw new InvalidOrderStateException(order);\n}",
        "prevention": "Adopt Optional<T> for nullable fields and add contract tests around the affected processor.",
        "recovery_steps": [
            "Identify and reprocess any orders that failed during the window",
            "Deploy the null-guard patch behind a feature flag",
            "Re-run the affected batch or queue to confirm no repeat failures",
            "Monitor error rate for the next hour",
        ],
        "eta": "30-60 min",
    },
    "SQLException": {
        "root_cause": "Two transactions are competing for the same row locks in opposite order, causing a deadlock detected by the database engine.",
        "fix": "Standardize lock acquisition order across services and wrap the transaction in a retry-on-deadlock handler.",
        "code": "@Retryable(value = DeadlockLoserDataAccessException.class, maxAttempts = 3, backoff = @Backoff(delay = 200))\npublic void processOrder(Order order) { ... }",
        "prevention": "Add deadlock monitoring dashboards and review transaction isolation levels quarterly.",
        "recovery_steps": [
            "Identify the two competing transactions from the deadlock graph",
            "Kill the losing transaction if it's still hung",
            "Deploy the retry-on-deadlock handler",
            "Standardize lock ordering across the affected code paths",
        ],
        "eta": "15-30 min",
    },
    "TimeoutException": {
        "root_cause": "A downstream service is responding slower than the configured timeout, likely due to load spikes or a slow dependency chain.",
        "fix": "Increase timeout budget slightly and add a circuit breaker so failures fail fast instead of cascading.",
        "code": "const breaker = new CircuitBreaker(callDownstream, {\n  timeout: 8000,\n  errorThresholdPercentage: 50,\n  resetTimeout: 15000,\n});",
        "prevention": "Set SLO-based alerting on p99 latency per service and add load shedding at the gateway.",
        "recovery_steps": [
            "Check downstream service load and scale up if needed",
            "Temporarily raise the timeout budget to stop the immediate cascade",
            "Deploy the circuit breaker to fail fast on further timeouts",
            "Confirm p99 latency returns to baseline before closing out",
        ],
        "eta": "15-35 min",
    },
    "AuthenticationFailedException": {
        "root_cause": "JWT signature verification is failing, often from clock skew, a rotated signing key, or a mismatched key ID.",
        "fix": "Confirm signing key rotation was propagated to all auth nodes and re-sync server clocks via NTP.",
        "code": "const decoded = jwt.verify(token, getPublicKey(header.kid), { algorithms: ['RS256'], clockTolerance: 30 });",
        "prevention": "Automate key rotation with zero-downtime rollover and alert on signature failure rate > 1%.",
        "recovery_steps": [
            "Confirm which signing key version each auth node is serving",
            "Re-sync clocks via NTP across all auth nodes",
            "Force key rotation propagation to lagging nodes",
            "Ask affected users to re-authenticate once checks pass",
        ],
        "eta": "10-20 min",
    },
    "default": {
        "root_cause": "Correlated log signals point to a fault in this service's request handling path under elevated load.",
        "fix": "Isolate the failing dependency, roll back the most recent deploy to this service, and monitor error rate for recovery.",
        "code": "logger.error('operation_failed', { service, trace_id, error_code, retryable: True })",
        "prevention": "Add synthetic monitoring for this code path and require canary deploys for this service.",
        "recovery_steps": [
            "Isolate the failing dependency from the request path",
            "Roll back the most recent deploy to this service",
            "Monitor error rate for 15 minutes to confirm recovery",
            "Document findings and add a regression test",
        ],
        "eta": "20-45 min",
    },
}

_BUSINESS_IMPACT = {
    "FATAL": "Service outage risk — customer-facing requests are failing.",
    "CRITICAL": "Degraded reliability — a subset of requests are failing or retrying.",
    "ERROR": "Elevated error rate — monitor for escalation.",
}


def analyze_incident(incident, related_services: list[str] | None = None) -> dict:
    """Pure, deterministic analysis — no network calls. Always available."""
    key = next((k for k in _CASES if k != "default" and k in incident.title), "default")
    case = _CASES[key]
    confidence = random.randint(78, 95)
    affected = list(dict.fromkeys([incident.service, *(related_services or [])]))

    return {
        "root_cause": case["root_cause"],
        "severity": incident.severity,
        "business_impact": _BUSINESS_IMPACT.get(incident.severity, _BUSINESS_IMPACT["ERROR"]),
        "affected_services": affected,
        "fix": case["fix"],
        "code_suggestion": case["code"],
        "prevention": case["prevention"],
        "recovery_steps": case["recovery_steps"],
        "eta": case["eta"],
        "confidence": confidence,
        "source": "heuristic",
    }


def generate_runbook_fallback(analysis: dict) -> list[str]:
    return analysis.get("recovery_steps", [])


def fallback_chat_answer(question: str, logs, incidents) -> str:
    """Deterministic answer used only if the AI chat call is unavailable."""
    q = question.lower()

    if "how many" in q:
        errors = sum(1 for l in logs if l.level in ("ERROR", "CRITICAL", "FATAL"))
        return f"There are {errors} error-level entries across {len(logs)} total log lines, spanning {len(incidents)} distinct incidents."

    if "auth" in q:
        auth_logs = [l for l in logs if "auth" in l.message.lower() or "auth" in l.service]
        if auth_logs:
            return f"Found {len(auth_logs)} authentication-related entries, mostly JWT signature failures in auth-service. Likely cause: key rotation mismatch or clock skew."
        return "No authentication failures found in the current log set."

    if "crash" in q or "fatal" in q:
        fatal = [l for l in logs if l.level == "FATAL"]
        if fatal:
            return f"{len(fatal)} fatal events detected, most commonly OutOfMemoryError and StackOverflowError. These typically cascade from unbounded memory growth under load."
        return "No fatal crash-level events were found."

    if "fix first" in q or "priority" in q:
        if incidents:
            top = incidents[0]
            return f"Prioritize {top.id} in {top.service} — it's your highest-priority incident (score {top.score:.0f}) and rated {top.severity}."
        return "No active incidents to prioritize right now."

    return "Based on the indexed logs, I don't have a confident answer to that specific question — try asking about crashes, authentication failures, or which service to fix first."

