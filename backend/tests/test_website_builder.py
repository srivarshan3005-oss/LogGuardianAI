import io
import zipfile

import pytest
from pydantic import ValidationError

from app.services import website_builder as wb

SPEC = {"site_title": "Acme", "tagline": "We build", "theme": "ocean", "pages": [
    {"slug": "home", "title": "Home", "sections": [{"heading": "Hi", "body": "Line1\n\nLine2", "bullets": ["a", "b"]}]},
    {"slug": "about-us", "title": "About", "sections": [{"heading": "Who", "body": "We."}]}]}


def build(spec=SPEC):
    s = wb.SiteSpec(**spec)
    return wb.generate(s)


def test_structure_and_validation_pass():
    files = build()
    assert set(files) == {"index.html", "about-us.html", "styles.css", "README.md"}
    v = wb.validate(files)
    assert v["valid"] is True and v["problems"] == []
    assert 'aria-current="page"' in files["index.html"] and 'href="about-us.html"' in files["index.html"]
    assert "<li>a</li>" in files["index.html"] and files["index.html"].count("<p>") == 3  # tagline + 2 paragraphs


def test_all_user_text_is_escaped():
    spec = {**SPEC, "site_title": "<script>alert(1)</script>",
            "pages": [{"slug": "home", "title": "T\"><img src=x onerror=1>", "sections": [
                {"heading": "<b>x</b>", "body": "<script>evil()</script>", "bullets": ["<i>"]}]}]}
    files = build(spec)
    h = files["index.html"]
    assert "<script>" not in h and "onerror=1>" not in h.replace("&gt;", "") or "<img" not in h
    assert "&lt;script&gt;" in h and wb.validate(files)["valid"]


def test_validator_detects_broken_links_external_resources_and_bad_markup():
    files = build()
    broken = dict(files); broken["index.html"] = files["index.html"].replace('href="about-us.html"', 'href="missing.html"')
    assert any("broken internal link" in p for p in wb.validate(broken)["problems"])
    ext = dict(files); ext["index.html"] = files["index.html"].replace("</body>", '<a href="https://evil.test/x">x</a></body>')
    assert any("external" in p for p in wb.validate(ext)["problems"])
    bad = dict(files); bad["index.html"] = files["index.html"].replace("</section>", "", 1)
    assert not wb.validate(bad)["valid"]


@pytest.mark.parametrize("patch", [
    {"theme": "neon"},
    {"pages": []},
    {"unexpected": 1},
    {"pages": [{"slug": "Bad Slug", "title": "t", "sections": [{"heading": "h"}]}]},
    {"pages": [{"slug": "a", "title": "t", "sections": [{"heading": "h"}]}, {"slug": "a", "title": "u", "sections": [{"heading": "h"}]}]},
    {"pages": [{"slug": "../etc", "title": "t", "sections": [{"heading": "h"}]}]},
    {"pages": [{"slug": "a", "title": "t", "sections": [{"heading": "h", "bullets": ["x" * 201]}]}]},
])
def test_spec_validation_rejects(patch):
    with pytest.raises(ValidationError):
        wb.SiteSpec(**{**SPEC, **patch})


def test_zip_is_reproducible_and_complete():
    a, b = wb.to_zip(build()), wb.to_zip(build())
    assert a == b
    with zipfile.ZipFile(io.BytesIO(a)) as z:
        assert z.testzip() is None and "index.html" in z.namelist()
        assert all(".." not in n and not n.startswith("/") for n in z.namelist())


def test_size_limit(monkeypatch):
    monkeypatch.setattr(wb, "MAX_TOTAL_BYTES", 500)
    with pytest.raises(ValueError):
        build()


def test_api_requires_auth_and_generates(client, auth_headers):
    assert client.post("/api/v1/website-builder/generate", json=SPEC).status_code in (401, 403)
    headers = auth_headers[0] if isinstance(auth_headers, tuple) else auth_headers
    r = client.post("/api/v1/website-builder/generate", json=SPEC, headers=headers)
    assert r.status_code == 200 and r.json()["validation"]["valid"] is True
    assert "No AI model" in r.json()["method"] or "no AI model" in r.json()["method"]
    r = client.post("/api/v1/website-builder/download", json=SPEC, headers=headers)
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert zipfile.ZipFile(io.BytesIO(r.content)).testzip() is None
    assert client.post("/api/v1/website-builder/generate", json={**SPEC, "theme": "x"}, headers=headers).status_code == 422
