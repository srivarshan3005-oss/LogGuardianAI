"""
Phase 5 — Infrastructure Intelligence services.

  connections.py    -> connection CRUD, secret encryption/masking, dispatch
                        to the right collector for connection testing.
  docker_collector.py     -> real Docker inspection via the `docker` SDK.
  kubernetes_collector.py -> real, read-only Kubernetes inspection via the
                              `kubernetes` client SDK.
  cicd_collector.py       -> GitHub Actions (reuses app.integrations.github's
                              auth/HTTP conventions), GitLab CI, Jenkins.
  events.py          -> InfrastructureEvent creation/query helpers.
  aggregator.py       -> normalizes Docker/Kubernetes/CI-CD/events into one
                          dashboard payload and builds the deployment
                          timeline, reusing Repository Intelligence, the
                          Diff Engine, and Incident Prediction rather than
                          duplicating any of their logic.

Every collector returns {"status": "connected"|"unavailable"|"invalid", ...}
and NEVER fabricates data — an unreachable Docker daemon or Kubernetes API
server produces an explicit unavailable status with a human-readable
`detail`, not synthetic containers/pods.
"""
