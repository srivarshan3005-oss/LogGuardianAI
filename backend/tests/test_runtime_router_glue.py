"""Router glue tests WITHOUT FastAPI (not installed here): fastapi/pydantic/app.security are stubbed and the real
route functions in app/routers/plugin_runtime.py are called directly. This verifies actor mapping, fail-closed 503
behaviour, error translation and a whole install->enable->approve->execute flow through the router code.
It is NOT an HTTP-level test; that remains BLOCKED until FastAPI is installed (see test report)."""
import ast
import asyncio
import importlib
import json
import os
import shutil
import sys
import tempfile
import types
import unittest

from app.plugins.runtime import config as rtconfig
from tests.plugin_sec_helpers import Keys
from tests.runtime_helpers import requires_sandbox
from tests.test_runtime_service import ECHO_SRC, Env, make_manifest

ROUTER_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app", "routers", "plugin_runtime.py")


class HTTPException(Exception):
    def __init__(self, status_code, detail=None):
        super().__init__(detail); self.status_code, self.detail = status_code, detail


def install_stubs():
    saved = {k: sys.modules.get(k) for k in ("fastapi", "pydantic", "app.security", "app.routers.plugin_runtime")}
    fastapi = types.ModuleType("fastapi")

    class APIRouter:
        def __init__(self, **kw): self.routes = []
        def _reg(self, method):
            def deco(path, **kw):
                def wrap(fn):
                    self.routes.append((method, path, fn)); return fn
                return wrap
            return deco
        def __getattr__(self, name):
            if name in ("get", "post", "delete", "put"):
                return self._reg(name)
            raise AttributeError(name)
    fastapi.APIRouter = APIRouter
    fastapi.Depends = lambda f=None: ("depends", f)
    fastapi.File = lambda *a, **k: None
    fastapi.Form = lambda default=None, **k: default
    fastapi.UploadFile = object
    fastapi.HTTPException = HTTPException
    pyd = types.ModuleType("pydantic")

    class BaseModel:
        def __init__(self, **kw):
            for k, v in kw.items(): setattr(self, k, v)
    pyd.BaseModel = BaseModel
    pyd.Field = lambda default=None, **k: (k["default_factory"]() if "default_factory" in k else default)
    sec = types.ModuleType("app.security")
    sec.get_current_user_obj = lambda: None
    sys.modules.update({"fastapi": fastapi, "pydantic": pyd, "app.security": sec})
    sys.modules.pop("app.routers.plugin_runtime", None)
    mod = importlib.import_module("app.routers.plugin_runtime")
    return mod, saved


def restore(saved):
    for k, v in saved.items():
        if v is None: sys.modules.pop(k, None)
        else: sys.modules[k] = v


class FakeUpload:
    def __init__(self, data): self.data = data
    async def read(self, n=-1): return self.data[:n] if n >= 0 else self.data


class U:
    def __init__(self, uid, org, role): self.id, self.organization_id, self.role = uid, org, role


