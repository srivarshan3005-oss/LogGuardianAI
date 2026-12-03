"""Manifest v2: strict validation, adversarial input, and v1 backward compatibility."""
import copy
import random
import unittest

from app.plugins import CATALOG, SEMVER_RE, validate_manifest
from app.plugins.errors import ManifestError
from app.plugins.manifest_v2 import (is_platform_compatible, parse_manifest_bytes, summarize,
                                     validate_any, validate_manifest_v2)
from tests.plugin_sec_helpers import manifest


def errs(m):
    return validate_manifest_v2(m)


def has(m, text):
    return any(text in e for e in errs(m))


class ValidManifests(unittest.TestCase):
    def test_minimal_valid(self):
        self.assertEqual(errs(manifest()), [])

    def test_full_featured_valid(self):
        m = manifest(
            category="Developer Tools", license="Apache-2.0", homepage="https://example.org/plugin",
            execution={"mode": "sandboxed", "runtime": "python3.12",
                       "limits": {"cpu_seconds": 5, "memory_mb": 128, "timeout_seconds": 10, "output_kb": 64}},
            entrypoint="main.py",
            capabilities=["read_logs", "tool_provider", "event_subscriber", "emit_webhook"],
            permissions=[{"name": "logs:read", "reason": "r"}, {"name": "webhook:emit", "reason": "r"},
                         {"name": "network:egress", "reason": "r", "hosts": ["api.example.com"]}],
            config_schema={"type": "object", "required": ["token"], "properties": {
                "token": {"type": "string", "secret": True, "maxLength": 100},
                "limit": {"type": "integer", "minimum": 1, "maximum": 10, "default": 5},
                "tags": {"type": "array", "items": {"type": "string"}}}},
            dependencies=[{"id": "other-plugin", "range": ">=1.0.0,<2.0.0"}],
            tools=[{"name": "summarize_logs", "description": "Summarise", "permissions": ["logs:read"],
                    "requires_approval": False,
                    "input_schema": {"type": "object", "properties": {"n": {"type": "integer"}}},
                    "output_schema": {"type": "object", "properties": {"text": {"type": "string"}}}},
                   {"name": "send_alert", "description": "Alert", "permissions": ["webhook:emit"],
                    "requires_approval": True,
                    "input_schema": {"type": "object", "properties": {}},
                    "output_schema": {"type": "object", "properties": {}}}],
            events=["incident.created", "log.batch.received"],
        )
        self.assertEqual(errs(m), [])

    def test_declaring_sandboxed_is_declaration_only_flag(self):
        # validation of the manifest must not imply anything about execution being enabled
        self.assertNotIn("enabled", " ".join(errs(manifest())))


class StructuralRejections(unittest.TestCase):
    def test_non_dict(self):
        for bad in (None, [], "x", 5, True):
            self.assertTrue(errs(bad), bad)

    def test_unknown_top_level_field(self):
        self.assertTrue(has(manifest(evil="x"), "unsupported fields"))

    def test_missing_required(self):
        m = manifest(); del m["publisher"]; del m["compatibility"]
        self.assertTrue(has(m, "publisher is required"))
        self.assertTrue(has(m, "compatibility is required"))

    def test_schema_version_values(self):
        for bad in (1, 3, "2", 2.0, True, None):
            self.assertTrue(has(manifest(schema_version=bad), "schema_version"), bad)

    def test_bad_ids(self):
        for bad in ("../x", "AB", "a", "Upper-case", "a b c", "x" * 65, 5, None, "-abc"):
            self.assertTrue(has(manifest(id=bad), "id must match"), bad)

    def test_bad_versions(self):
        for bad in ("1.0", "01.0.0", "1.0.0.0", "v1.0.0", "1.0.0\\build", 1, "x" * 70):
            self.assertTrue(has(manifest(version=bad), "version"), bad)

    def test_publisher_must_be_object(self):
        self.assertTrue(errs(manifest(publisher="Acme")))
        self.assertTrue(errs(manifest(publisher={"id": "acme-corp"})))
        self.assertTrue(errs(manifest(publisher={"id": "acme-corp", "name": "A", "x": 1})))

    def test_name_description_controls_and_lengths(self):
        self.assertTrue(has(manifest(name="a\x00b"), "name"))
        self.assertTrue(has(manifest(name="a\u202eb"), "name"))      # bidi override (Cf)
        self.assertTrue(has(manifest(name=""), "name"))
        self.assertTrue(has(manifest(name="x" * 121), "name"))
        self.assertTrue(has(manifest(description="x" * 501), "description"))

    def test_homepage(self):
        for bad in ("http://example.org", "javascript:alert(1)", "https://u:p@example.org/",
                    "https://exa mple.org", "ftp://x.org", "https://", 5, "https://é.org"):
            self.assertTrue(has(manifest(homepage=bad), "homepage"), bad)

    def test_license(self):
        self.assertTrue(has(manifest(license="not valid!"), "license"))


