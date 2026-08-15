from app.services.symbol_extractor import extract_symbols


def test_extract_python_class_and_function():
    content = "class Foo:\n    def bar(self):\n        pass\n\n\ndef standalone():\n    pass\n"
    symbols = extract_symbols("Python", content)
    names = {(s["name"], s["kind"]) for s in symbols}
    assert ("Foo", "class") in names
    assert ("bar", "function") in names
    assert ("standalone", "function") in names


def test_extract_python_async_function():
    content = "async def fetch_data():\n    pass\n"
    symbols = extract_symbols("Python", content)
    assert symbols[0]["name"] == "fetch_data"
    assert symbols[0]["kind"] == "function"


def test_extract_javascript_function_and_arrow():
    content = "function regularFn() {}\nconst arrowFn = () => {}\nclass MyClass {}\n"
    symbols = extract_symbols("JavaScript", content)
    names = {s["name"] for s in symbols}
    assert "regularFn" in names
    assert "arrowFn" in names
    assert "MyClass" in names


def test_extract_typescript_interface():
    content = "export interface UserProfile {\n  name: string;\n}\n"
    symbols = extract_symbols("TypeScript", content)
    assert symbols[0]["name"] == "UserProfile"
    assert symbols[0]["kind"] == "interface"


def test_extract_go_function_and_struct():
    content = "func DoSomething() error {\n\treturn nil\n}\n\ntype Config struct {\n\tName string\n}\n"
    symbols = extract_symbols("Go", content)
    names = {(s["name"], s["kind"]) for s in symbols}
    assert ("DoSomething", "function") in names
    assert ("Config", "class") in names


def test_extract_line_numbers_are_correct():
    content = "# comment\n# comment\ndef third_line():\n    pass\n"
    symbols = extract_symbols("Python", content)
    assert symbols[0]["line_number"] == 3


def test_extract_unsupported_language_returns_empty():
    assert extract_symbols("COBOL", "some content") == []


def test_extract_empty_content_returns_empty():
    assert extract_symbols("Python", "") == []
    assert extract_symbols("Python", None) == []


def test_signature_is_truncated_and_stripped():
    content = "    def   padded_function():\n        pass\n"
    symbols = extract_symbols("Python", content)
    assert symbols[0]["signature"] == "def   padded_function():"
