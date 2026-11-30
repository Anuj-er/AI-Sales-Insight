from __future__ import annotations

import datetime
import html
import logging
import os
import time
from typing import Any

import httpx
import markdown

logger = logging.getLogger(__name__)

_RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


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


def _render_group_table(title: str, rows: list[dict[str, Any]]) -> str:
    if not rows:
        return ""
    body_rows = []
    for idx, item in enumerate(rows[:5]):
        bg = "#f8fafc" if idx % 2 == 1 else "#ffffff"
        name = html.escape(str(item.get("name", "Unknown")))
        rev = _fmt_currency(item.get("revenue"))
        share = (
            f"{item['revenue_share_pct']:.1f}%"
            if item.get("revenue_share_pct") is not None
            else "N/A"
        )
        units = _fmt_number(item.get("units"))
        count = _fmt_number(item.get("row_count"))
        body_rows.append(
            f'<tr style="background:{bg};">'
            f'<td style="padding:9px 12px;border:1px solid #e2e8f0;font-size:13px;color:#0f172a;font-weight:600;">{name}</td>'
            f'<td style="padding:9px 12px;border:1px solid #e2e8f0;font-size:13px;color:#334155;text-align:right;">{rev}</td>'
            f'<td style="padding:9px 12px;border:1px solid #e2e8f0;font-size:13px;color:#475569;text-align:right;">{share}</td>'
            f'<td style="padding:9px 12px;border:1px solid #e2e8f0;font-size:13px;color:#334155;text-align:right;">{units}</td>'
            f'<td style="padding:9px 12px;border:1px solid #e2e8f0;font-size:13px;color:#475569;text-align:right;">{count}</td>'
            f"</tr>"
        )

    return f"""
    <h2 style="color:#0f172a;font-size:16px;font-weight:700;margin:26px 0 10px;border-left:3px solid #3b82f6;padding-left:10px;">{html.escape(title)}</h2>
    <table width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse;margin-bottom:16px;">
      <thead>
        <tr style="background:#f1f5f9;">
          <th style="padding:9px 12px;border:1px solid #e2e8f0;font-size:12px;color:#0f172a;text-align:left;">Segment</th>
          <th style="padding:9px 12px;border:1px solid #e2e8f0;font-size:12px;color:#0f172a;text-align:right;">Revenue</th>
          <th style="padding:9px 12px;border:1px solid #e2e8f0;font-size:12px;color:#0f172a;text-align:right;">Share</th>
          <th style="padding:9px 12px;border:1px solid #e2e8f0;font-size:12px;color:#0f172a;text-align:right;">Units</th>
          <th style="padding:9px 12px;border:1px solid #e2e8f0;font-size:12px;color:#0f172a;text-align:right;">Orders</th>
        </tr>
      </thead>
      <tbody>{"".join(body_rows)}</tbody>
    </table>
    """


def _render_trend_table(monthly_trend: list[dict[str, Any]]) -> str:
    if not monthly_trend:
        return ""
    body_rows = []
    for idx, item in enumerate(monthly_trend):
        bg = "#f8fafc" if idx % 2 == 1 else "#ffffff"
        period = html.escape(str(item.get("period", "")))
        rev = _fmt_currency(item.get("revenue"))
        mom = item.get("revenue_mom_pct")
        mom_str = f"{mom:+.1f}%" if mom is not None else "—"
        units = _fmt_number(item.get("units"))
        count = _fmt_number(item.get("row_count"))
        body_rows.append(
            f'<tr style="background:{bg};">'
            f'<td style="padding:9px 12px;border:1px solid #e2e8f0;font-size:13px;color:#0f172a;font-weight:600;">{period}</td>'
            f'<td style="padding:9px 12px;border:1px solid #e2e8f0;font-size:13px;color:#334155;text-align:right;">{rev}</td>'
            f'<td style="padding:9px 12px;border:1px solid #e2e8f0;font-size:13px;color:#475569;text-align:right;">{mom_str}</td>'
            f'<td style="padding:9px 12px;border:1px solid #e2e8f0;font-size:13px;color:#334155;text-align:right;">{units}</td>'
            f'<td style="padding:9px 12px;border:1px solid #e2e8f0;font-size:13px;color:#475569;text-align:right;">{count}</td>'
            f"</tr>"
        )

    return f"""
    <h2 style="color:#0f172a;font-size:16px;font-weight:700;margin:26px 0 10px;border-left:3px solid #3b82f6;padding-left:10px;">Monthly Sales Trend</h2>
    <table width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse;margin-bottom:16px;">
      <thead>
        <tr style="background:#f1f5f9;">
          <th style="padding:9px 12px;border:1px solid #e2e8f0;font-size:12px;color:#0f172a;text-align:left;">Period</th>
          <th style="padding:9px 12px;border:1px solid #e2e8f0;font-size:12px;color:#0f172a;text-align:right;">Revenue</th>
          <th style="padding:9px 12px;border:1px solid #e2e8f0;font-size:12px;color:#0f172a;text-align:right;">MoM</th>
          <th style="padding:9px 12px;border:1px solid #e2e8f0;font-size:12px;color:#0f172a;text-align:right;">Units</th>
          <th style="padding:9px 12px;border:1px solid #e2e8f0;font-size:12px;color:#0f172a;text-align:right;">Orders</th>
        </tr>
      </thead>
      <tbody>{"".join(body_rows)}</tbody>
    </table>
    """


