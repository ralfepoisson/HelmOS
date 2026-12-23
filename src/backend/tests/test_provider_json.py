from app.services.provider_json import matches_schema


def test_matches_schema_resolves_internal_references():
    schema = {
        "$defs": {"answer": {"type": "string"}},
        "properties": {"answer": {"$ref": "#/$defs/answer"}},
    }

    assert matches_schema({"answer": "verified"}, schema)
    assert not matches_schema({"answer": False}, schema)


def test_matches_schema_refuses_unavailable_references_and_invalid_schemas():
    assert not matches_schema({}, {"$ref": "https://example.invalid/schema"})
    assert not matches_schema({}, {"type": "unrecognized"})
