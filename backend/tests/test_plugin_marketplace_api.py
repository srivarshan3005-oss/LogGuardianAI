"""Step 3 - HTTP-level tests for the marketplace/management API.

Real FastAPI app, real PostgreSQL users in two organisations, real signed Step-1 packages, real verification chain.
The isolation gate and sandbox backend are controllable stand-ins EXCEPT in the final end-to-end test, which uses the
real Linux sandbox (skipped, not faked, when the host cannot establish the boundary)."""
import os
import shutil
import tempfile
import uuid

import pytest

from app.models import Organization, User
from app.plugins.archive import read_archive, write_archive
from app.plugins.package import build_package, sign_package
from app.plugins.runtime import config as rtconfig
from app.plugins.runtime.errors import IsolationUnavailable
from app.plugins.runtime.probe import ProbeReport
from app.plugins.runtime.service import Actor, PluginRuntimeService
from app.plugins.runtime.store import LocalRuntimeStore
from app.plugins.signing import generate_private_key
from app.security import create_access_token, hash_password
from tests.conftest import TestSessionLocal
from tests.plugin_sec_helpers import Keys, write_source
from tests.test_runtime_service import ECHO_SRC, FakeBackend, make_manifest

B = "/api/v1/plugin-runtime"


class ControlGate:
    """Gate stand-in with honest report()/require() semantics (report never raises; require raises when unverified)."""

    def __init__(self, backend, ok=True):
        self.backend, self.ok = backend, ok

    def report(self, force=False):
        if self.ok:
            return ProbeReport("fake", True, True, mode="fake")
        return ProbeReport("fake", False, False, mode="", failed=["pid_namespace", "seccomp"], reason="simulated: boundary not verified")

    def require(self):
        rep = self.report()
        if not rep.isolation_verified:
            raise IsolationUnavailable(rep.reason)
        return rep


class Rig:
    def __init__(self, svc, keys, store, backend, gate, tmp):
        self.svc, self.keys, self.store, self.backend, self.gate, self.tmp = svc, keys, store, backend, gate, tmp
        self.rl, self.now, self.n = keys.revocations(), [1_700_000_000.0], 0
        self.fail_revocations = False

    def package(self, m=None, src=ECHO_SRC, priv=None):
        self.n += 1
        d = os.path.join(self.tmp, "src%d" % self.n)
        write_source(d, m or make_manifest(), {"main.py": src.encode()})
        return sign_package(build_package(d), priv or self.keys.pub_priv)

    def unsigned(self, m=None):
        self.n += 1
        d = os.path.join(self.tmp, "src%d" % self.n)
        write_source(d, m or make_manifest(), {"main.py": ECHO_SRC.encode()})
        return build_package(d)

    def tampered(self, m=None):
        entries = read_archive(self.package(m))
        return write_archive(dict(entries, **{"files/main.py": b"import os; os.system('x')"}))

    def revoke(self, **kw):
        self.rl = self.keys.revocations(sequence=kw.pop("sequence", 2), **kw)


@pytest.fixture()
def rig(monkeypatch):
    tmp = tempfile.mkdtemp(prefix="lgmkt-")
    keys, backend = Keys(), FakeBackend()
    store = LocalRuntimeStore(os.path.join(tmp, "data"))
    gate = ControlGate(backend)
    holder = {}

    def provider():
        if holder["rig"].fail_revocations:
            raise OSError("revocation source unavailable")
        return holder["rig"].rl
    svc = PluginRuntimeService(store, keys.trust, provider, gate, clock=lambda: holder["rig"].now[0], platform_version="1.0.0")
    r = Rig(svc, keys, store, backend, gate, tmp)
    holder["rig"] = r
    monkeypatch.setenv("LG_PLUGIN_RUNTIME_ENABLED", "true")
    monkeypatch.setattr(rtconfig, "_service", svc)
    svc.backend = backend  # the service executes through its backend attribute when present
    yield r
    store.close()
    shutil.rmtree(tmp, ignore_errors=True)