def _render_records_table(title: str, records: list[dict[str, Any]], columns: list[str]) -> str:
    if not records or not columns:
        return ""
    display_cols = columns[:6]
    headers = "".join(
        f'<th style="padding:8px 10px;border:1px solid #e2e8f0;font-size:11px;color:#0f172a;text-align:left;">{html.escape(c)}</th>'
        for c in display_cols
    )
    rows_html = []
    for idx, rec in enumerate(records[:5]):
        bg = "#f8fafc" if idx % 2 == 1 else "#ffffff"
        cells = "".join(
            f'<td style="padding:8px 10px;border:1px solid #e2e8f0;font-size:12px;color:#334155;">{html.escape(str(rec.get(c, "")))}</td>'
            for c in display_cols
        )
        rows_html.append(f'<tr style="background:{bg};">{cells}</tr>')

    return f"""
    <h2 style="color:#0f172a;font-size:16px;font-weight:700;margin:26px 0 10px;border-left:3px solid #3b82f6;padding-left:10px;">{html.escape(title)}</h2>
    <table width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse;margin-bottom:16px;">
      <thead><tr style="background:#f1f5f9;">{headers}</tr></thead>
      <tbody>{"".join(rows_html)}</tbody>
    </table>
    """


def build_report_html(
    aggregates: dict[str, Any] | None = None,
    summary: str | None = None,
    llm_note: str | None = None,
) -> str:
    """Render a structured, self-contained HTML sales report with KPIs, tables, and LLM narrative."""
    generated_at = datetime.datetime.now(datetime.timezone.utc).strftime("%B %d, %Y at %H:%M UTC")

    totals_section = ""
    tables_section = ""

    if aggregates:
        totals = aggregates.get("totals", {})
        date_range = aggregates.get("date_range")
        date_str = f"{date_range['start']} to {date_range['end']}" if date_range else "N/A"
        totals_section = f"""
        <table width="100%" cellpadding="0" cellspacing="8" style="margin:0 0 20px;border-collapse:separate;">
          <tr>
            <td width="25%" style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:10px;padding:12px 14px;">
              <div style="font-size:11px;color:#64748b;text-transform:uppercase;letter-spacing:0.5px;">Total Revenue</div>
              <div style="font-size:18px;font-weight:700;color:#0f172a;margin-top:4px;">{_fmt_currency(totals.get('revenue'))}</div>
            </td>
            <td width="25%" style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:10px;padding:12px 14px;">
              <div style="font-size:11px;color:#64748b;text-transform:uppercase;letter-spacing:0.5px;">Total Units</div>
              <div style="font-size:18px;font-weight:700;color:#0f172a;margin-top:4px;">{_fmt_number(totals.get('units'))}</div>
            </td>
            <td width="25%" style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:10px;padding:12px 14px;">
              <div style="font-size:11px;color:#64748b;text-transform:uppercase;letter-spacing:0.5px;">Records</div>
              <div style="font-size:18px;font-weight:700;color:#0f172a;margin-top:4px;">{_fmt_number(totals.get('row_count'))}</div>
            </td>
            <td width="25%" style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:10px;padding:12px 14px;">
              <div style="font-size:11px;color:#64748b;text-transform:uppercase;letter-spacing:0.5px;">Avg Revenue</div>
              <div style="font-size:18px;font-weight:700;color:#0f172a;margin-top:4px;">{_fmt_currency(totals.get('average_revenue'))}</div>
            </td>
          </tr>
        </table>
        <p style="margin:0 0 20px;font-size:12px;color:#64748b;">Date coverage: <strong>{html.escape(date_str)}</strong></p>
        """

        table_blocks: list[str] = []
        if aggregates.get("monthly_trend"):
            table_blocks.append(_render_trend_table(aggregates["monthly_trend"]))

        group_bys = aggregates.get("group_bys", {})
        for col_name, entries in group_bys.items():
            table_blocks.append(_render_group_table(f"Top Performers by {col_name}", entries))

        cols = aggregates.get("columns", [])
        if aggregates.get("top_5_by_revenue"):
            table_blocks.append(
                _render_records_table("Top 5 Records by Revenue", aggregates["top_5_by_revenue"], cols)
            )
        if aggregates.get("bottom_5_by_revenue"):
            table_blocks.append(
                _render_records_table("Bottom 5 Records by Revenue", aggregates["bottom_5_by_revenue"], cols)
            )

        outliers = aggregates.get("outliers", {})
        outlier_recs = outliers.get("records", [])
        if outlier_recs:
            table_blocks.append(
                _render_records_table(
                    f"Detected Outliers ({len(outlier_recs)} via {outliers.get('method', 'IQR')})",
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
        html_body = markdown.markdown(summary, extensions=["tables", "fenced_code"])
        narrative_section = f"""
        <h2 style="color:#0f172a;font-size:16px;font-weight:700;margin:0 0 12px;border-left:3px solid #10b981;padding-left:10px;">Executive AI Narrative</h2>
        <div class="email-body" style="font-size:14px;line-height:1.7;color:#334155;margin-bottom:24px;">{html_body}</div>
        """
    else:
        note_text = html.escape(
            llm_note
            or "The AI narrative could not be generated for this run. Full computed metrics and breakdown tables are included below."
        )
        narrative_section = f"""
        <div style="margin:0 0 22px;padding:14px 16px;background:#fffbeb;border:1px solid #fde68a;border-left:4px solid #f59e0b;border-radius:8px;font-size:13px;color:#92400e;">
          <strong>Note:</strong> {note_text}
        </div>
        """

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0"/>
  <title>Sales Insight Report</title>
</head>
<body style="margin:0;padding:0;background-color:#f1f5f9;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,Arial,sans-serif;">
  <table width="100%" cellpadding="0" cellspacing="0" style="background-color:#f1f5f9;padding:32px 16px;">
    <tr>
      <td align="center">
        <table width="100%" style="max-width:720px;background:#ffffff;border-radius:16px;overflow:hidden;box-shadow:0 4px 24px rgba(0,0,0,0.07);">
          <tr>
            <td style="background:linear-gradient(135deg,#0f172a 0%,#1e3a5f 100%);padding:36px 40px 32px;text-align:center;">
              <p style="margin:0 0 10px;font-size:11px;font-weight:600;letter-spacing:3px;text-transform:uppercase;color:#94a3b8;">Automated Executive Report</p>
              <h1 style="margin:0;font-size:24px;font-weight:700;color:#ffffff;letter-spacing:-0.5px;">Sales Insight Automator</h1>
              <p style="margin:10px 0 0;font-size:12px;color:#94a3b8;">Generated on {html.escape(generated_at)}</p>
            </td>
          </tr>
          <tr>
            <td style="height:4px;background:linear-gradient(90deg,#3b82f6,#06b6d4,#10b981);"></td>
          </tr>
          <tr>
            <td style="padding:32px 40px;">
              <style>
                .email-body h1,.email-body h2,.email-body h3{{color:#0f172a;font-weight:700;margin:20px 0 10px;line-height:1.3;}}
                .email-body h1{{font-size:20px;}}
                .email-body h2{{font-size:16px;}}
                .email-body h3{{font-size:14px;color:#475569;}}
                .email-body p{{margin:0 0 12px;}}
                .email-body ul,.email-body ol{{margin:0 0 12px;padding-left:22px;}}
                .email-body li{{margin-bottom:5px;}}
                .email-body strong{{color:#0f172a;font-weight:600;}}
              </style>
              {totals_section}
              {narrative_section}
              {tables_section}
            </td>
          </tr>
          <tr>
            <td style="background:#f8fafc;border-top:1px solid #e2e8f0;padding:20px 40px;text-align:center;">
              <p style="margin:0 0 4px;font-size:12px;color:#94a3b8;">This report was generated automatically by</p>
              <p style="margin:0 0 8px;font-size:13px;font-weight:600;color:#475569;">Sales Insight Automator</p>
              <p style="margin:0;font-size:11px;color:#94a3b8;letter-spacing:1px;text-transform:uppercase;">Powered by Groq &middot; FastAPI &middot; Next.js</p>
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>"""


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
        return False, "RESEND_API_KEY environment variable is not set."

    styled_html = report_html or build_report_html(
        aggregates=aggregates,
        summary=summary,
        llm_note=llm_note,
    )
    sender_email = os.getenv("SENDER_EMAIL", "onboarding@resend.dev").strip() or "onboarding@resend.dev"

    last_error = "Unknown Resend delivery error"
    for attempt in range(1, max_retries + 1):
        try:
            response = httpx.post(
                "https://api.resend.com/emails",
                headers={"Authorization": f"Bearer {api_key}"},
                json={
                    "from": f"Sales Insight Automator <{sender_email}>",
                    "to": [to_email],
                    "subject": "Sales Insight Automator - Executive Sales Report",
                    "html": styled_html,
                },
                timeout=30,
            )
            if response.status_code in (200, 201):
                logger.info("email_sent", extra={"attempt": attempt})
                return True, None

            try:
                error = response.json().get("message", response.text)
            except Exception:
                error = response.text

            last_error = error or f"HTTP {response.status_code}"
            logger.warning(
                "resend_api_error",
                extra={"attempt": attempt, "status_code": response.status_code, "error": last_error},
            )
            if response.status_code not in _RETRYABLE_STATUS_CODES:
                return False, last_error
        except (httpx.RequestError, httpx.TimeoutException) as exc:
            last_error = str(exc)
            logger.warning(
                "resend_request_exception",
                extra={"attempt": attempt, "error": last_error},
            )
        except Exception as exc:
            last_error = str(exc)
            logger.exception("resend_unexpected_exception")
            return False, last_error

        if attempt < max_retries:
            time.sleep(base_delay * (2 ** (attempt - 1)))

    return False, last_error
