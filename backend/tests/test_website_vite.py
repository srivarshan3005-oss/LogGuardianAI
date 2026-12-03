"""Website Builder: real Vite + React build, AI drafting, and API.

Real: the Vite build, the produced files, execution of the built bundle in jsdom, the network-namespace isolation.
Scripted (logic only): the LLM provider in the drafting tests - the real-model path is in tests/live.
Skipped (BLOCKED) when the toolchain / Node is missing; LG_REQUIRE_SITE_TOOLCHAIN=1 turns that into a failure.
"""
import io
import json
import os
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

from app.ai.chat.registry import CHAT_PROVIDERS
from app.config import settings
from app.services import website_ai as ai
from app.services import website_builder as wb
from app.services import website_vite as wv
from tests.chat_fakes import FakeProvider

ROOT = Path(__file__).resolve().parent.parent
TOOLCHAIN = ROOT / "data" / "site_toolchain"
JSDOM = ROOT.parent / "frontend" / "node_modules" / "jsdom"


@pytest.fixture()
def toolchain(monkeypatch):
    monkeypatch.setattr(settings, "site_toolchain_dir", str(TOOLCHAIN))
    wv._netns_cache.clear()
    st = wv.toolchain_status()
    if not st["available"]:
        msg = "BLOCKED: " + st["reason"]
        if os.environ.get("LG_REQUIRE_SITE_TOOLCHAIN") == "1":
            pytest.fail(msg)
        pytest.skip(msg)
    return st


def spec(**over):
    d = dict(site_title="Acme Co", tagline="We fix things", theme="ocean",
             pages=[dict(slug="home", title="Home", sections=[dict(heading="Welcome", body="Hello\n\nSecond paragraph", bullets=["one", "two & three"])]),
                    dict(slug="about", title="About", sections=[dict(heading="Us", body="Small team.")])])
    d.update(over)
    return wb.SiteSpec.model_validate(d)


def run_in_jsdom(files, page):
    node = shutil.which("node")
    if not node or not JSDOM.is_dir():
        pytest.skip("BLOCKED: jsdom (frontend/node_modules) or node not available")
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        for k, v in files.items():
            p = Path(d) / k
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(v)
        r = subprocess.run([node, str(Path(__file__).parent / "js" / "run_bundle.cjs"), str(JSDOM), d, page],
                           capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, r.stderr
        return json.loads(r.stdout)


# ------------------------------------------------------------------ the real build

def test_real_vite_build_produces_valid_hashed_multipage_site(toolchain):
    r = wv.build(spec())
    assert r["validation"]["valid"], r["validation"]["problems"]
    names = set(r["files"])
    assert {"index.html", "about.html"} <= names
    assert any(re.match(r"assets/main-[\w-]+\.js$", n) for n in names) and any(n.endswith(".css") for n in names)
    assert r["build"]["vite"] == "8.4.0" and r["build"]["react"].startswith("19.")
    html = r["files"]["index.html"].decode()
    assert "./assets/" in html and "/src/main.jsx" not in html            # source entry was replaced by the built asset
    assert "Hello" in html and 'aria-current="page"' in html               # pre-rendered fallback present


import re  # noqa: E402


def test_built_bundle_runs_and_react_output_matches_the_prerendered_html(toolchain):
    r = wv.build(spec())
    out = run_in_jsdom(r["files"], "index.html")
    assert out["errors"] == []
    # What React renders must say the same thing as the no-JS fallback.
    assert out["after"] == out["before"]
    assert "Acme Co" in out["after"] and "two & three" in out["after"]
    assert out["h1"] == 1 and out["navLinks"] == ["index.html", "about.html"] and out["current"] == ["Home"]
    about = run_in_jsdom(r["files"], "about.html")
    assert about["errors"] == [] and about["current"] == ["About"] and "Small team." in about["after"]


HOSTILE = ["</script><script>alert(1)</script>", "<img src=x onerror=alert(1)>", "${process.exit(1)}", "`; rm -rf / #",
           "'; DROP TABLE x;--", '"\\"}]},{"x":"', "{{7*7}}", "\u2028\u2029 \U0001F600 \u202e", "<!-- x -->", "../../etc/passwd"]


def test_hostile_text_stays_data_in_both_the_prerender_and_the_running_app(toolchain):
    for text in HOSTILE:
        s = spec(site_title=text[:80], tagline=text[:150],
                 pages=[dict(slug="home", title="Home", sections=[dict(heading=text[:100], body=text, bullets=[text[:150]])])])
        r = wv.build(s)
        assert r["validation"]["valid"], (text, r["validation"]["problems"])
        html = r["files"]["index.html"].decode()
        # The text may appear as ESCAPED visible text, but never as live markup.
        assert "<script>alert" not in html and "<img src=x" not in html and "<!-- x -->" not in html
        out = run_in_jsdom(r["files"], "index.html")
        assert out["errors"] == [] and out["scriptsInBody"] == 0 and out["onerrorAttrs"] == 0, (text, out)
        assert out["after"] == out["before"], text
        assert not Path(TOOLCHAIN / "builds").exists() or not any((TOOLCHAIN / "builds").iterdir())


def test_build_directory_is_always_cleaned_up(toolchain):
    wv.build(spec())
    b = TOOLCHAIN / "builds"
    assert not b.exists() or list(b.iterdir()) == []


def test_failed_build_is_reported_not_published_and_cleaned_up(toolchain, monkeypatch):
    monkeypatch.setattr(wv, "_vite_config", lambda files: "this is not javascript (((")
    with pytest.raises(wv.BuildError) as ei:
        wv.build(spec())
    assert ei.value.status == 422 and ei.value.detail
    b = TOOLCHAIN / "builds"
    assert not b.exists() or list(b.iterdir()) == []


def test_concurrency_cap_returns_busy_instead_of_queueing_forever(toolchain):
    held = [wv._sem.acquire(blocking=False) for _ in range(wv.MAX_CONCURRENT_BUILDS)]
    try:
        with pytest.raises(wv.BuildError) as ei:
            wv.build(spec())
        assert ei.value.status == 503 and "busy" in ei.value.message
    finally:
        for h in held:
            if h:
                wv._sem.release()


@pytest.mark.skipif(not os.sys.platform.startswith("linux"), reason="network namespace isolation is Linux-only")
def test_build_subprocess_really_has_no_network(toolchain):
    """Proves the isolation wrapper does what we claim: the same node snippet reaches a local port on the host
    but not from inside the namespace the builder uses."""
    import socket
    import threading
    srv = socket.socket(); srv.bind(("127.0.0.1", 0)); srv.listen(5); port = srv.getsockname()[1]
    threading.Thread(target=lambda: [srv.accept()[0].close() for _ in range(2)], daemon=True).start()
    js = f"const s=require('net').connect({port},'127.0.0.1');s.on('connect',()=>{{console.log('REACHED');process.exit(0)}});s.on('error',()=>{{console.log('BLOCKED');process.exit(0)}})"
    node, unshare = shutil.which("node"), shutil.which("unshare")
    host = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=20).stdout.strip()
    iso = subprocess.run([unshare, "-Urn", node, "-e", js], capture_output=True, text=True, timeout=20).stdout.strip()
    srv.close()
    assert host == "REACHED" and iso == "BLOCKED"
    assert toolchain["network_isolation"] is True


