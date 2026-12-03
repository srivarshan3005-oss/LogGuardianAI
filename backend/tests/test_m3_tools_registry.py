from app.ai.tools.registry import TOOLS, public_catalog


def test_only_fixed_read_tools_are_registered():
    assert set(TOOLS) == {
        "search_incidents", "get_incident", "search_logs",
        "list_repositories", "search_knowledge_base", "ask_repository",
    }
    assert all(tool.risk == "read" for tool in TOOLS.values())


def test_public_catalog_exposes_strict_json_schemas():
    catalog = public_catalog()
    assert len(catalog) == 6
    for tool in catalog:
        assert tool["input_schema"]["type"] == "object"
        assert tool["input_schema"]["additionalProperties"] is False
        assert tool["risk"] == "read"


def test_tool_schemas_bound_query_and_limit_sizes():
    for name in ("search_incidents", "search_logs", "search_knowledge_base"):
        props = TOOLS[name].input_schema["properties"]
        assert props["query"]["maxLength"] == 120
        assert props["limit"]["maximum"] == 25


def test_ask_repository_requires_scoped_repository_and_bounded_question():
    schema = TOOLS["ask_repository"].input_schema
    assert schema["required"] == ["repository_id", "question"]
    assert schema["properties"]["repository_id"]["maxLength"] == 80
    assert schema["properties"]["question"]["maxLength"] == 300
    assert schema["additionalProperties"] is False
