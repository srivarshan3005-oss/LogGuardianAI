"""Step 3 - pins the exact response fields the React marketplace UI reads (frontend/src/pages/marketplace/*).

If a backend change renames or drops one of these fields the UI would silently show blanks or wrong state, so this
test fails first. It uses the real FastAPI app, real PostgreSQL users and real signed packages (same rig as the API tests)."""
import json

from tests.test_plugin_marketplace_api import B, install, people, req, rig, up  # noqa: F401  (fixtures + helpers)
from tests.test_runtime_service import make_manifest


def has(d, *keys):
    missing = [k for k in keys if k not in d]
    assert not missing, "response is missing UI-consumed fields %s in %s" % (missing, sorted(d))


def test_catalogue_entries_carry_the_flags_the_ui_uses(client, people):
    j = client.get("/api/v1/plugins/catalog", headers=people["member"]["h"]).json()
    has(j, "plugins", "execution_policy")
    for p in j["plugins"]:
        has(p, "id", "name", "version", "publisher", "category", "description", "capabilities", "permissions")
        assert p["entry_type"] == "metadata-only" and p["executable"] is False and p["package_verified"] is False


def test_inspect_overview_request_detail_and_audit_contracts(client, rig, people):
    m, a = people["member"], people["admin"]
    pkg = rig.package(make_manifest(extra_perms=[{"name": "network:egress", "reason": "call api", "hosts": ["api.example.com"]}]))

    insp = client.post(B + "/inspect", headers=m["h"], files=up(pkg)).json()
    has(insp, "eligible", "package_sha256", "verification", "manifest", "blockers", "installed", "isolation_gate", "note")
    has(insp["verification"], "status", "code", "message", "revoked", "warnings", "checks", "package_sha256", "key_id",
        "publisher_id", "publisher_name", "file_count", "revocation_checked")
    for c in insp["verification"]["checks"]:
        has(c, "id", "label", "status")
    mf = insp["manifest"]
    has(mf, "id", "name", "version", "description", "category", "publisher", "permissions", "tools", "dependencies",
        "config_schema", "compatibility", "execution")
    for p in mf["permissions"]:
        has(p, "name", "reason", "hosts", "sensitive")
    has(mf["compatibility"], "min_platform_version", "platform_version", "compatible")
    has(mf["execution"], "mode")
    has(insp["isolation_gate"], "available", "isolation_verified", "mode", "backend", "reason")

    failed = client.post(B + "/inspect", headers=m["h"], files=up(rig.tampered())).json()
    assert failed["eligible"] is False and failed["manifest"] is None and failed["verification"]["status"] == "failed"
    assert failed["blockers"] and all(c["status"] in ("pass", "fail", "not_evaluated", "unavailable") for c in failed["verification"]["checks"])

    r = req(client, m, pkg, perms=("logs:read",))
    assert r.status_code == 200, r.text
    rq = r.json()
    has(rq, "id", "plugin_id", "version", "status", "requested_by", "requested_at", "expires_at", "package_sha256", "requested")
    has(rq["requested"], "permissions", "hosts", "config")
    listed = client.get(B + "/requests", headers=m["h"]).json()
    assert [x["id"] for x in listed["requests"]] == [rq["id"]]

    ov_member = client.get(B + "/overview", headers=m["h"]).json()
    has(ov_member, "viewer", "isolation_gate", "installed", "pending_requests", "execution_policy")
    assert ov_member["viewer"] == {"role": "member", "can_administer": False} and "audit_chain" not in ov_member
    ov_admin = client.get(B + "/overview", headers=a["h"]).json()
    assert ov_admin["viewer"]["can_administer"] is True
    has(ov_admin, "pending_approvals", "audit_chain")
    has(ov_admin["audit_chain"], "intact", "detail")

    assert install(client, a, rig.package()).status_code == 200
    ov = client.get(B + "/overview", headers=a["h"]).json()
    for p in ov["installed"]:
        has(p, "plugin_id", "name", "active_version", "status", "publisher_id", "verification", "execution")
        has(p["verification"], "status", "code", "message", "checks", "revoked")
        has(p["execution"], "available", "reasons")
    pid = ov["installed"][0]["plugin_id"]

    d = client.get(B + "/installed/" + pid, headers=a["h"]).json()
    has(d, "plugin_id", "name", "active_version", "previous_version", "status", "status_reason", "granted", "publisher_id", "key_id",
        "package_sha256", "config", "manifest", "verification", "ungranted_permissions", "execution", "isolation_gate", "versions",
        "can_rollback", "updated_at", "updated_by")
    has(d["granted"], "permissions", "hosts")
    for v in d["versions"]:
        has(v, "version", "sha256", "active", "previous")
    has(client.get(B + "/" + pid + "/versions", headers=a["h"]).json()["versions"][0], "version", "sha256", "publisher_id", "key_id", "installed_at")
    assert "executions" in client.get(B + "/" + pid + "/logs", headers=a["h"]).json()
    fl = client.get(B + "/failures", headers=a["h"]).json()
    has(fl, "failed_executions", "refusals")

    events = client.get(B + "/audit", headers=a["h"]).json()["events"]
    assert events
    for e in events:
        has(e, "seq", "ts", "actor", "actor_kind", "action", "plugin_id", "detail")


def test_tool_approval_contract_and_decisions(client, rig, people):
    """Fields read by the Security & audit > Tool-call approvals panel, against the real API (real PostgreSQL users, signed package)."""
    a, m = people["admin"], people["member"]
    assert install(client, a, rig.package(make_manifest(approval=True))).status_code == 200
    assert client.post(B + "/demo-plugin/enable", headers=a["h"]).json()["status"] == "enabled"
    first = client.post(B + "/demo-plugin/tools/echo_tool/execute", headers=m["h"], json={"input": {"text": "hi"}})
    assert first.status_code == 200 and first.json()["status"] == "approval_required"   # nothing ran
    second = client.post(B + "/demo-plugin/tools/echo_tool/execute", headers=m["h"], json={"input": {"text": "again"}})
    assert second.json()["status"] == "approval_required"

    listed = client.get(B + "/approvals", headers=a["h"], params={"status": "pending"}).json()["approvals"]
    assert len(listed) >= 2
    for ap in listed:
        has(ap, "id", "plugin_id", "version", "package_sha256", "tool", "input_sha256", "requested_by", "requested_kind",
            "requested_at", "expires_at", "status", "decided_by", "decided_at")
        assert ap["status"] == "pending" and ap["decided_by"] is None
    assert client.get(B + "/approvals", headers=m["h"]).status_code == 403            # members cannot see or decide approvals

    ok = client.post(B + "/approvals/%s/approve" % first.json()["approval_id"], headers=a["h"])
    assert ok.status_code == 200 and ok.json() == {"approval_id": first.json()["approval_id"], "status": "approved"}
    no = client.post(B + "/approvals/%s/deny" % second.json()["approval_id"], headers=a["h"])
    assert no.status_code == 200 and no.json()["status"] == "denied"
    again = client.post(B + "/approvals/%s/approve" % first.json()["approval_id"], headers=a["h"])
    assert again.status_code == 409 and "not pending" in again.json()["detail"]        # the UI shows this detail verbatim
    assert client.post(B + "/approvals/%s/approve" % second.json()["approval_id"], headers=m["h"]).status_code == 403
    decided = client.get(B + "/approvals", headers=a["h"], params={"status": "approved"}).json()["approvals"]
    assert decided and decided[0]["decided_by"] == a["id"]
