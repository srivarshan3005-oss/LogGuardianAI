"""Runtime core (no sandbox needed): policy derivation, frame protocol, schema validation, egress broker."""
import base64
import datetime
import ipaddress
import socket
import ssl
import tempfile
import threading
import unittest

from app.plugins.runtime.egress import EgressBroker, EgressDenied, default_transport, is_public_address
from app.plugins.runtime.errors import PolicyError, ProtocolError
from app.plugins.runtime.policy import (MAX_CPU_SECONDS, MAX_MEMORY_MB, SandboxPolicy, build_policy)
from app.plugins.runtime.protocol import FrameBuffer, decode_payload, encode_frame, validate_against_schema
from tests.plugin_sec_helpers import manifest

LIM = {"cpu_seconds": 5, "memory_mb": 64, "timeout_seconds": 10, "output_kb": 64}


def sandboxed_manifest(**over):
    tool = {"name": "my_tool", "description": "d", "permissions": ["logs:read"], "requires_approval": False,
            "input_schema": {"type": "object", "properties": {"n": {"type": "integer", "minimum": 0, "maximum": 10}}, "required": ["n"]},
            "output_schema": {"type": "object", "properties": {"ok": {"type": "boolean"}}}}
    m = manifest(execution={"mode": "sandboxed", "runtime": "python3.12", "limits": dict(LIM)}, entrypoint="main.py",
                 capabilities=["read_logs", "tool_provider"], tools=[tool])
    m.update(over)
    return m


class PolicyTests(unittest.TestCase):
    def tool(self, m):
        return m["tools"][0]

    def test_basic_policy(self):
        m = sandboxed_manifest()
        p = build_policy(m, self.tool(m), {"logs:read"})
        self.assertEqual((p.cpu_seconds, p.memory_mb, p.timeout_seconds, p.workspace_mb, p.egress_hosts), (5, 64, 10, 0, ()))
        self.assertEqual(p.address_space_bytes, (64 + 160) * 1024 * 1024)

    def test_non_sandboxed_manifest_cannot_run(self):
        for mode in ("declarative", "disabled"):
            m = manifest(execution={"mode": mode})
            with self.assertRaises(PolicyError):
                build_policy(m, {"name": "x", "permissions": []}, set())

    def test_ungranted_permission_denied(self):
        m = sandboxed_manifest()
        with self.assertRaisesRegex(PolicyError, "not granted"):
            build_policy(m, self.tool(m), set())

    def test_tool_permission_not_declared_denied(self):
        m = sandboxed_manifest()
        t = dict(self.tool(m), permissions=["webhook:emit"])
        with self.assertRaisesRegex(PolicyError, "does not declare"):
            build_policy(m, t, {"webhook:emit"})

    def egress_manifest(self):
        m = sandboxed_manifest(capabilities=["read_logs", "tool_provider"],
                               permissions=[{"name": "logs:read", "reason": "r"},
                                            {"name": "network:egress", "reason": "r", "hosts": ["a.example.com", "b.example.com"]}])
        m["tools"][0]["permissions"] = ["logs:read", "network:egress"]
        m["tools"][0]["requires_approval"] = True
        return m

    def test_network_hosts_are_intersection_of_declared_and_granted(self):
        m = self.egress_manifest()
        t = self.tool(m)
        g = {"logs:read", "network:egress"}
        self.assertEqual(build_policy(m, t, g).egress_hosts, ("a.example.com", "b.example.com"))
        self.assertEqual(build_policy(m, t, g, {"a.example.com", "evil.example.org"}).egress_hosts, ("a.example.com",))
        with self.assertRaisesRegex(PolicyError, "no declared hostname"):
            build_policy(m, t, g, {"evil.example.org"})

    def test_no_network_without_permission(self):
        m = sandboxed_manifest()
        self.assertEqual(build_policy(m, self.tool(m), {"logs:read"}).egress_hosts, ())

    def test_workspace_only_with_permission(self):
        m = sandboxed_manifest(permissions=[{"name": "logs:read", "reason": "r"}, {"name": "filesystem:workspace", "reason": "r"}])
        t = dict(self.tool(m), permissions=["logs:read", "filesystem:workspace"], requires_approval=True)
        self.assertGreater(build_policy(m, t, {"logs:read", "filesystem:workspace"}).workspace_mb, 0)
        self.assertEqual(build_policy(sandboxed_manifest(), self.tool(sandboxed_manifest()), {"logs:read"}).workspace_mb, 0)

    def test_ceilings_enforced_even_if_manifest_is_corrupt(self):
        for k, v in (("cpu_seconds", MAX_CPU_SECONDS + 1), ("memory_mb", MAX_MEMORY_MB + 1), ("timeout_seconds", 0)):
            with self.assertRaises(PolicyError):
                SandboxPolicy(plugin_id="x", version="1.0.0", tool="t", **{k: v}).validate()
        with self.assertRaises(PolicyError):
            SandboxPolicy(plugin_id="x", version="1.0.0", tool="t", memory_mb=True).validate()
        with self.assertRaises(PolicyError):
            SandboxPolicy(plugin_id="x", version="1.0.0", tool="t", runtime="node22").validate()


