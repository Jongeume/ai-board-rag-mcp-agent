from app.repo import normalize_tags


def test_normalize_tags_cleans_input():
    assert normalize_tags(" RAG, ,rag , RAG") == ["RAG", "rag"]
    assert normalize_tags(["os", " os ", ""]) == ["os"]
    assert normalize_tags(None) == []
