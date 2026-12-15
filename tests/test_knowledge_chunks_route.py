"""HTTP tests for the KB document-chunk inspector routes.

Mounts the existing knowledge router standalone (as in
``app/modules/knowledge/tests/test_chunks.py``) and patches the
chunk-inspector service factory at the module boundary — no dev DB is
touched; ``get_session`` is overridden with a dummy session that the
patched factory ignores.

Routes under test (additive, on the existing knowledge router):
    GET /api/v1/knowledge/document-chunks?document_id=&limit=&offset=
    GET /api/v1/knowledge/document-chunks/search?q=&top_k=&document_id=&store_id=

Run: cd "Backend Monorepo/Backend" && .venv/bin/python -m pytest \
    tests/test_knowledge_chunks_route.py -v
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.modules.knowledge.routes import router as knowledge_router
from common_lib.modules.data_storage.database.connection import get_session
from common_lib.modules.knowledge_engine.documents.store import InvalidArgumentError

FACTORY_PATH = "app.modules.knowledge.routes.chunks._get_chunk_inspector_service"

LIST_RESULT = {
    "document_id": "doc-1",
    "chunks": [
        {
            "chunk_id": "chk-a",
            "document_id": "doc-1",
            "chunk_index": 0,
            "text": "Quarterly revenue grew strongly this quarter.",
            "embedding_dim": 10,
            "embedding_norm": 5.0,
            "embedding_model": "fixture/embed-model",
            "embedding_preview": [3.0, 4.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
            "embedding_available": True,
            "heading": "Q3",
            "token_count": 6,
            "metadata": {"heading": "Q3"},
        },
        {
            "chunk_id": "chk-c",
            "document_id": "doc-1",
            "chunk_index": 2,
            "text": "Revenue notes and appendices follow here.",
            "embedding_dim": None,
            "embedding_norm": None,
            "embedding_model": None,
            "embedding_preview": [],
            "embedding_available": False,
            "heading": "",
            "token_count": 6,
            "metadata": {},
        },
    ],
    "count": 2,
    "limit": 100,
    "offset": 0,
}

SEARCH_RESULT = {
    "results": [
        {
            "chunk_id": "chk-a",
            "document_id": "doc-1",
            "chunk_index": 0,
            "text": "Quarterly revenue grew strongly this quarter.",
            "score": 1.0,
            "embedding_dim": 10,
            "embedding_norm": 5.0,
            "embedding_model": "fixture/embed-model",
            "embedding_preview": [3.0, 4.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
            "embedding_available": True,
            "heading": "Q3",
            "token_count": 6,
            "metadata": {"heading": "Q3"},
        }
    ],
    "count": 1,
    "mode": "lexical",
    "note": "no query_vector supplied: lexical word-overlap ranking over chunk text (no embedding computed)",
    "skipped_no_embedding": 0,
    "skipped_dim_mismatch": 0,
}


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    app.include_router(knowledge_router, prefix="/api/v1")

    async def _dummy_session():
        yield MagicMock()

    app.dependency_overrides[get_session] = _dummy_session
    return TestClient(app)


@pytest.fixture
def fake_inspector() -> MagicMock:
    svc = MagicMock()
    svc.list_document_chunks.return_value = LIST_RESULT
    svc.search_chunks_by_vector.return_value = SEARCH_RESULT
    return svc


class TestListDocumentChunksRoute:
    def test_list_returns_chunks_with_text_and_embedding_fields(
        self, client: TestClient, fake_inspector: MagicMock
    ) -> None:
        with patch(FACTORY_PATH, return_value=fake_inspector):
            response = client.get(
                "/api/v1/knowledge/document-chunks?document_id=doc-1&limit=50&offset=0"
            )
        assert response.status_code == 200
        body = response.json()
        assert body["success"] is True
        data = body["data"]
        assert data["document_id"] == "doc-1"
        assert data["count"] == 2
        first = data["chunks"][0]
        assert first["text"] == "Quarterly revenue grew strongly this quarter."
        assert first["embedding_dim"] == 10
        assert first["embedding_norm"] == 5.0
        assert first["embedding_model"] == "fixture/embed-model"
        assert first["embedding_preview"] == [3.0, 4.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
        assert first["embedding_available"] is True
        # Un-embedded chunk: honest nulls, no fabricated vector.
        assert data["chunks"][1]["embedding_dim"] is None
        assert data["chunks"][1]["embedding_preview"] == []

    def test_list_delegates_document_id_limit_offset(
        self, client: TestClient, fake_inspector: MagicMock
    ) -> None:
        with patch(FACTORY_PATH, return_value=fake_inspector):
            client.get(
                "/api/v1/knowledge/document-chunks?document_id=doc-1&limit=5&offset=10"
            )
        fake_inspector.list_document_chunks.assert_called_once_with(
            "doc-1", limit=5, offset=10
        )

    def test_list_missing_document_id_returns_422(self, client: TestClient) -> None:
        response = client.get("/api/v1/knowledge/document-chunks")
        assert response.status_code == 422

    def test_list_empty_document_id_returns_422(self, client: TestClient) -> None:
        response = client.get("/api/v1/knowledge/document-chunks?document_id=")
        assert response.status_code == 422

    def test_list_service_invalid_argument_returns_400(
        self, client: TestClient, fake_inspector: MagicMock
    ) -> None:
        fake_inspector.list_document_chunks.side_effect = InvalidArgumentError(
            "document_id is required"
        )
        with patch(FACTORY_PATH, return_value=fake_inspector):
            response = client.get("/api/v1/knowledge/document-chunks?document_id=doc-1")
        assert response.status_code == 400
        assert "document_id is required" in response.json()["detail"]

    def test_list_service_error_returns_500(
        self, client: TestClient, fake_inspector: MagicMock
    ) -> None:
        fake_inspector.list_document_chunks.side_effect = RuntimeError("db down")
        with patch(FACTORY_PATH, return_value=fake_inspector):
            response = client.get("/api/v1/knowledge/document-chunks?document_id=doc-1")
        assert response.status_code == 500


class TestSearchDocumentChunksRoute:
    def test_search_returns_ranked_results_with_scores(
        self, client: TestClient, fake_inspector: MagicMock
    ) -> None:
        with patch(FACTORY_PATH, return_value=fake_inspector):
            response = client.get(
                "/api/v1/knowledge/document-chunks/search?q=quarterly+revenue&top_k=5&document_id=doc-1"
            )
        assert response.status_code == 200
        body = response.json()
        assert body["success"] is True
        data = body["data"]
        assert data["mode"] == "lexical"
        assert data["count"] == 1
        hit = data["results"][0]
        assert hit["score"] == 1.0
        assert hit["text"] == "Quarterly revenue grew strongly this quarter."
        assert hit["embedding_dim"] == 10
        assert hit["embedding_available"] is True

    def test_search_delegates_q_top_k_and_scopes(
        self, client: TestClient, fake_inspector: MagicMock
    ) -> None:
        with patch(FACTORY_PATH, return_value=fake_inspector):
            client.get(
                "/api/v1/knowledge/document-chunks/search?q=revenue&top_k=3&document_id=doc-1&store_id=store-1"
            )
        fake_inspector.search_chunks_by_vector.assert_called_once_with(
            "revenue", top_k=3, document_id="doc-1", store_id="store-1"
        )

    def test_search_missing_q_returns_422(self, client: TestClient) -> None:
        response = client.get("/api/v1/knowledge/document-chunks/search")
        assert response.status_code == 422

    def test_search_service_invalid_argument_returns_400(
        self, client: TestClient, fake_inspector: MagicMock
    ) -> None:
        fake_inspector.search_chunks_by_vector.side_effect = InvalidArgumentError(
            "query text or query_vector is required"
        )
        with patch(FACTORY_PATH, return_value=fake_inspector):
            response = client.get("/api/v1/knowledge/document-chunks/search?q=x")
        assert response.status_code == 400

    def test_search_service_error_returns_500(
        self, client: TestClient, fake_inspector: MagicMock
    ) -> None:
        fake_inspector.search_chunks_by_vector.side_effect = RuntimeError("boom")
        with patch(FACTORY_PATH, return_value=fake_inspector):
            response = client.get("/api/v1/knowledge/document-chunks/search?q=x")
        assert response.status_code == 500


class TestRoutingIntegrity:
    def test_inspector_routes_in_openapi(self, client: TestClient) -> None:
        response = client.get("/openapi.json")
        assert response.status_code == 200
        paths = response.json().get("paths", {})
        assert "get" in paths["/api/v1/knowledge/document-chunks"]
        assert "get" in paths["/api/v1/knowledge/document-chunks/search"]
        # Existing CRUD surface unchanged.
        assert "get" in paths["/api/v1/knowledge/chunks"]