class ProtocolTests(unittest.TestCase):
    def test_roundtrip_and_chunked_feed(self):
        data = encode_frame({"type": "x", "v": [1, 2, 3]}, 1000) + encode_frame({"type": "y"}, 1000)
        fb = FrameBuffer(1000)
        out = []
        for i in range(0, len(data), 3):
            out += fb.feed(data[i:i + 3])
        self.assertEqual(out, [{"type": "x", "v": [1, 2, 3]}, {"type": "y"}])

    def test_oversize_frame_rejected_on_both_ends(self):
        with self.assertRaises(ProtocolError):
            encode_frame({"a": "x" * 2000}, 1000)
        with self.assertRaises(ProtocolError):
            FrameBuffer(100).feed((10 ** 9).to_bytes(4, "big") + b"x")

    def test_garbage_and_non_object_frames(self):
        for raw in (b"\x00\x00\x00\x02[]", b"\x00\x00\x00\x03abc", b"\x00\x00\x00\x04null", b'\x00\x00\x00\x0c{"a":1,"a":2}'):
            with self.assertRaises(ProtocolError):
                FrameBuffer(1000).feed(raw)

    def test_decode_rejects_nan_and_depth(self):
        for raw in (b'{"a":NaN}', b"[" * 500):
            with self.assertRaises(ProtocolError):
                decode_payload(raw, 10000)


class SchemaTests(unittest.TestCase):
    S = {"type": "object", "required": ["n"], "properties": {
        "n": {"type": "integer", "minimum": 0, "maximum": 10},
        "s": {"type": "string", "maxLength": 5}, "e": {"type": "string", "enum": ["a", "b"]},
        "tags": {"type": "array", "items": {"type": "string"}}, "b": {"type": "boolean"}, "f": {"type": "number"}}}

    def ok(self, v):
        validate_against_schema(self.S, v)

    def bad(self, v):
        with self.assertRaises(ProtocolError):
            validate_against_schema(self.S, v)

    def test_valid(self):
        self.ok({"n": 3, "s": "abc", "e": "a", "tags": ["x"], "b": True, "f": 1.5})

    def test_invalid(self):
        for v in ([], "x", None, {}, {"n": "3"}, {"n": True}, {"n": -1}, {"n": 11}, {"n": 1, "s": "toolong"},
                  {"n": 1, "e": "c"}, {"n": 1, "tags": [1]}, {"n": 1, "tags": "x"}, {"n": 1, "extra": 1},
                  {"n": 1, "f": float("inf")}, {"n": 1, "b": 1}, {"n": 1, "tags": ["x"] * 1001}):
            self.bad(v)

    def test_error_messages_do_not_echo_values(self):
        try:
            validate_against_schema(self.S, {"n": "SECRET-VALUE"})
        except ProtocolError as exc:
            self.assertNotIn("SECRET-VALUE", str(exc))


