"""Sandbox bootstrap. Runs as the unprivileged plugin process inside the isolation boundary.

Order matters: (1) detach protocol pipes from stdio so plugin prints cannot corrupt frames,
(2) read the init frame, (3) install seccomp - and refuse to continue if that fails,
(4) only then import and run plugin code.
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

PROTO_IN = os.dup(0)
PROTO_OUT = os.dup(1)
_null = os.open("/dev/null", os.O_RDONLY)
os.dup2(_null, 0)
os.dup2(2, 1)                    # plugin stdout -> captured/truncated log stream
os.close(_null)
HDR = struct.Struct(">I")
MAX_INIT = 512 * 1024
MAX_OUT = 64 * 1024


def _read_exact(n):
    buf = b""
    while len(buf) < n:
        chunk = os.read(PROTO_IN, n - len(buf))
        if not chunk:
            raise EOFError("host closed channel")
        buf += chunk
    return buf


def recv_frame(limit):
    (n,) = HDR.unpack(_read_exact(HDR.size))
    if n > limit:
        raise ValueError("frame too large")
    return json.loads(_read_exact(n).decode("utf-8"))


def send_frame(obj, limit=None):
    raw = json.dumps(obj, separators=(",", ":"), allow_nan=False, ensure_ascii=True).encode("ascii")
    if limit is not None and len(raw) > limit:
        raise ValueError("output exceeds limit")
    data = HDR.pack(len(raw)) + raw
    while data:
        data = data[os.write(PROTO_OUT, data):]


class Channel:
    def call(self, frame):
        send_frame(frame, 128 * 1024)
        return recv_frame(512 * 1024)


def main():
    global MAX_OUT
    init = recv_frame(MAX_INIT)
    MAX_OUT = int(init["max_out"])
    try:
        import seccomp_filter
        seccomp_filter.install()
    except BaseException as exc:                       # fail closed: never run without the filter
        send_frame({"type": "error", "error": "sandbox_setup_failed: %s" % type(exc).__name__})
        os._exit(70)
    try:
        import importlib.util
        import lg_plugin
        lg_plugin._channel = Channel()
        root = "/plugin/files"
        path = os.path.realpath(os.path.join(root, init["entrypoint"]))
        if not path.startswith(root + "/"):
            raise ValueError("entrypoint outside plugin directory")
        sys.path.insert(0, root)
        spec = importlib.util.spec_from_file_location("plugin_main", path)
        if spec is None or spec.loader is None:
            raise ValueError("entrypoint cannot be loaded")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        out = mod.handle(init["tool"], init["input"], init["ctx"])
        if not isinstance(out, dict):
            raise TypeError("handle() must return a dict")
        send_frame({"type": "result", "output": out}, MAX_OUT)
        os._exit(0)
    except BaseException as exc:
        try:
            send_frame({"type": "error", "error": ("%s: %s" % (type(exc).__name__, str(exc)))[:300]})
        finally:
            os._exit(1)


main()
