"""Exceptions for the plugin execution runtime. All fail closed."""
from ..errors import PluginSecurityError


class RuntimeSecurityError(PluginSecurityError):
    code = "runtime_error"


class IsolationUnavailable(RuntimeSecurityError):
    """No verified isolation boundary exists on this host. Plugins must NOT run."""
    code = "isolation_unavailable"


class PolicyError(RuntimeSecurityError):
    code = "policy_denied"


class ProtocolError(RuntimeSecurityError):
    code = "protocol_violation"


class ExecutionFailed(RuntimeSecurityError):
    code = "execution_failed"


class ApprovalRequired(RuntimeSecurityError):
    code = "approval_required"


class ServiceError(RuntimeSecurityError):
    """Lifecycle/authorisation failure with an HTTP-friendly status hint."""
    code = "service_error"

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status