def resolver_for(mapping):
    def r(host, port, type=0):
        if host not in mapping:
            raise socket.gaierror("nx")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, port)) for a in mapping[host]]
    return r


class RecordingTransport:
    def __init__(self, response=b"HTTP/1.0 200 OK\r\nContent-Type: text/plain\r\n\r\nhello"):
        self.calls, self.response = [], response

    def __call__(self, ip, port, host, request, timeout, max_bytes, *a):
        self.calls.append((ip, port, host, request))
        return self.response


class EgressTests(unittest.TestCase):
    def broker(self, hosts=("api.example.com",), mapping=None, **kw):
        self.t = RecordingTransport()
        mapping = mapping if mapping is not None else {"api.example.com": ["93.184.216.34"]}
        return EgressBroker(hosts, resolver=resolver_for(mapping), transport=self.t, **kw)

    def get(self, b, url, **kw):
        return b.handle(dict({"type": "http", "method": "GET", "url": url}, **kw))

    def test_allowed_host_succeeds_and_connects_to_vetted_ip(self):
        b = self.broker()
        r = self.get(b, "https://api.example.com/v1/x?y=1")
        self.assertEqual(r["status"], 200)
        self.assertEqual(base64.b64decode(r["body_b64"]), b"hello")
        ip, port, host, req = self.t.calls[0]
        self.assertEqual((ip, port, host), ("93.184.216.34", 443, "api.example.com"))
        self.assertTrue(req.startswith(b"GET /v1/x?y=1 HTTP/1.0\r\nHost: api.example.com\r\n"))

    def denied(self, b, url, **kw):
        r = self.get(b, url, **kw)
        self.assertEqual(r["type"], "http_error", url)
        self.assertEqual(self.t.calls, [], url)           # no socket was ever attempted
        return r

    def test_unapproved_hostnames(self):
        b = self.broker(mapping={"api.example.com": ["93.184.216.34"], "evil.example.org": ["93.184.216.35"],
                                 "sub.api.example.com": ["93.184.216.36"]})
        for url in ("https://evil.example.org/", "https://sub.api.example.com/", "https://api.example.com.evil.org/",
                    "https://evilapi.example.com/", "https://API.EXAMPLE.COM.evil.org/"):
            self.denied(b, url)

    def test_hostname_case_insensitive_match_only_for_exact_host(self):
        b = self.broker()
        self.assertEqual(self.get(b, "https://API.Example.COM/")["status"], 200)

    def test_scheme_port_credentials_ip_literals(self):
        b = self.broker()
        for url in ("http://api.example.com/", "ftp://api.example.com/", "file:///etc/passwd", "gopher://api.example.com/",
                    "https://api.example.com:8443/", "https://api.example.com:22/", "https://user:pw@api.example.com/",
                    "https://user@api.example.com/", "https://93.184.216.34/", "https://[::1]/", "https://127.0.0.1/",
                    "https://2130706433/", "https://0x7f000001/", "https://localhost/", "//api.example.com/", "api.example.com",
                    "https://api.example.com/\r\nX: y", "https://api.example.com/ x", "https://apí.example.com/", "https://",
                    "https://api.example.com:99999/", "https://api.example.com:abc/", "https://" + "a" * 3000 + ".example.com/"):
            self.denied(b, url)

    def test_dns_rebinding_and_private_resolution(self):
        for addr in ("127.0.0.1", "10.0.0.5", "192.168.1.1", "172.16.5.5", "169.254.169.254", "100.64.0.1", "0.0.0.0",
                     "224.0.0.1", "::1", "fe80::1", "fc00::1", "::ffff:127.0.0.1", "::ffff:10.0.0.1", "2002:7f00:1::1", "255.255.255.255"):
            b = self.broker(mapping={"api.example.com": [addr]})
            self.denied(b, "https://api.example.com/")

    def test_mixed_public_and_private_answers_rejected(self):
        b = self.broker(mapping={"api.example.com": ["93.184.216.34", "10.0.0.1"]})
        self.denied(b, "https://api.example.com/")

    def test_resolution_happens_once_and_ip_is_pinned(self):
        calls = []
        answers = iter([["93.184.216.34"], ["127.0.0.1"]])

        def flip(host, port, type=0):
            calls.append(host)
            return [(socket.AF_INET, 1, 6, "", (a, port)) for a in next(answers)]
        t = RecordingTransport()
        b = EgressBroker(["api.example.com"], resolver=flip, transport=t)
        b.handle({"type": "http", "url": "https://api.example.com/"})
        self.assertEqual(calls, ["api.example.com"])              # a single lookup per request
        self.assertEqual(t.calls[0][0], "93.184.216.34")          # connects to the vetted address, not a re-resolved one

    def test_unresolvable(self):
        self.denied(self.broker(mapping={}), "https://api.example.com/")

    def test_methods_headers_bodies(self):
        b = self.broker()
        for kw in ({"method": "DELETE"}, {"method": "PUT"}, {"method": "CONNECT"}, {"method": "get"}):
            self.denied(b, "https://api.example.com/", **kw)
        for h in ({"Host": "evil"}, {"Cookie": "a"}, {"X-Forwarded-For": "1.1.1.1"}, {"accept": "a\r\nX: y"},
                  {"accept": "x" * 2000}, {"accept": 5}, {str(i): "v" for i in range(40)}, {"Transfer-Encoding": "chunked"}):
            self.denied(b, "https://api.example.com/", headers=h)
        self.denied(b, "https://api.example.com/", method="GET", body_b64=base64.b64encode(b"x").decode())
        self.denied(b, "https://api.example.com/", method="POST", body_b64=base64.b64encode(b"x" * 70000).decode())
        self.denied(b, "https://api.example.com/", method="POST", body_b64="@@@")
        ok = self.get(b, "https://api.example.com/", method="POST", body_b64=base64.b64encode(b"data").decode(),
                      headers={"Content-Type": "application/json"})
        self.assertEqual(ok["status"], 200)
        self.assertIn(b"Content-Length: 4", self.t.calls[-1][3])

    def test_redirects_are_returned_not_followed(self):
        b = self.broker()
        self.t.response = b"HTTP/1.0 302 Found\r\nLocation: http://169.254.169.254/\r\n\r\n"
        r = self.get(b, "https://api.example.com/")
        self.assertEqual(r["status"], 302)
        self.assertEqual(len(self.t.calls), 1)

    def test_call_budget(self):
        b = self.broker(max_calls=2)
        self.assertEqual(self.get(b, "https://api.example.com/")["status"], 200)
        self.assertEqual(self.get(b, "https://api.example.com/")["status"], 200)
        self.assertEqual(self.get(b, "https://api.example.com/")["type"], "http_error")

    def test_malformed_and_oversize_responses(self):
        b = self.broker()
        for resp in (b"garbage", b"HTTP/2 200\r\n\r\nx", b"HTTP/1.0 20 OK\r\n\r\n", b"HTTP/1.0 200 OK\r\n" + b"A: b\r\n" * 100 + b"\r\nx"):
            self.t.response = resp
            self.assertEqual(self.get(b, "https://api.example.com/")["type"], "http_error", resp[:20])
        self.t.response = b"HTTP/1.0 200 OK\r\n\r\n" + b"x" * (300 * 1024)
        self.assertEqual(self.get(b, "https://api.example.com/")["type"], "http_error")

    def test_transport_exceptions_do_not_leak_details(self):
        def boom(*a):
            raise OSError("connect to 10.1.2.3 refused (internal topology)")
        b = EgressBroker(["api.example.com"], resolver=resolver_for({"api.example.com": ["93.184.216.34"]}), transport=boom)
        r = self.get(b, "https://api.example.com/")
        self.assertEqual(r, {"type": "http_error", "error": "request failed"})

    def test_audit_trail(self):
        b = self.broker()
        self.get(b, "https://api.example.com/a")
        self.get(b, "https://evil.example.org/")
        self.assertEqual([e["ok"] for e in b.audit], [True, False])
        self.assertEqual(b.audit[0]["host"], "api.example.com")

    def test_is_public_address(self):
        self.assertTrue(is_public_address("93.184.216.34"))
        self.assertTrue(is_public_address("2606:2800:220:1:248:1893:25c8:1946"))
        for a in ("127.0.0.1", "10.1.1.1", "::1", "garbage", "", "::ffff:192.168.0.1"):
            self.assertFalse(is_public_address(a))


