import io, zipfile
from pathlib import Path
import pytest
from app.services.coding_projects import extract_zip, index_project, run_docker

def archive(entries):
    b=io.BytesIO()
    with zipfile.ZipFile(b,"w") as z:
        for name,data in entries.items(): z.writestr(name,data)
    return b.getvalue()

def test_import_indexes_python_and_test(tmp_path):
    root=tmp_path/"project"
    result=extract_zip(archive({"demo/main.py":"def broken(:\n    pass\n","demo/tests/test_main.py":"def test_ok(): pass\n","demo/requirements.txt":"pytest"}),root)
    assert result["languages"]["Python"] == 2
    assert "tests/test_main.py" in result["tests"]
    assert result["findings"][0]["line_number"] == 1
    assert result["findings"][0]["confirmed"] is True

def test_archive_slip_rejected(tmp_path):
    with pytest.raises(ValueError, match="Unsafe archive path"):
        extract_zip(archive({"../outside.txt":"bad"}),tmp_path/"bad")
    assert not (tmp_path/"outside.txt").exists()

def test_symlink_archive_rejected(tmp_path):
    b=io.BytesIO()
    with zipfile.ZipFile(b,"w") as z:
        info=zipfile.ZipInfo("link"); info.create_system=3; info.external_attr=(0o120777 << 16); z.writestr(info,"../../etc/passwd")
    with pytest.raises(ValueError, match="Symbolic links"):
        extract_zip(b.getvalue(),tmp_path/"link")

def test_unapproved_command_rejected(tmp_path):
    with pytest.raises(ValueError, match="allowlisted"):
        run_docker(tmp_path,"python -c 'print(1)'")

def test_analysis_marks_language_without_check(tmp_path):
    root=tmp_path/"project"; root.mkdir()
    (root/"hello.rs").write_text("fn main() {}")
    result=index_project(root)
    assert result["languages"] == {"Rust":1}
    assert result["checks"] == []
