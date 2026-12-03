"""Plugin-facing API available inside the sandbox as ``import lg_plugin``.

A plugin entrypoint defines ``handle(tool, input, ctx) -> dict``. The only way out of the
sandbox is through this module's brokered calls, which the host validates against the
administrator-approved policy.
"""
import base64

_channel = None          # set by runner.py


class EgressError(Exception):
    pass


def http_request(method, url, headers=None, body=None):
    """Ask the host to perform an HTTPS request to an approved hostname.

    Returns ``{"status": int, "headers": dict, "body": bytes}`` or raises EgressError."""
    if _channel is None:
        raise EgressError("no channel")
    frame = {"type": "http", "method": method, "url": url, "headers": headers or {}}
    if body:
        frame["body_b64"] = base64.b64encode(body).decode("ascii")
    reply = _channel.call(frame)
    if reply.get("type") == "http_error":
        raise EgressError(reply.get("error", "denied"))
    return {"status": reply["status"], "headers": reply["headers"],
            "body": base64.b64decode(reply["body_b64"])}
