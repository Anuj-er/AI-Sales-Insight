from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from main import app
from middleware.auth import validate_api_key_configured
from services.analytics import MAX_FILE_SIZE_BYTES, MAX_ROWS
from services.llm_service import LLMServiceError

REPO_ROOT = Path(__file__).resolve().parents[2]
SAMPLE_CSV = REPO_ROOT / "upload.csv"
HEADERS = {"X-API-Key": "test-api-key"}


def test_startup_fails_if_api_key_not_set(monkeypatch):
    monkeypatch.delenv("API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="API_KEY"):
        validate_api_key_configured()

    with pytest.raises(RuntimeError, match="API_KEY"):
        with TestClient(app):
            pass


def test_health_endpoint():
    with TestClient(app) as client:
        res = client.get("/health")
    assert res.status_code == 200
    assert res.json() == {"status": "healthy"}


def test_upload_requires_valid_api_key():
    with TestClient(app) as client:
        res = client.post(
            "/api/upload",
            files={"file": ("upload.csv", b"a,b\n1,2\n", "text/csv")},
            data={"email": "exec@example.com"},
        )
        assert res.status_code == 401

        res_bad = client.post(
            "/api/upload",
            headers={"X-API-Key": "wrong-key"},
            files={"file": ("upload.csv", b"a,b\n1,2\n", "text/csv")},
            data={"email": "exec@example.com"},
        )
        assert res_bad.status_code == 401


def test_empty_file_returns_400_not_500():
    with TestClient(app) as client:
        res = client.post(
            "/api/upload",
            headers=HEADERS,
            files={"file": ("empty.csv", b"", "text/csv")},
            data={"email": "exec@example.com"},
        )
    assert res.status_code == 400
    assert "empty" in res.json()["detail"].lower()

    with TestClient(app) as client:
        res_headers = client.post(
            "/api/upload",
            headers=HEADERS,
            files={"file": ("headers.csv", b"Date,Revenue\n", "text/csv")},
            data={"email": "exec@example.com"},
        )
    assert res_headers.status_code == 400


def test_invalid_file_type_returns_400():
    with TestClient(app) as client:
        res = client.post(
            "/api/upload",
            headers=HEADERS,
            files={"file": ("notes.txt", b"some text", "text/plain")},
            data={"email": "exec@example.com"},
        )
    assert res.status_code == 400


def test_invalid_email_returns_422():
    with TestClient(app) as client:
        res = client.post(
            "/api/upload",
            headers=HEADERS,
            files={"file": ("upload.csv", SAMPLE_CSV.read_bytes(), "text/csv")},
            data={"email": "not-a-valid-email"},
        )
    assert res.status_code == 422


def test_oversize_file_rejected_with_413():
    oversize_payload = b"x" * (MAX_FILE_SIZE_BYTES + 1024)
    with TestClient(app) as client:
        res = client.post(
            "/api/upload",
            headers=HEADERS,
            files={"file": ("large.csv", oversize_payload, "text/csv")},
            data={"email": "exec@example.com"},
        )
    assert res.status_code == 413


def test_over_row_limit_rejected_with_400():
    payload = b"Revenue\n" + b"10\n" * (MAX_ROWS + 1)
    with TestClient(app) as client:
        res = client.post(
            "/api/upload",
            headers=HEADERS,
            files={"file": ("many_rows.csv", payload, "text/csv")},
            data={"email": "exec@example.com"},
        )
    assert res.status_code == 400


def test_upload_success_with_mocked_llm_and_email():
    with (
        patch("routes.upload.generate_sales_summary", return_value="## Executive Summary\nStrong Q1.") as mock_llm,
        patch("routes.upload.send_summary_email", return_value=(True, None)) as mock_email,
    ):
        with TestClient(app) as client:
            res = client.post(
                "/api/upload",
                headers=HEADERS,
                files={"file": ("upload.csv", SAMPLE_CSV.read_bytes(), "text/csv")},
                data={"email": "exec@example.com"},
            )

    assert res.status_code == 200
    body = res.json()
    assert body["message"] == "Summary generated and sent to exec@example.com successfully."
    assert body["email_sent"] is True
    assert body["analytics"]["totals"]["revenue"] == 1273400.0
    assert "Sales Insight Automator" in body["report_html"]
    mock_llm.assert_called_once()
    mock_email.assert_called_once()


def test_upload_still_emails_tables_when_llm_fails():
    with (
        patch("routes.upload.generate_sales_summary", side_effect=LLMServiceError("Groq down")),
        patch("routes.upload.send_summary_email", return_value=(True, None)) as mock_email,
    ):
        with TestClient(app) as client:
            res = client.post(
                "/api/upload",
                headers=HEADERS,
                files={"file": ("upload.csv", SAMPLE_CSV.read_bytes(), "text/csv")},
                data={"email": "exec@example.com"},
            )

    assert res.status_code == 200
    body = res.json()
    assert body["email_sent"] is True
    assert body["summary"] is None
    assert "unavailable" in body["llm_note"].lower()
    assert "Groq down" not in body["report_html"]
    assert "$1,273,400" in body["report_html"]
    mock_email.assert_called_once()


def test_both_provider_failures_keep_download_and_safe_reasons():
    with (
        patch("routes.upload.generate_sales_summary", side_effect=LLMServiceError("internal", "Groq denied access.")),
        patch("routes.upload.send_summary_email", return_value=(False, "Resend requires a verified sender domain.")),
        TestClient(app) as client,
    ):
        response = client.post("/api/upload", headers=HEADERS, data={"email": "exec@example.com"},
                               files={"file": ("sales.csv", b"Amount,Qty\n5,3\n")})
    body = response.json()
    assert response.status_code == 200 and not body["email_sent"]
    assert "verified sender" in body["email_error"] and "Groq denied access" in body["report_html"]
    assert "internal" not in body["report_html"] and body["analytics"]["totals"]["units"] == 3


def test_streaming_multipart_limit_applies_without_length():
    # A small test limit exercises the normal streaming path without a large fixture.
    from middleware.upload_limit import UploadBodyLimit
    from fastapi import FastAPI, File, UploadFile

    fixture = FastAPI()
    @fixture.post("/api/upload")
    async def receive_file(file: UploadFile = File(...)):
        return {"size": file.size}

    limited = UploadBodyLimit(fixture)
    limited.limit = 150
    with TestClient(limited) as client:
        boundary = "stub"
        def stream():
            yield b'--stub\r\nContent-Disposition: form-data; name="file"; filename="a.csv"\r\n\r\n'
            yield b"a" * 100
            yield b"\r\n--stub--\r\n"
        res = client.post("/api/upload", content=stream(), headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    assert res.status_code == 413


def test_proxy_visitors_have_separate_upload_quotas():
    with TestClient(app) as client:
        def upload(visitor):
            return client.post("/api/upload", headers={**HEADERS, "X-Sales-Client-IP": visitor},
                               files={"file": ("empty.csv", b"")}, data={"email": "exec@example.com"})
        assert [upload("192.0.2.1").status_code for _ in range(6)] == [400] * 5 + [429]
        assert upload("192.0.2.2").status_code == 400


def test_cors_health_only_allows_configured_origins():
    with TestClient(app) as client:
        for origin, allowed in [("https://ai-sales-in.vercel.app", True), ("https://example.test", False)]:
            res = client.get("/health", headers={"Origin": origin})
            assert (res.headers.get("access-control-allow-origin") == origin) == allowed
