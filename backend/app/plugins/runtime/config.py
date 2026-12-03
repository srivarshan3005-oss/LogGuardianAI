"""Runtime configuration and service factory.

Fail-closed defaults: the runtime is OFF unless ``LG_PLUGIN_RUNTIME_ENABLED=true`` *and* a trust store and
signed revocation list are configured. No paid service, no network access, no hidden fallback backend.

Environment variables (all optional except where noted):
  LG_PLUGIN_RUNTIME_ENABLED   "true" to allow the API to install/execute plugins (default: false)
  LG_PLUGIN_DATA_DIR          store directory                     (default: ./plugin_runtime_data)
  LG_PLUGIN_TRUST_STORE       trust store JSON                    (required when enabled)
  LG_PLUGIN_REVOCATIONS       signed revocation list JSON         (required when enabled)
  LG_PLUGIN_REVOCATION_STATE  anti-rollback state file            (default: <data dir>/revocation-state.json)
  LG_PLUGIN_WORK_ROOT         sandbox scratch directory           (default: system temp)
  LG_PLUGIN_PLATFORM_VERSION  platform semver for min-version gating (optional)
"""
from __future__ import annotations

import os
import sys
import threading

from ..revocation import load_revocations
from ..trust import TrustStore
from .backend_linux import LinuxNamespaceBackend
from .errors import IsolationUnavailable, ServiceError
from .probe import RuntimeGate
from .service import PluginRuntimeService
from .store import LocalRuntimeStore


class UnavailableBackend:
    """Placeholder when no isolation mechanism exists. It can never run anything."""
    name = "none"

    def __init__(self, reason: str):
        self.reason = reason

    def static_check(self):
        return False, self.reason

    def run(self, *a, **k):
        raise IsolationUnavailable(self.reason)


def select_backend(work_root: str | None = None):
    """Strongest backend this host genuinely supports; never a weaker fallback."""
    if not sys.platform.startswith("linux"):
        # Never construct the Linux backend elsewhere (it touches POSIX-only APIs). Fail closed with an actionable reason.
        return UnavailableBackend("Linux namespaces are only available on Linux (use WSL2 or the Docker backend on Windows)")
    b = LinuxNamespaceBackend(work_root)
    ok, why = b.static_check()
    return b if ok else UnavailableBackend(why)


def runtime_enabled() -> bool:
    return os.environ.get("LG_PLUGIN_RUNTIME_ENABLED", "").strip().lower() == "true"


_lock = threading.Lock()
_service: PluginRuntimeService | None = None


def get_service() -> PluginRuntimeService:
    global _service
    if not runtime_enabled():
        raise ServiceError("plugin runtime is disabled (set LG_PLUGIN_RUNTIME_ENABLED=true after configuring trust and revocation)", 503)
    with _lock:
        if _service is None:
            data = os.environ.get("LG_PLUGIN_DATA_DIR", "plugin_runtime_data")
            trust_path = os.environ.get("LG_PLUGIN_TRUST_STORE")
            rev_path = os.environ.get("LG_PLUGIN_REVOCATIONS")
            if not trust_path or not rev_path:
                raise ServiceError("plugin runtime is not configured: LG_PLUGIN_TRUST_STORE and LG_PLUGIN_REVOCATIONS are required", 503)
            trust = TrustStore.load(trust_path)
            state = os.environ.get("LG_PLUGIN_REVOCATION_STATE", os.path.join(data, "revocation-state.json"))
            os.makedirs(data, mode=0o700, exist_ok=True)
            backend = select_backend(os.environ.get("LG_PLUGIN_WORK_ROOT"))
            _service = PluginRuntimeService(
                LocalRuntimeStore(data), trust,
                lambda: load_revocations(rev_path, trust, state_path=state),     # fresh, verified, anti-rollback on every call
                RuntimeGate(backend), platform_version=os.environ.get("LG_PLUGIN_PLATFORM_VERSION") or None)
        return _service


def reset_service_for_tests() -> None:
    global _service
    with _lock:
        if _service is not None:
            _service.store.close()
        _service = None