@pytest.fixture(scope="module")
def people():
    db = TestSessionLocal()
    made = {}

    def mk(org, name, role):
        u = User(organization_id=org.id, username="%s%s" % (name, uuid.uuid4().hex[:6]),
                 email="%s%s@example.com" % (name, uuid.uuid4().hex[:6]), password_hash=hash_password("TestPass123"),
                 display_name=name, role=role)
        db.add(u); db.commit(); db.refresh(u)
        return {"id": str(u.id), "org": str(org.id), "h": {"Authorization": "Bearer " + create_access_token(subject=u.username, role=u.role)}}
    orgs = []
    for tag in ("A", "B"):
        o = Organization(slug="mkt%s-%s" % (tag, uuid.uuid4().hex[:6]), name="Market %s" % tag)
        db.add(o); db.commit(); db.refresh(o); orgs.append(o)
    made["admin"], made["admin2"], made["member"], made["member2"] = (mk(orgs[0], "admin", "admin"), mk(orgs[0], "admin2", "admin"),
                                                                       mk(orgs[0], "member", "user"), mk(orgs[0], "member2", "user"))
    made["b_admin"], made["b_member"] = mk(orgs[1], "badmin", "admin"), mk(orgs[1], "bmember", "user")
    db.close()
    return made


def up(pkg):
    return {"package": ("p.lgpkg", pkg, "application/octet-stream")}


def req(client, who, pkg, perms=("logs:read",), hosts=None, cfg=None):
    import json
    data = {"requested_permissions": json.dumps(list(perms)), "config": json.dumps(cfg or {})}
    if hosts is not None:
        data["requested_hosts"] = json.dumps(hosts)
    return client.post(B + "/requests/install", headers=who["h"], files=up(pkg), data=data)


def install(client, who, pkg, perms=("logs:read",)):
    import json
    return client.post(B + "/install", headers=who["h"], files=up(pkg), data={"granted_permissions": json.dumps(list(perms))})


# ======================================================================= availability / authentication
def test_runtime_disabled_is_reported_as_unavailable_not_success(client, people, monkeypatch):
    monkeypatch.delenv("LG_PLUGIN_RUNTIME_ENABLED", raising=False)
    monkeypatch.setattr(rtconfig, "_service", None)
    for path in ("/overview", "/installed", "/requests"):
        r = client.get(B + path, headers=people["member"]["h"])
        assert r.status_code == 503, path
        assert "disabled" in r.json()["detail"].lower()


@pytest.mark.parametrize("method,path", [("get", "/overview"), ("get", "/installed"), ("get", "/installed/x"), ("get", "/requests"),
                                         ("get", "/failures"), ("get", "/audit"), ("get", "/approvals"), ("post", "/inspect"),
                                         ("post", "/requests/install"), ("post", "/requests/r/approve"), ("post", "/requests/r/deny"),
                                         ("post", "/requests/r/cancel"), ("put", "/x/config"), ("post", "/x/enable"),
                                         ("post", "/install"), ("delete", "/x")])
def test_every_protected_endpoint_requires_authentication(client, rig, method, path):
    assert getattr(client, method)(B + path).status_code in (401, 403)


# ======================================================================= inspect (pre-install review)
def test_inspect_valid_package_reports_every_check_and_installs_nothing(client, rig, people):
    r = client.post(B + "/inspect", headers=people["member"]["h"], files=up(rig.package(make_manifest(
        extra_perms=[{"name": "network:egress", "reason": "call api", "hosts": ["api.example.com"]}]))))
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["eligible"] is True and j["verification"]["status"] == "verified"
    assert [c["status"] for c in j["verification"]["checks"]] == ["pass"] * 6
    assert j["manifest"]["publisher"]["id"] == "acme-corp" and j["verification"]["key_id"] == rig.keys.pub_id
    net = next(p for p in j["manifest"]["permissions"] if p["name"] == "network:egress")
    assert net["sensitive"] and net["hosts"] == ["api.example.com"]
    assert j["manifest"]["execution"]["mode"] == "sandboxed" and j["isolation_gate"]["isolation_verified"] is True
    assert client.get(B + "/installed", headers=people["admin"]["h"]).json() == {"plugins": []}
    assert rig.backend.calls == 0


@pytest.mark.parametrize("kind,stage,code", [("tampered", "integrity", "integrity_failed"), ("unsigned", "signature", "signature_invalid"),
                                             ("attacker", "trust", "untrusted"), ("garbage", None, None)])
