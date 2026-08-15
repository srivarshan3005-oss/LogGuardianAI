"""Generates ready-to-send incident messages for each communication channel."""


def build_message(channel: str, incident, analysis: dict) -> str:
    sev = incident.severity
    when = incident.last_seen.strftime("%Y-%m-%d %H:%M")
    first = incident.first_seen.strftime("%Y-%m-%d %H:%M")
    root_cause = analysis.get("root_cause", "")
    fix = analysis.get("fix", "")
    eta = analysis.get("eta", "")
    recovery_steps = analysis.get("recovery_steps", [])

    if channel == "email":
        return f"""Subject: [{sev}] Incident {incident.id} — {incident.title} in {incident.service}

Hi team,

We've detected a {sev.lower()} incident ({incident.id}) in {incident.service}, first observed {first} and most recently at {when}, with {incident.count} occurrences.

Root cause: {root_cause}

Suggested fix: {fix}

Estimated resolution time: {eta}

We'll follow up with an update once resolved.

— LogGuardian AI"""

    if channel == "slack":
        return f""":rotating_light: *{sev} incident detected* — `{incident.id}`
*Service:* {incident.service}
*Title:* {incident.title}
*Occurrences:* {incident.count} (last seen {when})
*Root cause:* {root_cause}
*Suggested fix:* {fix}
*ETA:* {eta}
cc @oncall"""

    if channel == "teams":
        return f"""🚨 **{sev} Incident — {incident.id}**

**Service:** {incident.service}
**Title:** {incident.title}
**Occurrences:** {incident.count} (last seen {when})

**Root cause:** {root_cause}

**Suggested fix:** {fix}

**ETA to resolution:** {eta}"""

    if channel == "discord":
        return f"""**🚨 {sev} Incident Alert**
> **ID:** {incident.id}
> **Service:** `{incident.service}`
> **Occurrences:** {incident.count}
> **Root cause:** {root_cause}
> **Fix:** {fix}
> **ETA:** {eta}"""

    if channel == "github":
        steps = "\n".join(f"{i+1}. {s}" for i, s in enumerate(recovery_steps))
        return f"""Title: [{sev}] {incident.title} in {incident.service}

## Summary
{incident.count} occurrences detected in `{incident.service}` between {first} and {when}.

## Root cause
{root_cause}

## Suggested fix
{fix}

## Recovery steps
{steps}

Labels: `{sev.lower()}`, `{incident.service}`, `auto-detected`"""

    if channel == "jira":
        priority = "Highest" if sev == "FATAL" else "High" if sev == "CRITICAL" else "Medium"
        return f"""Summary: [{sev}] {incident.title} — {incident.service}
Issue Type: Incident
Priority: {priority}

Description:
{root_cause}

Suggested Fix:
{fix}

Estimated Resolution: {eta}
Affected Service: {incident.service}
Occurrences: {incident.count}"""

    return ""