# ------------------------------------------------------------------ validate_dist (pure logic, no toolchain)

GOOD = (b'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
        b'<meta http-equiv="Content-Security-Policy" content="default-src \'self\'"><title>T</title></head>'
        b'<body><header><h1>H</h1><nav aria-label="Main"><a href="b.html">b</a></nav></header></body></html>')


def test_validate_dist_accepts_a_good_page_and_rejects_each_defect():
    files = {"a.html": GOOD, "b.html": GOOD}
    assert wv.validate_dist(files)["valid"]
    bad = {
        "external script": GOOD.replace(b"</head>", b'<script src="https://evil.example/x.js"></script></head>'),
        "broken link": GOOD.replace(b'href="b.html"', b'href="nope.html"'),
        "no h1": GOOD.replace(b"<h1>H</h1>", b""),
        "two h1": GOOD.replace(b"<h1>H</h1>", b"<h1>H</h1><h1>I</h1>"),
        "no lang": GOOD.replace(b' lang="en"', b""),
        "no csp": GOOD.replace(b'<meta http-equiv="Content-Security-Policy" content="default-src \'self\'">', b""),
        "empty title": GOOD.replace(b"<title>T</title>", b"<title></title>"),
        "unnamed nav": GOOD.replace(b' aria-label="Main"', b""),
        "img no alt": GOOD.replace(b"</header>", b'<img src="x.png"></header>'),
        "unclosed": GOOD.replace(b"</header>", b""),
    }
    for name, html in bad.items():
        r = wv.validate_dist({"a.html": html, "b.html": GOOD, "x.png": b"x"})
        assert not r["valid"], name
    css = wv.validate_dist({"a.html": GOOD, "b.html": GOOD, "s.css": b"@import url('https://x.example/a.css');"})
    assert not css["valid"] and any("CSS" in p for p in css["problems"])


# ------------------------------------------------------------------ AI drafting (scripted provider: logic only)

VALID = {"site_title": "Bakery", "theme": "light",
         "pages": [{"slug": "home", "title": "Home", "sections": [{"heading": "Welcome", "body": "Fresh bread."}]}]}


@pytest.fixture()
def llm(monkeypatch):
    p = FakeProvider("sitellm", kind="local", scripts=[["```json\n" + json.dumps(VALID) + "\n```"]])
    monkeypatch.setitem(CHAT_PROVIDERS, "sitellm", p)
    monkeypatch.setattr(settings, "ai_chat_provider_order", ["sitellm"])
    return p


def _draft(client, h, prompt="A small bakery site", **kw):
    from app.rate_limit import limiter
    limiter.reset()
    return client.post("/api/v1/website-builder/draft", headers=h, json={"prompt": prompt, **kw})