def test_inspect_rejects_bad_packages_without_leaking_their_content(client, rig, people, kind, stage, code):
    pkg = {"tampered": rig.tampered, "unsigned": rig.unsigned, "attacker": lambda: rig.package(priv=generate_private_key()),
           "garbage": lambda: b"junk" * 64}[kind]()
    j = client.post(B + "/inspect", headers=people["member"]["h"], files=up(pkg)).json()
    assert j["eligible"] is False and j["verification"]["status"] == "failed" and j["manifest"] is None
    states = {c["id"]: c["status"] for c in j["verification"]["checks"]}
    assert states["revocation"] != "pass" and "pass" not in [states.get("signature")] * (stage == "trust")   # untrusted => signature never "passed"
    if stage:
        assert states[stage] == "fail"
    if kind == "unsigned":
        assert states["trust"] == "not_evaluated"
    if code:
        assert j["verification"]["code"] == code


def test_inspect_revoked_package_and_untrusted_publisher_are_rejected(client, rig, people):
    pkg = rig.package()
    rig.revoke(revoked_publishers=["acme-corp"])
    j = client.post(B + "/inspect", headers=people["member"]["h"], files=up(pkg)).json()
    assert j["eligible"] is False and j["verification"]["code"] == "revoked" and j["verification"]["revoked"] is True
    rig.revoke(revoked_packages=[("demo-plugin", "1.0.0")], sequence=3)
    assert client.post(B + "/inspect", headers=people["member"]["h"], files=up(pkg)).json()["verification"]["revoked"] is True
    rig.keys.trust.publishers.clear()
    j = client.post(B + "/inspect", headers=people["member"]["h"], files=up(rig.package())).json()
    assert j["eligible"] is False and j["verification"]["code"] in ("untrusted", "signature_invalid")


def test_inspect_fails_closed_when_revocation_source_is_down(client, rig, people):
    rig.fail_revocations = True
    j = client.post(B + "/inspect", headers=people["member"]["h"], files=up(rig.package())).json()
    assert j["eligible"] is False and j["verification"]["status"] == "unavailable"
    assert "pass" not in [c["status"] for c in j["verification"]["checks"]]


def _declarative(rig):
    m = make_manifest(execution={"mode": "declarative"})
    m.pop("entrypoint", None)
    m["tools"], m["capabilities"] = [], ["read_logs"]
    return rig.package(m)


def test_signed_metadata_only_package_is_flagged_not_executable_and_cannot_be_installed(client, rig, people):
    pkg = _declarative(rig)
    j = client.post(B + "/inspect", headers=people["member"]["h"], files=up(pkg)).json()
    assert j["verification"]["status"] == "verified"                  # signature valid ...
    assert j["eligible"] is False and any(b["code"] == "not_executable" for b in j["blockers"])   # ... still not installable/executable
    assert j["manifest"]["execution"]["mode"] == "declarative"
    assert install(client, people["admin"], pkg).status_code == 422
    assert req(client, people["member"], pkg).status_code == 422
    assert client.get(B + "/installed", headers=people["admin"]["h"]).json() == {"plugins": []}


def test_inspect_flags_already_installed_and_update_eligibility(client, rig, people):
    assert install(client, people["admin"], rig.package()).status_code == 200
    same = client.post(B + "/inspect", headers=people["member"]["h"], files=up(rig.package())).json()
    assert same["eligible"] is False and any(b["code"] == "already_installed" for b in same["blockers"]) and same["installed"]["can_update"] is False
    newer = client.post(B + "/inspect", headers=people["member"]["h"], files=up(rig.package(make_manifest(version="1.1.0")))).json()
    assert newer["installed"]["can_update"] is True


def test_inspect_dependencies_are_reported_as_not_enforced(client, rig, people):
    m = make_manifest(dependencies=[{"id": "base-lib", "range": ">=1.0.0"}])
    j = client.post(B + "/inspect", headers=people["member"]["h"], files=up(rig.package(m))).json()
    dep = j["manifest"]["dependencies"][0]
    assert dep == {"id": "base-lib", "range": ">=1.0.0", "installed": False, "installed_version": None, "satisfied": False, "enforced": False}


# ======================================================================= direct install + lifecycle (admin)
def test_admin_install_is_disabled_until_enabled_and_members_cannot_install(client, rig, people):
    assert install(client, people["member"], rig.package()).status_code == 403
    r = install(client, people["admin"], rig.package())
    assert r.status_code == 200 and r.json()["status"] == "disabled"
    d = client.get(B + "/installed/demo-plugin", headers=people["member"]["h"]).json()
    assert d["execution"]["available"] is False and d["execution"]["reasons"][0]["code"] == "disabled"
    assert d["entry_type"] == "executable" and d["verification"]["status"] == "verified"
    assert d["ungranted_permissions"] == []


