from __future__ import annotations

import datetime
import html
import logging
import os
import time
from html.parser import HTMLParser
from uuid import uuid4
from typing import Any

import httpx
import markdown

logger = logging.getLogger(__name__)

_RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


class _NarrativeHTML(HTMLParser):
    """Keep report formatting, discarding attributes and active/remote content."""

    tags = {"p", "br", "h1", "h2", "h3", "h4", "ul", "ol", "li", "strong", "em",
            "blockquote", "pre", "code", "table", "thead", "tbody", "tr", "td", "th", "hr"}

    def __init__(self):
        super().__init__()
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in self.tags:
            self.parts.append(f"<{tag}>")

    def handle_endtag(self, tag):
        if tag in self.tags and tag not in {"br", "hr"}:
            self.parts.append(f"</{tag}>")

    def handle_data(self, data):
        self.parts.append(html.escape(data))


def _fmt_currency(value: Any) -> str:
    if value is None:
        return "N/A"
    try:
        num = float(value)
        return f"${num:,.2f}" if not num.is_integer() else f"${int(num):,}"
    except (TypeError, ValueError):
        return html.escape(str(value))


def _fmt_number(value: Any) -> str:
    if value is None:
        return "N/A"
    try:
        num = float(value)
        return f"{int(num):,}" if num.is_integer() else f"{num:,.2f}"
    except (TypeError, ValueError):
        return html.escape(str(value))


_HEADING_STYLE = "margin:26px 0 10px;font:normal 22px Georgia,serif;color:#173f36;"


def _report_table(title: str, headers: list[str], rows: list[list[str]], *, numeric: bool) -> str:
    """Cell values arrive escaped or number-formatted. Escape the user-defined headings here."""
    def cell(tag: str, value: str, index: int) -> str:
        alignment = "right" if numeric and index else "left"
        shade = "background-color:#edf3ee;color:#33584b;" if tag == "th" else "color:#263f38;"
        scope = ' scope="col"' if tag == "th" else ""
        return (f'<{tag}{scope} align="{alignment}" style="{shade}text-align:{alignment};'
                f'padding:8px 6px;border-bottom:1px solid #dce5dd;vertical-align:top;'
                f'overflow-wrap:anywhere;font-size:12px;">{value}</{tag}>')

    headings = "".join(cell("th", html.escape(h), i) for i, h in enumerate(headers))
    body = "".join("<tr>" + "".join(cell("td", value, i) for i, value in enumerate(row))
                   + "</tr>" for row in rows)
    return (f'<h2 style="{_HEADING_STYLE}">{html.escape(title)}</h2>'
            f'<table width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse;'
            f'table-layout:fixed;"><thead><tr>{headings}</tr></thead><tbody>{body}</tbody></table>')


def _render_group_table(title: str, rows: list[dict[str, Any]]) -> str:
    data = [[html.escape(str(r.get("name", "Unknown"))), _fmt_currency(r.get("revenue")),
             f"{r['revenue_share_pct']:.1f}%" if r.get("revenue_share_pct") is not None else "N/A",
             _fmt_number(r.get("units")), _fmt_number(r.get("row_count"))] for r in rows[:5]]
    return _report_table(title, ["Segment", "Revenue", "Share", "Units", "Orders"], data, numeric=True) if data else ""


def _render_trend_table(rows: list[dict[str, Any]]) -> str:
    data = [[html.escape(str(r.get("period", ""))), _fmt_currency(r.get("revenue")),
             f"{r['revenue_mom_pct']:+.1f}%" if r.get("revenue_mom_pct") is not None else "—",
             _fmt_number(r.get("units")), _fmt_number(r.get("row_count"))] for r in rows]
    return _report_table("Monthly Sales Trend", ["Period", "Revenue", "MoM", "Units", "Orders"], data, numeric=True)


def _render_records_table(title: str, records: list[dict[str, Any]], columns: list[str]) -> str:
    headers = columns[:6]
    data = [[html.escape(str(record.get(c, ""))) for c in headers] for record in records[:5]]
    return _report_table(title, headers, data, numeric=False) if data and headers else ""