class ExecutionRules(unittest.TestCase):
    def test_v1_style_string_execution_rejected(self):
        self.assertTrue(errs(manifest(execution="declarative")))

    def test_bad_mode(self):
        self.assertTrue(has(manifest(execution={"mode": "python"}), "execution.mode"))
        self.assertTrue(has(manifest(execution={"mode": "shell"}), "execution.mode"))

    def sandbox(self, **over):
        ex = {"mode": "sandboxed", "runtime": "python3.12",
              "limits": {"cpu_seconds": 5, "memory_mb": 128, "timeout_seconds": 10, "output_kb": 64}}
        ex.update(over)
        return manifest(execution=ex, entrypoint="main.py")

    def test_sandboxed_requires_runtime_limits_entrypoint(self):
        self.assertEqual(errs(self.sandbox()), [])
        self.assertTrue(has(self.sandbox(runtime="bash"), "execution.runtime"))
        m = self.sandbox(); del m["execution"]["limits"]
        self.assertTrue(has(m, "limits"))
        m = self.sandbox(); del m["entrypoint"]
        self.assertTrue(has(m, "entrypoint"))

    def test_limit_ceilings_and_types(self):
        for k, v in (("cpu_seconds", 61), ("memory_mb", 513), ("timeout_seconds", 0), ("output_kb", 2000)):
            lim = {"cpu_seconds": 5, "memory_mb": 128, "timeout_seconds": 10, "output_kb": 64, k: v}
            self.assertTrue(has(self.sandbox(limits=lim), k), k)
        lim = {"cpu_seconds": True, "memory_mb": 128, "timeout_seconds": 10, "output_kb": 64}
        self.assertTrue(has(self.sandbox(limits=lim), "cpu_seconds"))

    def test_entrypoint_traversal_rejected(self):
        for bad in ("../x.py", "/etc/passwd", "a//b.py", "a/../b.py", "dir/", "..\\x", ""):
            m = self.sandbox(); m["entrypoint"] = bad
            self.assertTrue(has(m, "entrypoint"), bad)

    def test_entrypoint_only_for_sandboxed(self):
        self.assertTrue(has(manifest(entrypoint="main.py"), "entrypoint is only valid"))

    def test_disabled_must_not_declare_capabilities(self):
        self.assertTrue(has(manifest(execution={"mode": "disabled"}), "disabled"))
        self.assertEqual(errs(manifest(execution={"mode": "disabled"}, capabilities=[], permissions=[])), [])