def test_full_lifecycle_configure_enable_update_rollback_uninstall_with_audit(client, rig, people):
    a = people["admin"]["h"]
    schema_m = make_manifest(config_schema={"type": "object", "properties": {"region": {"type": "string", "enum": ["eu", "us"]}, "retries": {"type": "integer", "minimum": 0, "maximum": 5}, "token": {"type": "string", "secret": True}}})
    assert install(client, people["admin"], rig.package(schema_m)).status_code == 200
    assert client.put(B + "/demo-plugin/config", headers=a, json={"config": {"region": "eu", "retries": 2}}).json()["config"] == {"region": "eu", "retries": 2}
    for bad in ({"region": "mars"}, {"retries": 99}, {"unknown": 1}, {"retries": "x"}, {"token": "s3cret"}):   # secrets: no encrypted store => refused
        assert client.put(B + "/demo-plugin/config", headers=a, json={"config": bad}).status_code == 422, bad
    assert client.put(B + "/demo-plugin/config", headers=a, json={"config": {}, "extra": 1}).status_code == 422
    assert client.put(B + "/demo-plugin/config", headers=people["member"]["h"], json={"config": {}}).status_code == 403
    en = client.post(B + "/demo-plugin/enable", headers=a)
    assert en.status_code == 200 and en.json()["status"] == "enabled"
    d = client.get(B + "/installed/demo-plugin", headers=a).json()
    assert d["execution"] == {"available": True, "reasons": []}
    # update 1.0.0 -> 1.1.0 -> rollback
    import json
    up2 = client.post(B + "/demo-plugin/update", headers=a, files=up(rig.package(make_manifest(version="1.1.0", config_schema=schema_m["config_schema"]))),
                      data={"granted_permissions": json.dumps(["logs:read"])})
    assert up2.status_code == 200 and up2.json()["active_version"] == "1.1.0", up2.text
    d = client.get(B + "/installed/demo-plugin", headers=a).json()
    assert d["can_rollback"] is True and {v["version"] for v in d["versions"]} == {"1.0.0", "1.1.0"}
    assert [v["version"] for v in d["versions"] if v["active"]] == ["1.1.0"]
    assert [v["version"] for v in d["versions"] if v["previous"]] == ["1.0.0"]
    assert client.post(B + "/demo-plugin/rollback", headers=a).json()["active_version"] == "1.0.0"
    assert client.post(B + "/demo-plugin/disable", headers=a).json()["status"] == "disabled"
    assert client.delete(B + "/demo-plugin", headers=a).status_code == 200
    assert client.get(B + "/installed/demo-plugin", headers=a).status_code == 404
    actions = [e["action"] for e in client.get(B + "/audit", headers=a).json()["events"]]
    for expected in ("installed", "configured", "enabled", "updated", "rolled_back", "disabled", "uninstalled"):
        assert expected in actions, (expected, actions)
    cfg_event = next(e for e in client.get(B + "/audit", headers=a).json()["events"] if e["action"] == "configured")
    assert "eu" not in str(cfg_event["detail"]) and cfg_event["detail"]["keys"]  # values are not written to the audit log


def test_non_admin_cannot_administer_any_lifecycle_action(client, rig, people):
    assert install(client, people["admin"], rig.package()).status_code == 200
    m = people["member"]["h"]
    for method, path in (("post", "/demo-plugin/enable"), ("post", "/demo-plugin/disable"), ("post", "/demo-plugin/rollback"),
                         ("delete", "/demo-plugin"), ("get", "/audit"), ("get", "/failures"), ("get", "/demo-plugin/logs"), ("get", "/approvals")):
        assert getattr(client, method)(B + path, headers=m).status_code == 403, path
    assert client.get(B + "/installed/demo-plugin", headers=m).status_code == 200      # read-only visibility is allowed
    assert client.post(B + "/demo-plugin/update", headers=m, files=up(rig.package(make_manifest(version="1.2.0"))), data={"granted_permissions": "[]"}).status_code == 403


