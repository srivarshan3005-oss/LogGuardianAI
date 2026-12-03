from app.plugins import validate_manifest

def valid():
    return {"id":"sample-log-reader","name":"Sample Reader","version":"1.0.0","publisher":"Local","execution":"declarative","capabilities":["read_logs"],"permissions":["read logs"]}

def test_manifest_accepts_supported_declarative_plugin():
    assert validate_manifest(valid()) == []

def test_manifest_rejects_arbitrary_execution():
    m=valid(); m["execution"]="python"
    assert any("execution" in e for e in validate_manifest(m))

def test_manifest_rejects_unknown_capability():
    m=valid(); m["capabilities"]=["host_shell"]
    assert any("capabilities" in e for e in validate_manifest(m))

def test_manifest_rejects_invalid_identifier():
    m=valid(); m["id"]="../unsafe"
    assert any("id" in e for e in validate_manifest(m))

def test_manifest_requires_metadata():
    assert len(validate_manifest({})) >= 3


def test_manifest_rejects_malformed_unhashable_capability_without_crashing():
    m = valid()
    m["capabilities"] = [{"unexpected": "object"}]
    assert validate_manifest(m)


def test_manifest_rejects_invalid_semver_and_oversized_fields():
    m = valid()
    m["version"] = "latest"
    m["description"] = "x" * 501
    assert any("version" in e for e in validate_manifest(m))
    assert any("description" in e for e in validate_manifest(m))


def test_manifest_rejects_duplicate_and_oversized_permissions():
    m = valid()
    m["permissions"] = ["read logs", "read logs"]
    assert any("permissions" in e for e in validate_manifest(m))
    m["permissions"] = ["x" * 161]
    assert any("permissions" in e for e in validate_manifest(m))


def test_manifest_rejects_unknown_fields_and_api_versions():
    m = valid()
    m["shell_command"] = "echo unsafe"
    m["api_compatibility"] = "v99"
    errors = validate_manifest(m)
    assert any("unsupported manifest fields" in e for e in errors)
    assert any("api_compatibility" in e for e in errors)


def test_catalogue_entries_all_pass_strict_validation():
    from app.plugins import CATALOG
    assert all(validate_manifest(item) == [] for item in CATALOG)