class CapabilityPermissionRules(unittest.TestCase):
    def test_unknown_or_duplicate_capability(self):
        self.assertTrue(has(manifest(capabilities=["host_shell"]), "capabilities"))
        self.assertTrue(has(manifest(capabilities=["read_logs", "read_logs"]), "capabilities"))
        self.assertTrue(has(manifest(capabilities=[{"a": 1}]), "capabilities"))
        self.assertTrue(has(manifest(capabilities="read_logs"), "capabilities"))

    def test_capability_requires_matching_permission(self):
        self.assertTrue(has(manifest(permissions=[]), "requires permission logs:read"))

    def test_unknown_duplicate_permission(self):
        self.assertTrue(has(manifest(permissions=[{"name": "root", "reason": "r"}]), "supported permission"))
        p = {"name": "logs:read", "reason": "r"}
        self.assertTrue(has(manifest(permissions=[p, dict(p)]), "duplicates"))
        self.assertTrue(has(manifest(permissions=["logs:read"]), "must be an object"))

    def test_permission_reason_required(self):
        self.assertTrue(has(manifest(permissions=[{"name": "logs:read", "reason": ""}]), "reason"))
        self.assertTrue(has(manifest(permissions=[{"name": "logs:read"}]), "reason"))

    def net(self, hosts):
        return manifest(permissions=[{"name": "logs:read", "reason": "r"},
                                      {"name": "network:egress", "reason": "r", "hosts": hosts}])

    def test_network_hosts(self):
        self.assertEqual(errs(self.net(["api.example.com"])), [])
        for bad in ([], ["*.example.com"], ["127.0.0.1"], ["localhost"], ["EXAMPLE.com"], ["a.com", "a.com"],
                    ["http://a.com"], ["a.com/path"], [5], ["x" * 300 + ".com"], ["a.com"] * 9):
            self.assertTrue(has(self.net(bad), "hosts"), bad)

    def test_hosts_only_on_network(self):
        self.assertTrue(has(manifest(permissions=[{"name": "logs:read", "reason": "r", "hosts": ["a.com"]}]),
                            "only valid for network:egress"))


