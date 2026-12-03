"""Exception hierarchy for the plugin security foundation.

Every failure raised while validating, verifying or building a plugin package
derives from :class:`PluginSecurityError`. Callers must treat any of these as
"reject the package" (fail closed).
"""
from __future__ import annotations


class PluginSecurityError(Exception):
    code = "plugin_security_error"


class ManifestError(PluginSecurityError):
    code = "manifest_invalid"


class ArchiveError(PluginSecurityError):
    code = "archive_unsafe"


class IntegrityError(PluginSecurityError):
    code = "integrity_failed"


class SignatureError(PluginSecurityError):
    code = "signature_invalid"


class TrustError(PluginSecurityError):
    code = "untrusted"


class RevokedError(PluginSecurityError):
    code = "revoked"


class RevocationListError(PluginSecurityError):
    code = "revocation_list_invalid"