def make_tls_server():
    """Local TLS server with a throw-away CA-less self-signed cert (cryptography is already a dependency)."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "api.example.com")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(minutes=1))
            .not_valid_after(now + datetime.timedelta(hours=1))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("api.example.com")]), critical=False)
            .sign(key, hashes.SHA256()))
    d = tempfile.mkdtemp()
    cf, kf = d + "/c.pem", d + "/k.pem"
    with open(cf, "wb") as fh:
        fh.write(cert.public_bytes(serialization.Encoding.PEM))
    with open(kf, "wb") as fh:
        fh.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    sctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    sctx.load_cert_chain(cf, kf)
    lsock = socket.socket(); lsock.bind(("127.0.0.1", 0)); lsock.listen(4); lsock.settimeout(10)
    seen = []

    def serve():
        try:
            for _ in range(3):
                try:
                    c, _a = lsock.accept()
                except OSError:
                    return
                try:
                    with sctx.wrap_socket(c, server_side=True) as s:
                        req = s.recv(65536); seen.append(req)
                        s.sendall(b"HTTP/1.0 200 OK\r\nContent-Type: application/json\r\n\r\n" + b'{"pong":true}')
                except (ssl.SSLError, OSError):
                    pass
        finally:
            lsock.close()
    threading.Thread(target=serve, daemon=True).start()
    cctx = ssl.create_default_context(cafile=cf)
    return lsock.getsockname()[1], cctx, seen


class RealTlsTransportTests(unittest.TestCase):
    """Exercises the production transport (real sockets + real TLS verification) against a local server."""

    def test_real_tls_roundtrip_and_hostname_verification(self):
        port, cctx, seen = make_tls_server()
        import app.plugins.runtime.egress as eg
        orig = eg.EGRESS_PORT
        eg.EGRESS_PORT = port                       # the local test server cannot listen on 443
        try:
            b = EgressBroker(["api.example.com"], resolver=resolver_for({"api.example.com": ["127.0.0.1"]}),
                             tls_context=cctx, _testing_allow_non_global_ips=True)
            r = b.handle({"type": "http", "url": "https://api.example.com/ping"})
            self.assertEqual(r.get("status"), 200, r)
            self.assertEqual(base64.b64decode(r["body_b64"]), b'{"pong":true}')
            self.assertIn(b"GET /ping HTTP/1.0", seen[0])
            # certificate for another name must fail verification (hostname pinned to the approved name)
            b2 = EgressBroker(["other.example.com"], resolver=resolver_for({"other.example.com": ["127.0.0.1"]}),
                              tls_context=cctx, _testing_allow_non_global_ips=True)
            r2 = b2.handle({"type": "http", "url": "https://other.example.com/ping"})
            self.assertEqual(r2["type"], "http_error")
        finally:
            eg.EGRESS_PORT = orig

    def test_private_addresses_blocked_without_testing_flag_even_with_valid_tls(self):
        port, cctx, seen = make_tls_server()
        b = EgressBroker(["api.example.com"], resolver=resolver_for({"api.example.com": ["127.0.0.1"]}), tls_context=cctx)
        self.assertEqual(b.handle({"type": "http", "url": "https://api.example.com/ping"})["type"], "http_error")
        self.assertEqual(seen, [])


if __name__ == "__main__":
    unittest.main()
