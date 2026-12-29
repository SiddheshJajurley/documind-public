"""Remediation R-07 (audit F-22, part): a request the API cannot read gets an RFC 9457 problem,
and the problem never echoes what was sent. FastAPI's default 422 body includes each invalid
field's `input`, so a too-long sign-in password came back in the response.

No database is needed: validation happens before any route code runs."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from documind.api.app import create_app
from documind.config import AppConfig
from documind.extraction.extract import ExtractionSettings

SECRET = "correct horse battery staple " * 80  # over the 1024-character limit


@pytest.fixture
def client(tmp_path):
    config = AppConfig(
        database_url="postgresql+psycopg://nobody@127.0.0.1:9/none",  # never reached
        blob_dir=Path(tmp_path) / "blobs",
        max_upload_bytes=1000,
        extraction=ExtractionSettings(),
    )
    return TestClient(create_app(config, defer=lambda _id: None))


def test_an_invalid_sign_in_is_a_problem_that_does_not_echo_the_password(client) -> None:
    response = client.post("/v1/session", json={"username": "alice", "password": SECRET})
    assert response.status_code == 422
    assert response.headers["content-type"].startswith("application/problem+json")
    body = response.json()
    assert body["code"] == "invalid_request" and "password" in body["detail"]
    assert "battery staple" not in response.text


def test_a_malformed_id_is_a_problem(client) -> None:
    response = client.get("/v1/extractions/not-a-uuid")
    assert response.status_code == 422
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == "invalid_request"
    assert "extraction_id" in response.json()["detail"]
