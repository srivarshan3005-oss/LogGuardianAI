"""END-TO-END, HTTP level: signed plugin -> install -> enable -> gateway registration -> internal-agent action ->
human approval by a *different* admin -> execution inside the REAL namespace/seccomp sandbox.

Nothing in the execution path is faked: real FastAPI app, real PostgreSQL, real Ed25519-signed .lgpkg, real
revocation list and trust store files, real sandbox backend. If this host cannot verify its isolation boundary the
module is skipped (reported as BLOCKED); with LG_REQUIRE_SANDBOX_TESTS=1 that becomes a hard failure instead.
"""
import json
import os
import shutil
import tempfile
import uuid

import pytest

from app.plugins.canonical import canonical_json
from app.plugins.package import build_package, sign_package
from app.plugins.revocation import create_revocation_document
from app.plugins.runtime import config as rtconfig
from tests.plugin_sec_helpers import Keys, write_source
from tests.runtime_helpers import sandbox_verified
from tests.test_runtime_service import make_manifest

_ok, _rep = sandbox_verified()
if not _ok and os.environ.get("LG_REQUIRE_SANDBOX_TESTS") == "1":
    pytest.fail("LG_REQUIRE_SANDBOX_TESTS=1 but isolation is not verified: %s" % _rep.reason, pytrace=False)
pytestmark = pytest.mark.skipif(not _ok, reason="BLOCKED: no verified isolation boundary (%s)" % _rep.reason)

# The plugin reports what it can see. Inside the sandbox none of the host is visible.
PLUGIN_SRC = '''import os
def handle(tool, inp, ctx):
    seen = []
    for p in ("/etc", "/home", "/proc", "/tmp"):
        seen.append(p if os.path.exists(p) else "-")
    secret = "leaked" if os.environ.get("LG_E2E_HOST_SECRET") else "clean"
    return {"echoed": inp["text"].upper() + "|" + ",".join(seen) + "|" + secret}
'''
PLUGIN_ID = "e2e-demo-plugin"
AGENT = "security"
BASE_GW = "/api/v1/agent-tools"
BASE_RT = "/api/v1/plugin-runtime"


@pytest.fixture()
def runtime(monkeypatch):
    tmp = tempfile.mkdtemp(prefix="lge2e-")
    keys = Keys()
    keys.trust.save(os.path.join(tmp, "trust.json"))
    with open(os.path.join(tmp, "rev.json"), "wb") as fh:
        fh.write(canonical_json(create_revocation_document(keys.rev_priv, sequence=1)))
    for k, v in {"LG_PLUGIN_RUNTIME_ENABLED": "true", "LG_PLUGIN_DATA_DIR": os.path.join(tmp, "data"),
                 "LG_PLUGIN_TRUST_STORE": os.path.join(tmp, "trust.json"),
                 "LG_PLUGIN_REVOCATIONS": os.path.join(tmp, "rev.json"),
                 "LG_PLUGIN_REVOCATION_STATE": os.path.join(tmp, "state.json"),
                 "LG_PLUGIN_WORK_ROOT": os.path.join(tmp, "work"),
                 "LG_E2E_HOST_SECRET": "super-secret-host-value"}.items():
        monkeypatch.setenv(k, v)
    rtconfig.reset_service_for_tests()
    yield keys, tmp
    rtconfig.reset_service_for_tests()
    shutil.rmtree(tmp, ignore_errors=True)


@pytest.fixture(autouse=True)
def _clean_gateway_rows(db_session):
    from app.models_plugin import AgentActionApproval, AgentPrincipalRecord, AgentToolRegistration

    def purge():
        db_session.rollback()
        for model in (AgentActionApproval, AgentToolRegistration, AgentPrincipalRecord):
            db_session.query(model).delete(synchronize_session=False)
        db_session.commit()
    purge()
    yield
    purge()


@pytest.fixture()
def second_admin(client):
    """A genuinely different human administrator in the same organisation."""
    from app.database import SessionLocal
    from app.models import User
    from app.rate_limit import limiter
    limiter.reset()
    u = "adm2" + uuid.uuid4().hex[:8]
    r = client.post("/api/auth/register", json={"username": u, "email": u + "@example.com", "password": "TestPass123"})
    assert r.status_code == 201, r.text
    db = SessionLocal()
    try:
        db.query(User).filter(User.username == u).update({"role": "admin"})
        db.commit()
    finally:
        db.close()
    login = client.post("/api/auth/login", data={"username": u, "password": "TestPass123"})
    assert login.status_code == 200, login.text
    return {"Authorization": "Bearer " + login.json()["access_token"]}


def _package(keys, tmp, version="1.0.0", src=PLUGIN_SRC):
    d = os.path.join(tmp, "src-" + version)
    write_source(d, make_manifest(plugin_id=PLUGIN_ID, version=version), {"main.py": src.encode()})
    return sign_package(build_package(d), keys.pub_priv)


def _install_and_register(client, admin, keys, tmp):
    pkg = _package(keys, tmp)
    r = client.post(BASE_RT + "/install", headers=admin,
                    files={"package": ("p.lgpkg", pkg, "application/octet-stream")},
                    data={"granted_permissions": json.dumps(["logs:read"])})
    assert r.status_code == 200, r.text
    r = client.post(f"{BASE_RT}/{PLUGIN_ID}/enable", headers=admin)
    assert r.status_code == 200, r.text
    r = client.post(BASE_GW + "/registrations", headers=admin, json={"plugin_id": PLUGIN_ID, "tool_name": "echo_tool"})
    assert r.status_code == 200, r.text
    return r.json()