class ToolsEventsDepsConfig(unittest.TestCase):
    def tool(self, **over):
        t = {"name": "my_tool", "description": "d", "permissions": ["logs:read"], "requires_approval": False,
             "input_schema": {"type": "object", "properties": {}},
             "output_schema": {"type": "object", "properties": {}}}
        t.update(over)
        return t

    def m(self, tools):
        return manifest(capabilities=["read_logs", "tool_provider"], tools=tools)

    def test_tool_ok_and_requires_capability(self):
        self.assertEqual(errs(self.m([self.tool()])), [])
        self.assertTrue(has(manifest(tools=[self.tool()]), "tool_provider"))

    def test_tool_permissions_subset(self):
        self.assertTrue(has(self.m([self.tool(permissions=["webhook:emit"], requires_approval=True)]), "subset"))

    def test_side_effect_tool_needs_approval(self):
        m = manifest(capabilities=["read_logs", "tool_provider", "emit_webhook"],
                     permissions=[{"name": "logs:read", "reason": "r"}, {"name": "webhook:emit", "reason": "r"}],
                     tools=[self.tool(permissions=["webhook:emit"], requires_approval=False)])
        self.assertTrue(has(m, "requires_approval=true"))

    def test_tool_names_unique_and_valid(self):
        self.assertTrue(has(self.m([self.tool(), self.tool()]), "duplicates"))
        self.assertTrue(has(self.m([self.tool(name="Bad Name")]), "name invalid"))

    def test_tool_schemas_reject_nesting_and_unknown_types(self):
        nested = {"type": "object", "properties": {"a": {"type": "object", "properties": {}}}}
        self.assertTrue(errs(self.m([self.tool(input_schema=nested)])))
        self.assertTrue(errs(self.m([self.tool(input_schema={"type": "object", "properties": {"a": {"type": "null"}}})])))
        self.assertTrue(errs(self.m([self.tool(input_schema={"type": "object", "properties": {"a": {"type": "string", "$ref": "#"}}})])))
        self.assertTrue(errs(self.m([self.tool(output_schema={"type": "array", "properties": {}})])))

    def test_too_many_tools(self):
        tools = [self.tool(name=f"tool_{i:03d}") for i in range(33)]
        self.assertTrue(has(self.m(tools), "at most 32"))

    def test_events(self):
        m = manifest(capabilities=["read_logs", "event_subscriber"], events=["incident.created"])
        self.assertEqual(errs(m), [])
        self.assertTrue(has(manifest(events=["incident.created"]), "event_subscriber"))
        for bad in ("incident", "Incident.Created", "a..b", "a.b.c.d.e", 5):
            self.assertTrue(errs(dict(m, events=[bad])), bad)
        self.assertTrue(errs(dict(m, events=["a.b", "a.b"])))

    def test_dependencies(self):
        self.assertTrue(has(manifest(dependencies=[{"id": "demo-plugin", "range": ">=1.0.0"}]), "itself"))
        self.assertTrue(has(manifest(dependencies=[{"id": "other-one", "range": "latest"}]), "range"))
        self.assertTrue(has(manifest(dependencies=[{"id": "other-one", "range": "^1.0.0"}]), "range"))
        self.assertTrue(has(manifest(dependencies=[{"id": "other-one", "range": ">=1.0.0"},
                                                    {"id": "other-one", "range": "<2.0.0"}]), "duplicates"))
        self.assertTrue(errs(manifest(dependencies=[{"id": "other-one"}])))

    def test_config_schema(self):
        base = {"type": "object", "properties": {"a": {"type": "string"}}}
        self.assertEqual(errs(manifest(config_schema=base)), [])
        bad_default = {"type": "object", "properties": {"a": {"type": "integer", "default": "x"}}}
        self.assertTrue(has(manifest(config_schema=bad_default), "default"))
        secret_default = {"type": "object", "properties": {"a": {"type": "string", "secret": True, "default": "p"}}}
        self.assertTrue(has(manifest(config_schema=secret_default), "secret"))
        self.assertTrue(errs(manifest(config_schema={"type": "object", "properties": {"A": {"type": "string"}}})))
        self.assertTrue(errs(manifest(config_schema={"type": "object", "properties": {}, "required": ["nope"]})))
        self.assertTrue(errs(manifest(config_schema={"type": "object", "properties": {"a": {"type": "string", "enum": [1]}}})))
        self.assertTrue(errs(manifest(config_schema={"type": "object", "properties": {"a": {"type": "boolean", "minimum": 1}}})))

    def test_compatibility(self):
        self.assertTrue(has(manifest(compatibility={"platform_api": "v2"}), "platform_api"))
        self.assertTrue(errs(manifest(compatibility={"platform_api": "v1", "min_platform_version": "x"})))
        self.assertTrue(errs(manifest(compatibility={})))

    def test_platform_compat_helper(self):
        m = manifest(compatibility={"platform_api": "v1", "min_platform_version": "2.1.0"})
        self.assertTrue(is_platform_compatible(m, "2.1.0"))
        self.assertTrue(is_platform_compatible(m, "10.0.0"))
        self.assertFalse(is_platform_compatible(m, "2.0.9"))
        self.assertFalse(is_platform_compatible(m, "garbage"))
        self.assertTrue(is_platform_compatible(manifest(), "0.0.1"))


class ParsingAdversarial(unittest.TestCase):
    def test_parse_ok(self):
        self.assertEqual(parse_manifest_bytes(b'{"a":1}'), {"a": 1})

    def test_duplicate_keys_rejected(self):
        with self.assertRaises(ManifestError):
            parse_manifest_bytes(b'{"id":"aaa","id":"bbb"}')

    def test_nan_infinity_rejected(self):
        for raw in (b'{"a":NaN}', b'{"a":Infinity}', b'{"a":-Infinity}'):
            with self.assertRaises(ManifestError):
                parse_manifest_bytes(raw)

    def test_oversize_rejected(self):
        with self.assertRaises(ManifestError):
            parse_manifest_bytes(b'{"a":"' + b"x" * 70000 + b'"}')

    def test_deep_nesting_rejected(self):
        with self.assertRaises(ManifestError):
            parse_manifest_bytes(b"[" * 5000 + b"]" * 5000)
        with self.assertRaises(ManifestError):
            parse_manifest_bytes(b'{"a":' * 20 + b"1" + b"}" * 20)

    def test_bad_encoding_bom_and_non_object(self):
        for raw in (b"\xff\xfe{}", b"\xef\xbb\xbf{}", b"[]", b'"x"', b"", b"{"):
            with self.assertRaises(ManifestError):
                parse_manifest_bytes(raw)

    def test_fuzz_validator_never_raises(self):
        rnd = random.Random(1234)
        atoms = [None, True, False, 0, -1, 2, 1.5, "", "x", "demo-plugin", "1.0.0", [], {}, "\x00", "a" * 400]

        def gen(depth=0):
            r = rnd.random()
            if depth > 3 or r < 0.4:
                return rnd.choice(atoms)
            if r < 0.7:
                return [gen(depth + 1) for _ in range(rnd.randint(0, 4))]
            return {rnd.choice(["id", "name", "version", "publisher", "execution", "capabilities", "permissions",
                                "tools", "events", "dependencies", "config_schema", "schema_version", "x"]): gen(depth + 1)
                    for _ in range(rnd.randint(0, 6))}
        for _ in range(3000):
            m = gen()
            if isinstance(m, dict):
                m = dict(m, schema_version=2)
            self.assertIsInstance(errs(m), list)
            self.assertIsInstance(validate_any(m), tuple)

    def test_mutating_valid_manifest_is_always_caught_or_valid(self):
        rnd = random.Random(7)
        base = manifest()
        for _ in range(500):
            m = copy.deepcopy(base)
            key = rnd.choice(list(m))
            m[key] = rnd.choice([None, 0, [], {}, "x" * 1000, [[]], {"a": {"b": {}}}, float("inf")])
            self.assertIsInstance(errs(m), list)


