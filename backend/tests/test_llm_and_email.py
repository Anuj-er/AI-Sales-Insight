from unittest.mock import MagicMock, patch

import httpx
from groq import APIConnectionError, APIStatusError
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
    mock_client.__enter__.return_value = mock_client
    mock_client.chat.completions.create.side_effect = APIConnectionError(request=httpx.Request("POST", "https://example.test"))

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


@pytest.mark.parametrize("override, expected", [("", "openai/gpt-oss-20b"), (" custom-model ", "custom-model")])
def test_groq_model_choice_and_full_totals(monkeypatch, override, expected):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setenv("GROQ_MODEL", override)
    df = pd.DataFrame({"Amount": [1] * 50 + [500]})
    with patch("services.llm_service.Groq") as factory:
        create = factory.return_value.__enter__.return_value.chat.completions.create
        create.return_value.choices[0].message.content = "Good performance."
        assert generate_sales_summary(df) == "Good performance."
    assert factory.call_args.kwargs["max_retries"] == 0
    assert create.call_args.kwargs["model"] == expected
    assert "Total Revenue: 550" in create.call_args.kwargs["messages"][1]["content"]


@pytest.mark.parametrize("status, code, reason, attempts", [
    (400, "model_decommissioned", "model", 1), (401, "", "access", 1),
    (403, "", "access", 1), (429, "", "rate-limiting", 2), (503, "", "complete", 2),
])
def test_groq_safe_failure_categories(monkeypatch, status, code, reason, attempts):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    response = httpx.Response(status, request=httpx.Request("POST", "https://example.test"))
    with patch("services.llm_service.Groq") as factory:
        create = factory.return_value.__enter__.return_value.chat.completions.create
        create.side_effect = APIStatusError("private provider detail", response=response, body={"error": {"code": code}})
        with pytest.raises(LLMServiceError) as error:
            generate_sales_summary(pd.DataFrame({"Amount": [1]}), max_retries=2, base_delay=0)
    assert create.call_count == attempts
    assert reason in error.value.public_note
    assert "private" not in str(error.value)


@pytest.mark.parametrize("status, payload, reason", [
    (403, {"message": "You can only send testing emails to your own email address (private@example.test)."}, "test sender"),
    (403, {"message": "The private.example.test domain is not verified"}, "verified sender"),
    (401, {}, "permission"), (429, {}, "rate-limiting"), (503, {}, "temporarily"),
])
def test_resend_failure_does_not_expose_account(monkeypatch, status, payload, reason):
    monkeypatch.setenv("RESEND_API_KEY", "test-key")
    with patch("services.email_service.httpx.post", return_value=httpx.Response(status, json=payload)) as post:
        sent, error = send_summary_email("recipient@example.com", report_html="report", max_retries=1)
    assert not sent and reason in error and "private" not in error
    post.assert_called_once()


def test_resend_idempotency_scoped_to_one_report(monkeypatch):
    monkeypatch.setenv("RESEND_API_KEY", "test-key")
    with patch("services.email_service.httpx.post", side_effect=[
        httpx.ReadTimeout("timeout"), httpx.Response(200), httpx.Response(200)
    ]) as post:
        for _ in range(2):
            assert send_summary_email("a@example.com", report_html="report", base_delay=0) == (True, None)
    keys = [call.kwargs["headers"]["Idempotency-Key"] for call in post.call_args_list]
    assert keys[0] == keys[1] != keys[2]


def test_downloadable_narrative_keeps_only_safe_formatting():
    report = build_report_html(summary='**Growth** <aside data-fixture="external">Message</aside> ![logo](https://example.test/img)')
    assert "<strong>Growth</strong>" in report
    assert "Message" in report
    assert "data-fixture" not in report and "<aside" not in report and "example.test" not in report


def test_unexpected_sdk_setup_failure_still_has_safe_fallback(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test")
    with patch("services.llm_service.Groq", side_effect=ValueError("sensitive fixture detail")):
        with pytest.raises(LLMServiceError) as error:
            generate_sales_summary(pd.DataFrame({"Amount": [4]}))
    assert "unavailable" in error.value.public_note and "sensitive" not in str(error.value)


def test_report_narrative_formats_markdown_and_omits_stack_credit():
    report = build_report_html(summary="### Regional sales\n\n- **South** leads.\n\n| Region | Units |\n| --- | --- |\n| South | 289 |")
    assert "<h3>Regional sales</h3>" in report
    assert "<li><strong>South</strong> leads.</li>" in report
    assert "<td>289</td>" in report
    assert "Powered by" not in report