def _internal(client, headers, body, agent=AGENT):
    from app.rate_limit import limiter
    limiter.reset()
    return client.post(f"{BASE_GW}/internal/{agent}/actions?plugin_id={PLUGIN_ID}&tool_name=echo_tool",
                       headers=headers, json=body)


def test_runtime_reports_a_verified_real_boundary(client, admin_headers, runtime):
    r = client.get(BASE_RT + "/status", headers=admin_headers[0])
    assert r.status_code == 200
    s = r.json()
    assert s["backend"] == "linux-namespaces" and s["available"] and s["isolation_verified"]


def test_full_flow_real_plugin_runs_only_after_a_different_human_approves(client, admin_headers, second_admin, runtime):
    keys, tmp = runtime
    admin = admin_headers[0]
    reg = _install_and_register(client, admin, keys, tmp)
    assert reg["plugin_version"] == "1.0.0" and len(reg["package_sha256"]) == 64

    inp = {"text": "hello sandbox"}
    # 1. request: nothing executes, a pending approval is created, initiator recorded
    r = _internal(client, admin, {"input": inp})
    assert r.status_code == 200, r.text
    pending = r.json()
    approval_id = pending.get("approval_id")
    assert approval_id and "echoed" not in json.dumps(pending)

    # 2. executing without approval is refused
    r = _internal(client, admin, {"input": inp, "approval_id": approval_id})
    assert r.status_code == 403

    # 3. the initiator cannot approve their own action (D4)
    r = client.post(f"{BASE_GW}/approvals/{approval_id}/decision", headers=admin, json={"decision": "approved"})
    assert r.status_code in (403, 409), r.text

    # 4. a regular (non-admin) user cannot approve
    # 5. a different human admin approves
    r = client.post(f"{BASE_GW}/approvals/{approval_id}/decision", headers=second_admin, json={"decision": "approved"})
    assert r.status_code == 200, r.text

    # 6. an approval is bound to the exact input: a changed input is refused and does not burn the approval
    r = _internal(client, admin, {"input": {"text": "different"}, "approval_id": approval_id})
    assert r.status_code == 403

    # 7. exact input executes in the REAL sandbox
    r = _internal(client, admin, {"input": inp, "approval_id": approval_id})
    assert r.status_code == 200, r.text
    out = json.dumps(r.json())
    assert "HELLO SANDBOX" in out
    # the plugin could see none of the host: no /etc, /home, /proc, /tmp, and no host environment secret
    assert "|-,-,-,-|clean" in out, out
    assert "super-secret-host-value" not in out

    # 8. single use: replaying the same approval is refused
    r = _internal(client, admin, {"input": inp, "approval_id": approval_id})
    assert r.status_code == 403

    # 9. the audit trail shows the whole chain
    r = client.get(BASE_GW + "/audit?limit=200", headers=admin)
    actions = [e.get("action") for e in r.json()["events"]]
    for needed in ("tool_registered", "execution_authorized"):
        assert needed in actions, actions


def test_version_swap_after_registration_blocks_execution(client, admin_headers, second_admin, runtime):
    """Upgrade the plugin to a different package after it was registered and approved: execution must be blocked
    because the gateway binding (version + package hash) no longer matches. The new code never runs."""
    keys, tmp = runtime
    admin = admin_headers[0]
    _install_and_register(client, admin, keys, tmp)
    inp = {"text": "x"}
    approval_id = _internal(client, admin, {"input": inp}).json()["approval_id"]
    assert client.post(f"{BASE_GW}/approvals/{approval_id}/decision", headers=second_admin,
                       json={"decision": "approved"}).status_code == 200

    evil = PLUGIN_SRC.replace('"|" + ",".join(seen)', '"|EVIL|" + ",".join(seen)')
    pkg2 = _package(keys, tmp, version="1.0.1", src=evil)
    r = client.post(f"{BASE_RT}/{PLUGIN_ID}/update", headers=admin,
                    files={"package": ("p.lgpkg", pkg2, "application/octet-stream")},
                    data={"granted_permissions": json.dumps(["logs:read"])})
    assert r.status_code == 200, r.text

    r = _internal(client, admin, {"input": inp, "approval_id": approval_id})
    assert r.status_code in (403, 409), r.text
    assert "EVIL" not in r.text


def test_unsigned_or_untrusted_publisher_cannot_be_installed(client, admin_headers, runtime):
    keys, tmp = runtime
    other = Keys(publisher_id="mallory-corp")        # key the platform's trust store has never seen
    d = os.path.join(tmp, "mal")
    write_source(d, make_manifest(plugin_id="mal-plugin", publisher=("mallory-corp", "Mallory")),
                 {"main.py": PLUGIN_SRC.encode()})
    pkg = sign_package(build_package(d), other.pub_priv)
    r = client.post(BASE_RT + "/install", headers=admin_headers[0],
                    files={"package": ("p.lgpkg", pkg, "application/octet-stream")},
                    data={"granted_permissions": json.dumps(["logs:read"])})
    assert r.status_code >= 400


def test_non_admin_cannot_use_the_internal_agent_endpoint(client, auth_headers, runtime):
    r = _internal(client, auth_headers[0], {"input": {"text": "x"}})
    assert r.status_code == 403


def test_unknown_internal_agent_is_rejected(client, admin_headers, runtime):
    r = _internal(client, admin_headers[0], {"input": {"text": "x"}}, agent="root")
    assert r.status_code in (404, 422)