class BackwardCompatibility(unittest.TestCase):
    V1 = {"id": "sample-log-reader", "name": "Sample", "version": "1.0.0", "publisher": "Local",
          "execution": "declarative", "capabilities": ["read_logs"], "permissions": ["read logs"]}

    def test_v1_manifest_still_valid_and_dispatched_as_v1(self):
        self.assertEqual(validate_manifest(self.V1), [])
        self.assertEqual(validate_any(self.V1), (1, []))

    def test_v1_invalid_still_invalid(self):
        bad = dict(self.V1, execution="python")
        ver, e = validate_any(bad)
        self.assertEqual(ver, 1)
        self.assertTrue(e)

    def test_all_shipped_catalogue_entries_still_valid(self):
        for item in CATALOG:
            manifest_view = {k: item[k] for k in ("id", "name", "version", "publisher", "execution",
                                                  "capabilities", "permissions", "category", "description", "status")}
            ver, e = validate_any(manifest_view)
            self.assertEqual((ver, e), (1, []), item["id"])

    def test_v2_dispatch(self):
        self.assertEqual(validate_any(manifest()), (2, []))
        ver, e = validate_any(dict(manifest(), schema_version=9))
        self.assertEqual(ver, 2); self.assertTrue(e)

    def test_v1_cannot_smuggle_v2_fields(self):
        self.assertTrue(validate_manifest(dict(self.V1, tools=[])))

    def test_summary_normalises_both_versions(self):
        self.assertEqual(summarize(self.V1)["schema_version"], 1)
        self.assertEqual(summarize(self.V1)["execution_mode"], "declarative")
        s = summarize(manifest())
        self.assertEqual((s["schema_version"], s["publisher"], s["execution_mode"]), (2, "Acme Corp", "declarative"))


class SemverRegression(unittest.TestCase):
    """Regression for the over-escaped '+' in SEMVER_RE found during this audit."""

    def test_build_metadata_accepted(self):
        for v in ("1.0.0+build.5", "1.0.0-rc.1+exp.sha.5114f85", "0.0.0"):
            self.assertTrue(SEMVER_RE.fullmatch(v), v)

    def test_backslash_no_longer_accepted(self):
        for v in ("1.0.0\\build", "1.0.0\\\\x", "1.0.0\\"):
            self.assertFalse(SEMVER_RE.fullmatch(v), v)

    def test_v1_validator_uses_fixed_regex(self):
        v1 = dict(BackwardCompatibility.V1, version="1.0.0+build.5")
        self.assertEqual(validate_manifest(v1), [])
        self.assertTrue(validate_manifest(dict(v1, version="1.0.0\\build")))


if __name__ == "__main__":
    unittest.main()
