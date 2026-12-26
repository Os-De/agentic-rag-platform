"""Boot the real app and drive login → ingest → chat over HTTP.

Only the outside world is faked: Qdrant runs in-memory, embeddings and the LLM are
stubs. This is the test that fails if any module stops importing; the unit tests
never import app.main, so CI once stayed green while the API could not start.
"""

import json
import re

import pytest
from fastapi.testclient import TestClient
from langchain_core.embeddings import Embeddings
from langchain_core.messages import AIMessage
from qdrant_client import QdrantClient

import app.agents.graph as graph
import app.rag.retriever as retriever
import app.rag.vectorstore as vectorstore
from app.core.config import get_settings
from app.db.models import Base
from app.db.session import engine
from app.main import app

USAGE = {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15}


class FakeEmbeddings(Embeddings):
    def embed_query(self, text: str) -> list[float]:
        words = re.findall(r"\w+", text.lower())
        return [1.0 + sum(len(w) == n for w in words) for n in range(1, 9)]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self.embed_query(t) for t in texts]


class FakeLLM:
    """Answers by prompt type and records what the generator was shown."""

    def __init__(self):
        self.generation_prompts: list[str] = []
        self.analyzer_prompts: list[str] = []
        self.wants_latest_phase = False
        self.grade = True

    def with_structured_output(self, schema, include_raw=False):
        assert include_raw, "grading must keep the raw message or its tokens go uncounted"

        fake = self

        class Grader:
            def invoke(self, _prompt):
                raw = AIMessage("", usage_metadata=USAGE)
                return {"raw": raw, "parsed": schema(relevant=fake.grade), "parsing_error": None}

        return Grader()

    def invoke(self, prompt):
        if isinstance(prompt, str):  # analyzer
            if "User query: " not in prompt:  # rewriter
                return AIMessage("rewritten query", usage_metadata=USAGE)
            self.analyzer_prompts.append(prompt)
            question = prompt.split("User query: ")[1].split("\n")[0]
            text = json.dumps({
                "corrected_query": question,
                "route": "retrieve",
                "wants_latest_phase": self.wants_latest_phase,
            })
        else:
            self.generation_prompts.append(prompt[1][1])
            text = "Paris [1]"
        return AIMessage(text, usage_metadata=USAGE)


@pytest.fixture
def llm(monkeypatch):
    qdrant = QdrantClient(":memory:")
    fake = FakeLLM()
    vectorstore.get_vector_store.cache_clear()
    graph.get_agent.cache_clear()
    monkeypatch.setattr(vectorstore, "get_client", lambda: qdrant)
    monkeypatch.setattr(retriever, "get_client", lambda: qdrant)
    monkeypatch.setattr(vectorstore, "get_embeddings", FakeEmbeddings)
    monkeypatch.setattr(graph, "get_chat_model", lambda **_: fake)
    yield fake
    vectorstore.get_vector_store.cache_clear()


@pytest.fixture
def client(llm):
    Base.metadata.drop_all(engine)
    with TestClient(app) as c:
        yield c
    Base.metadata.drop_all(engine)


def login(client, email, password):
    r = client.post("/api/v1/auth/token", data={"username": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture
def admin(client):
    s = get_settings()
    return login(client, s.admin_email, s.admin_password)


def upload(client, headers, data=b"The capital of France is Paris."):
    return client.post("/api/v1/ingest", headers=headers, files={"file": ("geo.md", data)})


def test_app_boots_and_is_healthy(client):
    assert client.get("/health").json()["status"] == "ok"


def test_chat_requires_login(client):
    assert client.post("/api/v1/chat", json={"question": "hi"}).status_code == 401


def test_ingest_then_chat_with_sources_and_token_accounting(client, admin):
    assert upload(client, admin).status_code == 201
    assert upload(client, admin).status_code == 200  # identical bytes are deduplicated

    r = client.post("/api/v1/chat", headers=admin, json={"question": "Capital of France?"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["answer"] == "Paris [1]"
    assert body["sources"][0]["source"] == "geo.md"
    # analyzer + one graded chunk + generator, 10 input tokens each
    assert body["usage"]["input_tokens"] == 30


def test_metrics_used_by_dashboards_and_evals_are_exported(client, admin):
    upload(client, admin)
    client.post("/api/v1/chat", headers=admin, json={"question": "Capital of France?"})
    metrics = client.get("/metrics").text
    assert 'rag_node_seconds_bucket{le="0.01",node="generate"}' in metrics
    assert "rag_tokens_total{" in metrics
    assert "rag_cost_dollars_total" in metrics


def test_conversation_memory_is_private_to_its_owner(client, admin, llm):
    upload(client, admin)
    first = client.post("/api/v1/chat", headers=admin, json={"question": "Secret topic?"})
    thread = first.json()["conversation_id"]

    client.post("/api/v1/chat", headers=admin,
                json={"question": "And then?", "conversation_id": thread})
    assert "Secret topic?" in llm.generation_prompts[-1]

    client.post("/api/v1/auth/register", headers=admin,
                json={"email": "eve@example.com", "password": "password123"})
    eve = login(client, "eve@example.com", "password123")
    r = client.post("/api/v1/chat", headers=eve,
                    json={"question": "And then?", "conversation_id": thread})
    assert r.status_code == 200
    assert "Secret topic?" not in llm.generation_prompts[-1]


def test_upload_limit_and_type_are_enforced(client, admin, monkeypatch):
    monkeypatch.setattr(get_settings(), "max_upload_bytes", 10)
    assert upload(client, admin, b"x" * 11).status_code == 413
    r = client.post("/api/v1/ingest", headers=admin, files={"file": ("a.exe", b"x")})
    assert r.status_code == 415


def test_analyzer_sees_the_conversation_so_follow_ups_can_be_resolved(client, admin, llm):
    upload(client, admin)
    r = client.post("/api/v1/chat", headers=admin, json={"question": "Tell me about Paris"})
    client.post("/api/v1/chat", headers=admin,
                json={"question": "How big is it?", "conversation_id": r.json()["conversation_id"]})
    assert "Tell me about Paris" not in llm.analyzer_prompts[0].split("User query: ")[0]
    assert "User: Tell me about Paris" in llm.analyzer_prompts[1]


def test_full_chunk_text_is_opt_in(client, admin):
    text = "The capital of France is Paris. " * 20
    upload(client, admin, text.encode())
    short = client.post("/api/v1/chat", headers=admin, json={"question": "Capital?"}).json()
    full = client.post("/api/v1/chat", headers=admin,
                       json={"question": "Capital?", "include_content": True}).json()
    assert short["sources"][0]["content"] is None
    assert len(full["sources"][0]["content"]) > 240


def test_phase_ranking_respects_the_source_filter(monkeypatch):
    seen = {}

    class Client:
        def scroll(self, **kwargs):
            seen.update(kwargs)
            return [], None

    monkeypatch.setattr(retriever, "get_client", Client)
    retriever.retrieve_by_phase_rank(k=2, source="a.md")
    keys = [c.key for c in seen["scroll_filter"].must]
    assert keys == ["metadata.phase_number", "metadata.source"]


def test_grader_rejecting_everything_does_not_hide_the_evidence(client, admin, llm):
    upload(client, admin)
    llm.grade = False
    r = client.post("/api/v1/chat", headers=admin, json={"question": "Capital of France?"})
    assert r.json()["rewrites"] == 1  # it still tries a rewrite first
    assert "The capital of France is Paris." in llm.generation_prompts[-1]
