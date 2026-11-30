from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from services.analytics import compute_aggregates
from services.email_service import build_report_html, send_summary_email
from services.llm_service import LLMServiceError, generate_sales_summary


def test_llm_raises_when_groq_key_missing(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    df = pd.DataFrame({"Product": ["A"], "Revenue": [100]})
    with pytest.raises(LLMServiceError, match="GROQ_API_KEY"):
        generate_sales_summary(df)


def test_llm_retries_and_raises_on_api_failure(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "fake-groq-key")
    df = pd.DataFrame({"Product": ["A"], "Revenue": [100]})

    mock_client = MagicMock()
    mock_client.chat.completions.create.side_effect = RuntimeError("upstream 503")

    with (
        patch("services.llm_service.Groq", return_value=mock_client),
        patch("services.llm_service.time.sleep") as mock_sleep,
    ):
        with pytest.raises(LLMServiceError, match="Failed to generate summary"):
            generate_sales_summary(df, max_retries=3, base_delay=0.1)

    assert mock_client.chat.completions.create.call_count == 3
    assert mock_sleep.call_count == 2


def test_email_retries_on_503_and_succeeds(monkeypatch):
    monkeypatch.setenv("RESEND_API_KEY", "fake-resend-key")

    fail_resp = MagicMock(status_code=503, text="Service Unavailable")
    fail_resp.json.return_value = {"message": "Service Unavailable"}
    ok_resp = MagicMock(status_code=200)

    with (
        patch("services.email_service.httpx.post", side_effect=[fail_resp, ok_resp]) as mock_post,
        patch("services.email_service.time.sleep") as mock_sleep,
    ):
        sent, err = send_summary_email(
            to_email="exec@example.com",
            summary="## Summary\nGood quarter.",
            max_retries=3,
            base_delay=0.1,
        )

    assert sent is True
    assert err is None
    assert mock_post.call_count == 2
    assert mock_sleep.call_count == 1


def test_build_report_html_contains_tables_and_fallback_note():
    df = pd.DataFrame(
        {
            "Date": ["2026-01-01", "2026-02-01"],
            "Product": ["Laptop", "Mouse"],
            "Region": ["North", "South"],
            "Units_Sold": [10, 20],
            "Revenue": [10000, 500],
        }
    )
    agg = compute_aggregates(df)
    html_out = build_report_html(aggregates=agg, summary=None, llm_note="AI narrative unavailable.")

    assert "AI narrative unavailable." in html_out
    assert "Monthly Sales Trend" in html_out
    assert "Top Performers by Product" in html_out
    assert "Laptop" in html_out
    assert "$10,500" in html_out