def test_extract_json_handles_fences_chatter_and_braces_inside_strings():
    assert ai.extract_json('Sure! ```json\n{"a": "x}y", "b": {"c": 1}}\n``` hope it helps') == {"a": "x}y", "b": {"c": 1}}
    for bad in ("no json", '{"a": 1', "[1,2]"):
        with pytest.raises(ValueError):
            ai.extract_json(bad)


def test_valid_draft_is_returned_as_a_reviewable_spec(client, auth_headers, llm):
    r = _draft(client, auth_headers[0])
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["valid"] and j["spec"]["site_title"] == "Bakery" and j["attempts"] == 1 and j["provider"] == "sitellm"
    wb.SiteSpec.model_validate(j["spec"])                              # exactly the schema the generators accept
    assert "<request>" in llm.calls[0]["messages"][0].content


def test_invalid_draft_gets_one_repair_attempt_then_is_rejected(client, auth_headers, llm):
    llm.scripts = [['{"site_title": "X", "theme": "neon", "pages": []}'], ['{"site_title": "X", "theme": "neon", "pages": []}']]
    j = _draft(client, auth_headers[0]).json()
    assert j["available"] and j["valid"] is False and j["attempts"] == 2 and j["errors"] and "spec" not in j
    assert len(llm.calls) == 2 and "rejected by validation" in llm.calls[1]["messages"][-1].content


def test_repair_attempt_can_succeed(client, auth_headers, llm):
    llm.scripts = [['{"site_title": "X"}'], [json.dumps(VALID)]]
    j = _draft(client, auth_headers[0]).json()
    assert j["valid"] and j["attempts"] == 2


def test_model_cannot_smuggle_html_or_extra_keys_into_a_spec(client, auth_headers, llm):
    evil = dict(VALID, script="<script>alert(1)</script>")
    llm.scripts = [[json.dumps(evil)], [json.dumps(evil)]]
    assert _draft(client, auth_headers[0]).json()["valid"] is False           # extra="forbid"
    page = {"slug": "../../x", "title": "t", "sections": [{"heading": "h"}]}
    llm.scripts = [[json.dumps(dict(VALID, pages=[page]))]] * 2
    assert _draft(client, auth_headers[0]).json()["valid"] is False           # slug pattern


def test_draft_without_a_provider_degrades_gracefully(client, auth_headers, monkeypatch):
    monkeypatch.setattr(settings, "ai_chat_provider_order", ["nonexistent"])
    j = _draft(client, auth_headers[0]).json()
    assert j["available"] is False and j["reason"]


def test_draft_input_limits_and_auth(client, auth_headers, llm):
    assert _draft(client, auth_headers[0], prompt="x" * 1501).status_code == 422
    assert _draft(client, auth_headers[0], prompt="ab").status_code == 422
    assert client.post("/api/v1/website-builder/draft", json={"prompt": "a bakery"}).status_code == 401


# ------------------------------------------------------------------ API

def _spec_json():
    return spec().model_dump()


def test_capabilities_reports_real_toolchain_state(client, auth_headers, toolchain):
    j = client.get("/api/v1/website-builder/capabilities", headers=auth_headers[0]).json()
    assert j["vite_react_build"]["available"] and j["vite_react_build"]["vite"] == "8.4.0"


def test_build_api_end_to_end_and_zip_is_a_real_servable_site(client, auth_headers, toolchain):
    from app.rate_limit import limiter
    limiter.reset()
    h = auth_headers[0]
    r = client.post("/api/v1/website-builder/build", headers=h, json=_spec_json())
    assert r.status_code == 200, r.text
    assert r.json()["validation"]["valid"] and {f["path"] for f in r.json()["files"]} >= {"index.html", "about.html"}
    limiter.reset()
    z = client.post("/api/v1/website-builder/build/download", headers=h, json=_spec_json())
    assert z.status_code == 200 and z.headers["content-type"] == "application/zip"
    names = zipfile.ZipFile(io.BytesIO(z.content)).namelist()
    assert "index.html" in names and "README.md" in names and any(n.startswith("assets/") for n in names)


def test_build_api_rejects_bad_specs_and_anonymous_callers(client, auth_headers, toolchain):
    assert client.post("/api/v1/website-builder/build", json=_spec_json()).status_code == 401
    bad = _spec_json(); bad["pages"][0]["slug"] = "../x"
    assert client.post("/api/v1/website-builder/build", headers=auth_headers[0], json=bad).status_code == 422


def test_build_api_is_a_clear_503_when_toolchain_is_missing(client, auth_headers, monkeypatch):
    monkeypatch.setattr(settings, "site_toolchain_dir", "/nonexistent/toolchain")
    from app.rate_limit import limiter
    limiter.reset()
    r = client.post("/api/v1/website-builder/build", headers=auth_headers[0], json=_spec_json())
    assert r.status_code == 503 and "toolchain" in r.json()["detail"].lower()