def build_report_html(
    aggregates: dict[str, Any] | None = None,
    summary: str | None = None,
    llm_note: str | None = None,
) -> str:
    """Render a structured, self-contained HTML sales report with KPIs, tables, and LLM narrative."""
    generated_at = datetime.datetime.now(datetime.timezone.utc).strftime("%B %d, %Y at %H:%M UTC")

    totals_section = ""
    tables_section = ""

    period = ""
    if aggregates:
        totals = aggregates.get("totals", {})
        date_range = aggregates.get("date_range")
        if date_range:
            period = html.escape(f"{date_range['start']} to {date_range['end']}")
        totals_section = f"""
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#edf3ee;">
          <tr><td colspan="3" style="padding:18px 16px 10px;color:#345749;font-size:13px;">
            Total Revenue<br><strong style="font:normal 32px Georgia,serif;color:#133e32;">{_fmt_currency(totals.get('revenue'))}</strong>
          </td></tr>
          <tr>
        """
        for label, value in [("Total Units", _fmt_number(totals.get("units"))),
                             ("Records", _fmt_number(totals.get("row_count"))),
                             ("Avg Revenue", _fmt_currency(totals.get("average_revenue")))]:
            totals_section += (f'<td width="33%" style="padding:10px 12px 16px;color:#345749;font-size:12px;">'
                               f'{label}<br><strong style="font-size:16px;color:#173f36;">{value}</strong></td>')
        totals_section += "</tr></table>"

        table_blocks: list[str] = []
        if aggregates.get("monthly_trend"):
            table_blocks.append(_render_trend_table(aggregates["monthly_trend"]))

        group_bys = aggregates.get("group_bys", {})
        for col_name, entries in group_bys.items():
            table_blocks.append(_render_group_table(f"Top Performers by {col_name}", entries))

        cols = aggregates.get("columns", [])
        rank_metric = "Units" if totals.get("revenue") is None else "Revenue"
        if aggregates.get("top_5_by_revenue"):
            table_blocks.append(
                _render_records_table(f"Top 5 Records by {rank_metric}", aggregates["top_5_by_revenue"], cols)
            )
        if aggregates.get("bottom_5_by_revenue"):
            table_blocks.append(
                _render_records_table(f"Bottom 5 Records by {rank_metric}", aggregates["bottom_5_by_revenue"], cols)
            )

        outliers = aggregates.get("outliers", {})
        outlier_recs = outliers.get("records", [])
        if outlier_recs:
            table_blocks.append(
                _render_records_table(
                    f"Detected Outliers ({outliers.get('count', len(outlier_recs))} via {outliers.get('method', 'IQR')})",
                    outlier_recs,
                    cols,
                )
            )
        else:
            table_blocks.append(
                '<p style="margin:18px 0 0;font-size:13px;color:#64748b;">'
                "<strong>Outlier Check:</strong> No statistical outliers detected in the primary metric."
                "</p>"
            )

        tables_section = "".join(table_blocks)

    if summary and summary.strip():
        narrative = _NarrativeHTML()
        narrative.feed(markdown.markdown(summary, extensions=["tables", "fenced_code"]))
        narrative.close()
        html_body = "".join(narrative.parts)
        narrative_section = f"""
        <h2 style="{_HEADING_STYLE}">Executive brief</h2>
        <div class="email-body" style="font-size:14px;line-height:1.7;color:#30443b;margin-bottom:24px;">{html_body}</div>
        """
    else:
        note_text = html.escape(
            llm_note
            or "The AI narrative could not be generated for this run. Full computed metrics and breakdown tables are included below."
        )
        narrative_section = f"""
        <div style="margin:18px 0 22px;padding:14px 16px;background:#fffbeb;border:1px solid #fde68a;border-left:4px solid #f59e0b;border-radius:8px;font-size:13px;color:#92400e;">
          <strong>Note:</strong> {note_text}
        </div>
        """

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0"/>
  <title>Your sales brief</title>
  <style>
    .email-body h1,.email-body h2,.email-body h3,.email-body h4 {{font:600 16px/1.4 Arial,sans-serif;color:#173f36;margin:18px 0 6px;}}
    .email-body p,.email-body ul,.email-body ol {{margin:0 0 10px;}}
    .email-body table {{width:100%;border-collapse:collapse;}}
    .email-body th,.email-body td {{text-align:left;border-bottom:1px solid #dce5dd;padding:6px;overflow-wrap:anywhere;}}
    @media(max-width:540px) {{
      .sheet-pad {{padding-left:16px!important;padding-right:16px!important;}}
      .outer-pad {{padding:8px 0!important;}}
    }}
  </style>
</head>
<body style="margin:0;background:#f3f2eb;color:#263f38;font:15px/1.55 Arial,Helvetica,sans-serif;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" bgcolor="#f3f2eb"><tr>
    <td align="center" class="outer-pad" style="padding:24px 8px;">
      <table role="presentation" width="100%" cellpadding="0" cellspacing="0" bgcolor="#ffffff" style="max-width:680px;text-align:left;">
        <tr><td class="sheet-pad" bgcolor="#153e34" style="padding:28px 32px;color:#ffffff;border-top:4px solid #c2a46f;">
          <p style="margin:0 0 10px;font-size:12px;letter-spacing:1px;color:#d9e8da;">Sales Insight Automator</p>
          <h1 style="margin:0;font:normal 36px/1.15 Georgia,serif;color:#ffffff;">Your sales brief</h1>
          {f'<p style="margin:10px 0 0;color:#dfebe1;font-size:14px;">{period}</p>' if period else ''}
        </td></tr>
        <tr><td class="sheet-pad" style="padding:24px 32px 28px;">
          <p style="margin:0 0 6px;">Hi there,</p>
          <p style="margin:0 0 20px;">Thanks for sharing your sales figures. Here’s your report, ready to read over coffee or bring to your next team meeting.</p>
          {totals_section}
          {narrative_section}
          {tables_section}
        </td></tr>
        <tr><td class="sheet-pad" bgcolor="#faf7ef" style="padding:18px 32px;border-top:1px solid #e5decf;">
          <p style="margin:0;color:#344e41;">Wishing you and your team a good week,</p>
          <p style="margin:3px 0 12px;font:italic 19px Georgia,serif;color:#173f36;">Sales Insight Automator</p>
          <p style="margin:0;color:#56655e;font-size:12px;">Prepared {html.escape(generated_at)}</p>
        </td></tr>
      </table>
    </td></tr></table>
</body>
</html>"""


def _delivery_error(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    name = payload.get("name")
    message = str(payload.get("message", "")).lower()
    status = response.status_code
    if status == 403 and "only send testing emails" in message:
        return "The configured Resend test sender can only email the account owner."
    if status == 403 and "domain" in message and "verif" in message:
        return "Resend requires a verified sender domain."
    if name == "email_above_quota":
        return "The email provider's sending quota has been reached."
    if status in (401, 403):
        return "Resend denied permission to send this email."
    if status == 429:
        return "Resend is rate-limiting requests. Please try again later."
    if status >= 500:
        return "The email provider is temporarily unavailable."
    return "The email provider rejected this report."


def send_summary_email(
    to_email: str,
    summary: str | None = None,
    *,
    aggregates: dict[str, Any] | None = None,
    llm_note: str | None = None,
    report_html: str | None = None,
    max_retries: int = 3,
    base_delay: float = 1.0,
) -> tuple[bool, str | None]:
    """Send the structured HTML sales report via Resend HTTP API with retries."""
    api_key = os.getenv("RESEND_API_KEY", "").strip()
    if not api_key:
        logger.warning("resend_api_key_missing")
        return False, "Email delivery is not configured."

    styled_html = report_html or build_report_html(
        aggregates=aggregates,
        summary=summary,
        llm_note=llm_note,
    )
    sender_email = os.getenv("SENDER_EMAIL", "onboarding@resend.dev").strip() or "onboarding@resend.dev"

    headers = {"Authorization": f"Bearer {api_key}", "Idempotency-Key": str(uuid4())}
    last_error = "The email provider could not confirm delivery."
    for attempt in range(1, max_retries + 1):
        try:
            response = httpx.post(
                "https://api.resend.com/emails",
                headers=headers,
                json={
                    "from": f"Sales Insight Automator <{sender_email}>",
                    "to": [to_email],
                    "subject": "Your sales brief is ready",
                    "html": styled_html,
                },
                timeout=10,
            )
            if response.status_code in (200, 201):
                logger.info("email_sent", extra={"attempt": attempt})
                return True, None

            last_error = _delivery_error(response)
            logger.warning("Resend HTTP %d on attempt %d: %s", response.status_code, attempt, last_error)
            if response.status_code not in _RETRYABLE_STATUS_CODES:
                return False, last_error
        except httpx.RequestError:
            last_error = "The email provider could not confirm delivery."
            logger.warning("Resend connection failed on attempt %d", attempt)
        except Exception as exc:
            logger.error("Unexpected email request failure: %s", type(exc).__name__)
            return False, "The email provider could not confirm delivery."

        if attempt < max_retries:
            time.sleep(base_delay * (2 ** (attempt - 1)))

    return False, last_error