class RouterStaticTests(unittest.TestCase):
    """AST checks that do not need any stubs: every route is authenticated and goes through the guarded accessors."""

    def setUp(self):
        with open(ROUTER_PATH) as fh:
            self.tree = ast.parse(fh.read())

    def route_funcs(self):
        out = []
        for n in ast.walk(self.tree):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and any(
                    isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and isinstance(d.func.value, ast.Name)
                    and d.func.value.id == "router" for d in n.decorator_list):
                out.append(n)
        return out

    def test_every_route_requires_authentication(self):
        funcs = self.route_funcs()
        self.assertGreaterEqual(len(funcs), 15)
        for f in funcs:
            src = ast.unparse(f)
            self.assertIn("Depends(get_current_user_obj)", src, f.name)
            self.assertIn("_actor(user)", src, f.name)

    def test_get_service_only_called_inside_guarded_accessor(self):
        calls = [n for n in ast.walk(self.tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "get_service"]
        self.assertEqual(len(calls), 1)

    def test_no_route_trusts_caller_supplied_org_or_role(self):
        for f in self.route_funcs():
            names = {a.arg for a in f.args.args}
            self.assertFalse(names & {"organization_id", "org_id", "role", "actor", "kind"}, f.name)

    def test_main_registers_router_additively(self):
        with open(os.path.join(os.path.dirname(ROUTER_PATH), "..", "main.py")) as fh:
            main = fh.read()
        self.assertIn("app.include_router(plugin_runtime.router)", main)
        self.assertIn("app.include_router(plugins.router)", main)       # existing catalogue router untouched


class RouterGlueTests(unittest.TestCase):
    def setUp(self):
        self.mod, self.saved = install_stubs()
        self.addCleanup(restore, self.saved)
        self.tmp = tempfile.mkdtemp(prefix="lgrouter-"); self.addCleanup(shutil.rmtree, self.tmp, True)
        self._env = {k: os.environ.get(k) for k in ("LG_PLUGIN_RUNTIME_ENABLED", "LG_PLUGIN_DATA_DIR", "LG_PLUGIN_TRUST_STORE",
                                                    "LG_PLUGIN_REVOCATIONS", "LG_PLUGIN_REVOCATION_STATE", "LG_PLUGIN_WORK_ROOT")}
        self.addCleanup(self._restore_env)
        rtconfig.reset_service_for_tests()
        self.addCleanup(rtconfig.reset_service_for_tests)
        self.admin, self.member = U("alice", "org1", "admin"), U("bob", "org1", "member")

    def _restore_env(self):
        for k, v in self._env.items():
            if v is None: os.environ.pop(k, None)
            else: os.environ[k] = v

    def configure(self):
        e = Env(self)
        trust = os.path.join(self.tmp, "trust.json"); e.keys.trust.save(trust)
        rev = os.path.join(self.tmp, "rev.json")
        with open(rev, "wb") as fh:
            from app.plugins.canonical import canonical_json
            from app.plugins.revocation import create_revocation_document
            fh.write(canonical_json(create_revocation_document(e.keys.rev_priv, sequence=1)))
        os.environ.update({"LG_PLUGIN_RUNTIME_ENABLED": "true", "LG_PLUGIN_DATA_DIR": os.path.join(self.tmp, "data"),
                           "LG_PLUGIN_TRUST_STORE": trust, "LG_PLUGIN_REVOCATIONS": rev,
                           "LG_PLUGIN_REVOCATION_STATE": os.path.join(self.tmp, "state.json"),
                           "LG_PLUGIN_WORK_ROOT": os.path.join(self.tmp, "work")})
        rtconfig.reset_service_for_tests()
        return e

    def status_of(self, fn, *a, **k):
        try:
            fn(*a, **k)
        except HTTPException as exc:
            return exc.status_code
        return 200

    def test_disabled_by_default_every_endpoint_503(self):
        os.environ.pop("LG_PLUGIN_RUNTIME_ENABLED", None)
        m = self.mod
        for fn, args in ((m.runtime_status, ()), (m.installed, ()), (m.enable, ("p",)), (m.disable, ("p",)), (m.uninstall, ("p",)),
                         (m.versions, ("p",)), (m.logs, ("p",)), (m.approvals, (None,)), (m.audit, (None,)), (m.rollback, ("p",)),
                         (m.approve, ("a",)), (m.deny, ("a",)), (m.rerun_probe, ())):
            self.assertEqual(self.status_of(fn, *args, user=self.admin), 503, fn.__name__)
        for coro in (m.install(FakeUpload(b"x"), "[]", None, "{}", self.admin), m.update("p", FakeUpload(b"x"), "[]", None, "{}", self.admin)):
            with self.assertRaises(HTTPException) as cm:
                asyncio.run(coro)
            self.assertEqual(cm.exception.status_code, 503)

    def test_enabled_but_unconfigured_is_503_not_500(self):
        os.environ["LG_PLUGIN_RUNTIME_ENABLED"] = "true"
        for k in ("LG_PLUGIN_TRUST_STORE", "LG_PLUGIN_REVOCATIONS"):
            os.environ.pop(k, None)
        rtconfig.reset_service_for_tests()
        self.assertEqual(self.status_of(self.mod.installed, user=self.admin), 503)
        os.environ["LG_PLUGIN_TRUST_STORE"] = os.path.join(self.tmp, "missing.json"); os.environ["LG_PLUGIN_REVOCATIONS"] = "x"
        rtconfig.reset_service_for_tests()
        self.assertEqual(self.status_of(self.mod.installed, user=self.admin), 503)

    def test_org_membership_required(self):
        self.configure()
        for bad in (U("x", None, "admin"), U("x", "", "admin"), U("x", "  ", "member")):
            self.assertEqual(self.status_of(self.mod.installed, user=bad), 403)

    def test_member_cannot_install_or_manage(self):
        e = self.configure()
        pkg = e.package()
        with self.assertRaises(HTTPException) as cm:
            asyncio.run(self.mod.install(FakeUpload(pkg), '["logs:read"]', None, "{}", self.member))
        self.assertEqual(cm.exception.status_code, 403)
        for fn in (self.mod.enable, self.mod.disable, self.mod.uninstall, self.mod.rollback):
            self.assertEqual(self.status_of(fn, "demo-plugin", user=self.member), 403)
        self.assertEqual(self.status_of(self.mod.approvals, None, user=self.member), 403)
        self.assertEqual(self.status_of(self.mod.rerun_probe, user=self.member), 403)

    def test_bad_json_fields_and_garbage_package(self):
        e = self.configure()
        for kw in ({"granted_permissions": "not json"}, {"granted_permissions": "{}"}, {"config": "[]"}, {"granted_hosts": "{}"}):
            args = dict(granted_permissions="[]", granted_hosts=None, config="{}"); args.update(kw)
            with self.assertRaises(HTTPException) as cm:
                asyncio.run(self.mod.install(FakeUpload(e.package()), user=self.admin, **args))
            self.assertEqual(cm.exception.status_code, 422, kw)
        with self.assertRaises(HTTPException) as cm:
            asyncio.run(self.mod.install(FakeUpload(b"junk" * 100), "[]", None, "{}", self.admin))
        self.assertEqual(cm.exception.status_code, 422)

    def test_oversized_upload_is_rejected(self):
        self.configure()
        with self.assertRaises(HTTPException) as cm:
            asyncio.run(self.mod.install(FakeUpload(b"x" * (10 * 1024 * 1024 + 50)), "[]", None, "{}", self.admin))
        self.assertEqual(cm.exception.status_code, 413)

    def test_org_isolation_through_router(self):
        e = self.configure()
        asyncio.run(self.mod.install(FakeUpload(e.package()), '["logs:read"]', None, "{}", self.admin))
        other = U("carol", "org2", "admin")
        self.assertEqual(self.mod.installed(user=other), {"plugins": []})
        self.assertEqual(self.status_of(self.mod.disable, "demo-plugin", user=other), 404)
        self.assertEqual(self.status_of(self.mod.logs, "demo-plugin", user=other), 404)

    @requires_sandbox
    def test_full_flow_through_router_code_in_real_sandbox(self):
        e = self.configure()
        m = make_manifest(approval=True)
        pkg = e.package(m)
        info = asyncio.run(self.mod.install(FakeUpload(pkg), '["logs:read"]', None, "{}", self.admin))
        self.assertEqual(info["status"], "disabled")
        st = self.mod.runtime_status(user=self.member)
        self.assertTrue(st["isolation_verified"]); self.assertEqual(st["backend"], "linux-namespaces")
        self.assertEqual(self.mod.enable("demo-plugin", user=self.admin)["status"], "enabled")
        body = self.mod.ExecuteRequest(input={"text": "hi"}, approval_id=None)
        r1 = self.mod.execute("demo-plugin", "echo_tool", body, user=self.member)
        self.assertEqual(r1["status"], "approval_required")
        self.assertEqual(self.status_of(self.mod.approve, r1["approval_id"], user=self.member), 403)
        self.assertEqual(self.mod.approve(r1["approval_id"], user=self.admin)["status"], "approved")
        r2 = self.mod.execute("demo-plugin", "echo_tool", self.mod.ExecuteRequest(input={"text": "hi"}, approval_id=r1["approval_id"]), user=self.member)
        self.assertEqual((r2["status"], r2["output"]), ("succeeded", {"echoed": "HI"}))
        self.assertEqual(self.status_of(self.mod.execute, "demo-plugin", "echo_tool",
                                        self.mod.ExecuteRequest(input={"text": "hi"}, approval_id=r1["approval_id"]), user=self.member), 403)
        self.assertEqual(len(self.mod.logs("demo-plugin", user=self.admin)["executions"]), 1)
        events = [x["action"] for x in self.mod.audit(None, user=self.admin)["events"]]
        for a in ("installed", "enabled", "approval_requested", "approval_approved", "executed"):
            self.assertIn(a, events)
        self.assertEqual(self.mod.uninstall("demo-plugin", user=self.admin)["uninstalled"], True)


if __name__ == "__main__":
    unittest.main()