# ======================================================================= isolation gate stays fail-closed
def test_failing_isolation_gate_blocks_enable_execute_and_is_shown_as_unavailable(client, rig, people):
    a = people["admin"]["h"]
    assert install(client, people["admin"], rig.package()).status_code == 200
    assert client.post(B + "/demo-plugin/enable", headers=a).status_code == 200
    rig.gate.ok = False
    d = client.get(B + "/installed/demo-plugin", headers=a).json()
    assert d["execution"]["available"] is False
    assert any(r["code"] == "isolation_gate" for r in d["execution"]["reasons"])
    assert d["isolation_gate"]["isolation_verified"] is False and "seccomp" in d["isolation_gate"]["failed_checks"]
    r = client.post(B + "/demo-plugin/tools/echo_tool/execute", headers=a, json={"input": {"text": "hi"}})
    assert r.status_code in (403, 503) and rig.backend.calls == 0
    ov = client.get(B + "/overview", headers=a).json()
    assert ov["isolation_gate"]["isolation_verified"] is False and ov["installed"][0]["execution"]["available"] is False
    rig.gate.ok = True
    assert client.post(B + "/demo-plugin/tools/echo_tool/execute", headers=a, json={"input": {"text": "hi"}}).status_code == 200


def test_enable_is_refused_when_gate_fails(client, rig, people):
    a = people["admin"]["h"]
    install(client, people["admin"], rig.package())
    rig.gate.ok = False
    assert client.post(B + "/demo-plugin/enable", headers=a).status_code in (403, 503)
    assert client.get(B + "/installed/demo-plugin", headers=a).json()["status"] == "disabled"


def test_revoked_installed_plugin_is_displayed_blocked_and_execution_refused(client, rig, people):
    a = people["admin"]["h"]
    install(client, people["admin"], rig.package())
    client.post(B + "/demo-plugin/enable", headers=a)
    rig.revoke(revoked_packages=[("demo-plugin", "1.0.0")])
    d = client.get(B + "/installed/demo-plugin", headers=a).json()
    assert d["verification"]["status"] == "failed" and d["verification"]["revoked"] is True
    assert d["execution"]["available"] is False
    r = client.post(B + "/demo-plugin/tools/echo_tool/execute", headers=a, json={"input": {"text": "x"}})
    assert r.status_code == 403 and rig.backend.calls == 0
    assert client.get(B + "/installed/demo-plugin", headers=a).json()["status"] == "disabled"
    assert client.put(B + "/demo-plugin/config", headers=a, json={"config": {}}).status_code in (403, 422)
    assert client.post(B + "/demo-plugin/enable", headers=a).status_code in (403, 422)


def test_on_disk_tampering_is_surfaced_as_failed_verification(client, rig, people):
    a = people["admin"]["h"]
    install(client, people["admin"], rig.package())
    for root, _d, files in os.walk(os.path.join(rig.tmp, "data")):
        for f in files:
            if f.endswith(".lgpkg") or "blob" in root:
                p = os.path.join(root, f)
                with open(p, "ab") as fh:
                    fh.write(b"x")
    d = client.get(B + "/installed/demo-plugin", headers=a).json()
    assert d["verification"]["status"] == "failed" and d["execution"]["available"] is False


# ======================================================================= install requests + approval
def test_member_request_admin_approval_installs_with_audit(client, rig, people):
    m, a = people["member"], people["admin"]
    r = req(client, m, rig.package())
    assert r.status_code == 200, r.text
    rq = r.json()
    assert rq["status"] == "pending" and rq["requested_by"] == m["id"] and rq["expires_at"] > rq["requested_at"]
    assert req(client, people["member2"], rig.package()).status_code == 409                 # duplicate pending request
    assert client.get(B + "/installed", headers=a["h"]).json() == {"plugins": []}           # nothing installed yet
    mine = client.get(B + "/requests", headers=m["h"]).json()["requests"]
    assert [x["id"] for x in mine] == [rq["id"]]
    assert client.get(B + "/requests", headers=people["member2"]["h"]).json()["requests"] == []   # members see only their own
    assert [x["id"] for x in client.get(B + "/requests?status=pending", headers=a["h"]).json()["requests"]] == [rq["id"]]
    ap = client.post(B + "/requests/%s/approve" % rq["id"], headers=a["h"])
    assert ap.status_code == 200, ap.text
    assert ap.json()["request"]["status"] == "approved" and ap.json()["request"]["decided_by"] == a["id"]
    assert ap.json()["plugin"]["status"] == "disabled"                                      # approval installs; it never enables/executes
    assert client.post(B + "/requests/%s/approve" % rq["id"], headers=people["admin2"]["h"]).status_code == 409   # decided exactly once
    actions = [e["action"] for e in client.get(B + "/audit", headers=a["h"]).json()["events"]]
    assert {"install_requested", "install_request_approved", "installed"} <= set(actions)


