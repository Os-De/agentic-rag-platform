import fastembed
import numpy as np

from app.llm.providers import get_embeddings


def test_fastembed_works_with_the_installed_version(monkeypatch):
    """Default provider must load whatever fastembed release pip resolved."""

    class FakeModel:
        def __init__(self, model_name):
            assert model_name == "BAAI/bge-small-en-v1.5"

        def passage_embed(self, texts):
            return (np.array([len(t), 0.0]) for t in texts)

        def query_embed(self, text):
            return iter([np.array([len(text), 1.0])])

    monkeypatch.setattr(fastembed, "TextEmbedding", FakeModel)
    embeddings = get_embeddings("fastembed")
    assert embeddings.embed_documents(["a", "bcd"]) == [[1.0, 0.0], [3.0, 0.0]]
    assert embeddings.embed_query("ab") == [2.0, 1.0]
