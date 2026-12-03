"""Small free-first Python client for the LogGuardianAI Agent Tool Gateway.

The agent credential must be injected by the host secret manager/environment, never
placed in prompts, tool descriptions, logs, or source control.
"""
from __future__ import annotations
import json
from urllib.parse import urlsplit
import httpx

class AgentGatewayError(RuntimeError):
    pass

def canonical_json(value: dict) -> str:
    if not isinstance(value,dict): raise ValueError("input must be an object")
    raw=json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False)
    if len(raw.encode("utf-8"))>8192: raise ValueError("canonical input exceeds 8 KB")
    return raw

class AgentToolClient:
    def __init__(self, base_url: str, principal_token: str, *, timeout: float=20.0):
        parsed=urlsplit(base_url)
        loopback = parsed.hostname in {"127.0.0.1", "localhost", "::1"}
        if parsed.scheme != "https" and not (parsed.scheme == "http" and loopback):
            raise ValueError("Use HTTPS except for loopback development.")
        if not parsed.hostname or parsed.username is not None or parsed.password is not None:
            raise ValueError("Gateway URL must have a hostname and no embedded credentials.")
        if not principal_token: raise ValueError("principal token required")
        self.base_url=base_url.rstrip("/")
        self._token=principal_token
        self._client=httpx.Client(timeout=timeout,headers={"X-Agent-Principal":principal_token})

    def invoke(self, plugin_id: str, tool_name: str, input: dict, approval_id: str|None=None,
               runtime_approval_id: str|None=None) -> dict:
        canonical_json(input)
        response=self._client.post(f"{self.base_url}/api/v1/agent-tools/invoke/{plugin_id}/{tool_name}",
            json={"input":input, **({"approval_id":approval_id} if approval_id else {}),
                  **({"runtime_approval_id":runtime_approval_id} if runtime_approval_id else {})})
        if response.status_code>=400: raise AgentGatewayError(f"gateway rejected request ({response.status_code})")
        return response.json()

    def discover(self) -> list[dict]:
        response=self._client.get(f"{self.base_url}/api/v1/agent-tools/discovery")
        if response.status_code>=400: raise AgentGatewayError(f"gateway rejected discovery ({response.status_code})")
        return response.json().get("tools", [])

    def close(self): self._client.close()
    def __enter__(self): return self
    def __exit__(self,*_): self.close()