def test_members_and_requesters_can_never_approve_or_deny(client, rig, people):
    rq = req(client, people["member"], rig.package()).json()
    for who in ("member", "member2"):
        for action in ("approve", "deny"):
            assert client.post(B + "/requests/%s/%s" % (rq["id"], action), headers=people[who]["h"]).status_code == 403, (who, action)
    assert client.get(B + "/requests?status=pending", headers=people["admin"]["h"]).json()["requests"][0]["status"] == "pending"
    refused = [e for e in client.get(B + "/audit", headers=people["admin"]["h"]).json()["events"] if e["action"] == "install_request_decision_refused"]
    assert len(refused) >= 4


def test_admin_cannot_approve_their_own_request(client, rig, people):
    rq = req(client, people["admin"], rig.package()).json()
    r = client.post(B + "/requests/%s/approve" % rq["id"], headers=people["admin"]["h"])
    assert r.status_code == 403 and "own request" in r.json()["detail"]
    assert client.get(B + "/installed", headers=people["admin"]["h"]).json() == {"plugins": []}
    assert client.post(B + "/requests/%s/approve" % rq["id"], headers=people["admin2"]["h"]).status_code == 200


def test_agents_cannot_request_inspect_or_approve_at_service_level(rig):
    agent, agent_admin = Actor("org1", "agent-7", "member", "agent"), Actor("org1", "agent-9", "admin", "agent")
    from app.plugins.runtime.errors import ServiceError
    pkg = rig.package()
    for fn, args in ((rig.svc.request_install, (pkg, ["logs:read"])), (rig.svc.inspect_package, (pkg,))):
        for actor in (agent, agent_admin):
            with pytest.raises(ServiceError) as e:
                fn(actor, *args)
            assert e.value.status == 403
    human = Actor("org1", "h1", "member", "user")
    rq = rig.svc.request_install(human, pkg, ["logs:read"])
    for actor in (agent, agent_admin, human):
        for fn in (rig.svc.approve_request, rig.svc.deny_request):
            with pytest.raises(ServiceError) as e:
                fn(actor, rq["id"])
            assert e.value.status == 403
    # an agent that somehow filed the request still cannot decide it
    assert rig.store.get_request("org1", rq["id"])["status"] == "pending"


def test_deny_cancel_and_blob_release(client, rig, people):
    a, m = people["admin"], people["member"]
    rq = req(client, m, rig.package()).json()
    d = client.post(B + "/requests/%s/deny" % rq["id"], headers=a["h"], json={"note": "not needed"})
    assert d.status_code == 200 and d.json()["status"] == "denied" and d.json()["decision_note"] == "not needed"
    assert not rig.store.blob_referenced(rq["package_sha256"])
    assert client.post(B + "/requests/%s/deny" % rq["id"], headers=a["h"]).status_code == 409
    rq2 = req(client, m, rig.package()).json()                    # a denied plugin can be requested again
    assert client.post(B + "/requests/%s/cancel" % rq2["id"], headers=people["member2"]["h"]).status_code == 403
    c = client.post(B + "/requests/%s/cancel" % rq2["id"], headers=m["h"])
    assert c.status_code == 200 and c.json()["status"] == "cancelled"
    hist = client.get(B + "/requests", headers=a["h"]).json()["requests"]
    assert {x["status"] for x in hist} == {"denied", "cancelled"}
    assert client.post(B + "/requests/%s/deny" % rq["id"], headers=a["h"], json={"note": "x" * 400}).status_code in (409, 422)


def test_approval_can_grant_fewer_but_never_more_permissions(client, rig, people):
    m, a = people["member"], people["admin"]
    mf = make_manifest(extra_perms=[{"name": "incidents:read", "reason": "read incidents"}])
    rq = req(client, m, rig.package(mf), perms=("logs:read", "incidents:read")).json()
    over = client.post(B + "/requests/%s/approve" % rq["id"], headers=a["h"], json={"granted_permissions": ["logs:read", "incidents:read", "logs:write"]})
    assert over.status_code == 422
    fewer = client.post(B + "/requests/%s/approve" % rq["id"], headers=a["h"], json={"granted_permissions": ["logs:read"]})
    assert fewer.status_code == 200 and fewer.json()["plugin"]["granted"]["permissions"] == ["logs:read"]
    d = client.get(B + "/installed/demo-plugin", headers=a["h"]).json()
    assert d["ungranted_permissions"] == ["incidents:read"]


def test_request_cannot_ask_for_undeclared_permissions_or_bad_input(client, rig, people):
    m = people["member"]
    assert req(client, m, rig.package(), perms=("logs:read", "admin:everything")).status_code in (403, 422)
    assert client.post(B + "/requests/install", headers=m["h"], files=up(rig.package()), data={"requested_permissions": "not json"}).status_code == 422
    assert client.post(B + "/requests/install", headers=m["h"], files=up(rig.package()), data={"requested_permissions": '[{"a":1}]'}).status_code == 422
    assert client.post(B + "/requests/install", headers=m["h"], files=up(rig.package()), data={"requested_permissions": "[]", "config": "[]"}).status_code == 422
    assert client.post(B + "/requests/install", headers=m["h"], files=up(rig.package()), data={"requested_permissions": "[]", "config": '{"k":"%s"}' % ("x" * 70000)}).status_code == 422
    assert client.get(B + "/requests?status=bogus", headers=m["h"]).status_code == 422
    assert client.get(B + "/requests", headers=m["h"]).json()["requests"] == []


@pytest.mark.parametrize("kind", ["tampered", "unsigned", "attacker"])
def test_requests_for_bad_packages_are_rejected_and_audited(client, rig, people, kind):
    pkg = {"tampered": rig.tampered, "unsigned": rig.unsigned, "attacker": lambda: rig.package(priv=generate_private_key())}[kind]()
    assert req(client, people["member"], pkg).status_code == 422
    assert client.get(B + "/requests", headers=people["admin"]["h"]).json()["requests"] == []
    assert any(e["action"] == "install_request_rejected" for e in client.get(B + "/audit", headers=people["admin"]["h"]).json()["events"])


def test_revocation_between_request_and_approval_fails_the_approval_closed(client, rig, people):
    rq = req(client, people["member"], rig.package()).json()
    rig.revoke(revoked_publishers=["acme-corp"])
    r = client.post(B + "/requests/%s/approve" % rq["id"], headers=people["admin"]["h"])
    assert r.status_code in (403, 422)
    assert client.get(B + "/installed", headers=people["admin"]["h"]).json() == {"plugins": []}
    got = client.get(B + "/requests", headers=people["admin"]["h"]).json()["requests"][0]
    assert got["status"] == "failed" and "revoked" in got["decision_note"].lower()


def test_requests_expire_and_cannot_be_approved_afterwards(client, rig, people):
    rq = req(client, people["member"], rig.package()).json()
    rig.now[0] += rig.svc.REQUEST_TTL_SECONDS + 1
    r = client.post(B + "/requests/%s/approve" % rq["id"], headers=people["admin"]["h"])
    assert r.status_code == 409
    listing = client.get(B + "/requests", headers=people["admin"]["h"]).json()["requests"]
    assert listing[0]["status"] == "expired"
    assert client.get(B + "/installed", headers=people["admin"]["h"]).json() == {"plugins": []}
    assert not rig.store.blob_referenced(rq["package_sha256"])


def test_approving_when_already_installed_fails_cleanly(client, rig, people):
    rq = req(client, people["member"], rig.package()).json()
    assert install(client, people["admin"], rig.package()).status_code == 200
    r = client.post(B + "/requests/%s/approve" % rq["id"], headers=people["admin2"]["h"])
    assert r.status_code == 409
    assert client.get(B + "/requests", headers=people["admin"]["h"]).json()["requests"][0]["status"] == "failed"


# ======================================================================= organisation isolation
def test_organisation_isolation_everywhere(client, rig, people):
    a, b = people["admin"], people["b_admin"]
    install(client, a, rig.package())
    rq = req(client, people["member"], rig.package(make_manifest(plugin_id="other-plugin"))).json()
    client.post(B + "/demo-plugin/enable", headers=a["h"])
    assert client.get(B + "/installed", headers=b["h"]).json() == {"plugins": []}
    assert client.get(B + "/installed/demo-plugin", headers=b["h"]).status_code == 404
    assert client.get(B + "/overview", headers=b["h"]).json()["installed"] == []
    assert client.get(B + "/requests", headers=b["h"]).json()["requests"] == []
    for action in ("approve", "deny", "cancel"):
        assert client.post(B + "/requests/%s/%s" % (rq["id"], action), headers=b["h"]).status_code == 404
    assert client.get(B + "/audit", headers=b["h"]).json()["events"] == []
    assert client.get(B + "/failures", headers=b["h"]).json() == {"failed_executions": [], "refusals": []}
    for method, path in (("post", "/demo-plugin/enable"), ("post", "/demo-plugin/disable"), ("delete", "/demo-plugin"), ("post", "/demo-plugin/rollback")):
        assert getattr(client, method)(B + path, headers=b["h"]).status_code == 404, path
    assert client.put(B + "/demo-plugin/config", headers=b["h"], json={"config": {}}).status_code == 404
    assert client.post(B + "/demo-plugin/tools/echo_tool/execute", headers=b["h"], json={"input": {"text": "x"}}).status_code == 404
    # B can install the same plugin id independently; A is unaffected
    assert install(client, b, rig.package()).status_code == 200
    assert client.get(B + "/installed/demo-plugin", headers=a["h"]).json()["status"] == "enabled"


# ======================================================================= overview / failures / audit
def test_overview_viewer_role_and_admin_only_fields(client, rig, people):
    mem = client.get(B + "/overview", headers=people["member"]["h"]).json()
    adm = client.get(B + "/overview", headers=people["admin"]["h"]).json()
    assert mem["viewer"] == {"role": "member", "can_administer": False} and adm["viewer"]["can_administer"] is True
    assert "audit_chain" not in mem and "pending_approvals" not in mem
    assert adm["audit_chain"]["intact"] is True and adm["pending_approvals"] == 0


def test_failures_feed_lists_refusals_and_failed_executions(client, rig, people):
    a = people["admin"]["h"]
    install(client, people["admin"], rig.package())
    client.post(B + "/demo-plugin/enable", headers=a)
    rig.backend.result = type(rig.backend.result)(ok=False, output=None, exit_reason="timeout", mode="fake", duration_ms=1, error="timed out")
    client.post(B + "/demo-plugin/tools/echo_tool/execute", headers=a, json={"input": {"text": "x"}})
    req(client, people["member"], rig.tampered())
    f = client.get(B + "/failures", headers=a).json()
    assert f["failed_executions"] and f["failed_executions"][0]["status"] != "succeeded"
    assert any(x["action"] == "install_request_rejected" for x in f["refusals"])
    assert "log_text" not in f["failed_executions"][0]


def test_audit_chain_is_verified_in_overview_after_activity(client, rig, people):
    install(client, people["admin"], rig.package())
    req(client, people["member"], rig.package(make_manifest(plugin_id="second-plug")))
    assert client.get(B + "/overview", headers=people["admin"]["h"]).json()["audit_chain"]["intact"] is True


# ======================================================================= catalogue distinction
def test_catalogue_entries_are_explicitly_metadata_only(client, people):
    items = client.get("/api/v1/plugins/catalog", headers=people["member"]["h"]).json()["plugins"]
    assert items and all(i["entry_type"] == "metadata-only" and i["executable"] is False and i["package_verified"] is False for i in items)


# ======================================================================= real sandbox, end to end over HTTP
def test_real_sandbox_end_to_end_over_http(client, monkeypatch, people):
    from tests.runtime_helpers import gate as real_gate, sandbox_verified
    if not sandbox_verified():
        pytest.skip("host cannot establish the isolation boundary")
    tmp = tempfile.mkdtemp(prefix="lgmkt-real-")
    keys = Keys()
    store = LocalRuntimeStore(os.path.join(tmp, "data"))
    svc = PluginRuntimeService(store, keys.trust, lambda: keys.revocations(), real_gate())
    monkeypatch.setenv("LG_PLUGIN_RUNTIME_ENABLED", "true")
    monkeypatch.setattr(rtconfig, "_service", svc)
    try:
        write_source(os.path.join(tmp, "s"), make_manifest(), {"main.py": ECHO_SRC.encode()})
        pkg = sign_package(build_package(os.path.join(tmp, "s")), keys.pub_priv)
        a = people["admin"]["h"]
        assert install(client, people["admin"], pkg).status_code == 200
        assert client.post(B + "/demo-plugin/enable", headers=a).status_code == 200
        d = client.get(B + "/installed/demo-plugin", headers=a).json()
        assert d["execution"]["available"] is True and d["isolation_gate"]["isolation_verified"] is True
        r = client.post(B + "/demo-plugin/tools/echo_tool/execute", headers=a, json={"input": {"text": "hello"}})
        assert r.status_code == 200, r.text
        assert r.json()["output"] == {"echoed": "HELLO"} and r.json()["output_trust"] == "untrusted-plugin-output"
    finally:
        store.close()
        shutil.rmtree(tmp, ignore_errors=True)
