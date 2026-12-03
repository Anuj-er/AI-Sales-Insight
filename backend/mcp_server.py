from __future__ import annotations

import json
import logging
import os
import sys
from pathlib import Path
from typing import Any

from fastmcp import FastMCP
from pydantic import EmailStr, TypeAdapter, ValidationError

# Ensure backend/ is importable regardless of current working directory
_BACKEND_DIR = str(Path(__file__).resolve().parent)
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from services.analytics import (  # noqa: E402
    ALLOWED_EXTENSIONS,
    MAX_FILE_SIZE_BYTES,
    MAX_ROWS,
    MAX_WORKSHEET_CELLS,
    MAX_XLSX_EXPANDED_BYTES,
    AnalyticsError,
    compute_aggregates,
    load_dataframe,
    resolve_group_by_column,
)
from services.email_service import send_summary_email  # noqa: E402
from services.llm_service import LLMServiceError, generate_sales_summary  # noqa: E402

logger = logging.getLogger(__name__)
_EMAIL_ADAPTER = TypeAdapter(EmailStr)

mcp = FastMCP(
    name="Sales Insight Automator",
    instructions=(
        "Local stdio MCP server for analyzing CSV/XLSX sales datasets, computing full-dataset "
        "aggregates and trends, generating Groq executive summaries, and emailing HTML reports. "
        "Files must reside inside the configured SALES_DATA_DIR (default: the repository root)."
    ),
)


def _resolve_sales_data_dir() -> Path:
    """Return the allowlisted directory for MCP file access.

    Reads ``SALES_DATA_DIR`` env var; defaults to the repository root
    (the parent of the backend/ directory containing this file).
    The resolved path has symlinks expanded so traversal via symlink is impossible.
    """
    env_val = os.environ.get("SALES_DATA_DIR", "").strip()
    if env_val:
        return Path(env_val).expanduser().resolve()
    # Default: repo root (parent of backend/)
    return Path(__file__).resolve().parent.parent


_SALES_DATA_DIR: Path = _resolve_sales_data_dir()


def _validate_sales_path(file_path: str) -> Path:
    """Resolve *file_path* and reject it if it escapes SALES_DATA_DIR.

    Raises ValueError with a descriptive message when:
    - The resolved path is outside the allowed directory.
    - The path contains ``..`` components (after resolution the check still catches these,
      but we also reject them early to give a clear error).
    """
    raw = Path(file_path).expanduser()
    try:
        resolved = raw.resolve(strict=False)
    except (OSError, RuntimeError) as exc:
        raise ValueError(f"Cannot resolve file path '{file_path}': {exc}") from exc

    # Reject any path that escapes the sales data dir
    try:
        resolved.relative_to(_SALES_DATA_DIR)
    except ValueError:
        raise ValueError(
            f"Access denied: '{file_path}' is outside the allowed data directory "
            f"'{_SALES_DATA_DIR}'. Set SALES_DATA_DIR to change the allowed directory."
        )

    return resolved


def _validate_email(email: str) -> str:
    try:
        return str(_EMAIL_ADAPTER.validate_python(email.strip()))
    except ValidationError as exc:
        raise ValueError(f"Invalid email address '{email}': {exc}") from exc


def _generate_narrative_safe(df, aggregates: dict[str, Any]) -> tuple[str | None, str | None]:
    try:
        summary = generate_sales_summary(df, aggregates=aggregates)
        return summary, None
    except LLMServiceError as exc:
        logger.warning("Narrative unavailable: %s", exc)
        return None, exc.public_note


@mcp.tool()
def analyze_sales_file(file_path: str, email: str | None = None) -> dict[str, Any]:
    """Analyze a local CSV or XLSX sales file and optionally email the structured HTML report.

    Validates path existence, extension (.csv/.xlsx), 10 MB size limit, and 100,000-row limit.
    The file must reside inside SALES_DATA_DIR (default: repository root).
    Computes full-dataset aggregates, generates an executive narrative when GROQ_API_KEY is set,
    and emails the structured report only when `email` is provided.
    """
    validated_email = _validate_email(email) if email and email.strip() else None
    safe_path = _validate_sales_path(file_path)

    try:
        df = load_dataframe(safe_path)
        aggregates = compute_aggregates(df)
    except AnalyticsError as exc:
        raise ValueError(str(exc)) from exc

    summary, llm_note = _generate_narrative_safe(df, aggregates)

    result: dict[str, Any] = {
        "file_path": str(safe_path),
        "analytics": aggregates,
        "summary": summary,
        "llm_note": llm_note,
        "email_sent": False,
    }

    if validated_email:
        sent, err = send_summary_email(
            to_email=validated_email,
            summary=summary,
            aggregates=aggregates,
            llm_note=llm_note,
        )
        result["email"] = validated_email
        result["email_sent"] = sent
        if err:
            result["email_error"] = err

    return result


@mcp.tool()
def get_top_performers(
    file_path: str,
    group_by: str = "product",
    limit: int = 5,
) -> dict[str, Any]:
    """Return top performing segments grouped by a dimension (e.g. product, category, region, rep, status).

    The file must reside inside SALES_DATA_DIR (default: repository root).
    """
    if limit < 1 or limit > 100:
        raise ValueError("limit must be between 1 and 100.")
    safe_path = _validate_sales_path(file_path)

    try:
        df = load_dataframe(safe_path)
        aggregates = compute_aggregates(df, group_limit=max(50, limit))
        resolved_col = resolve_group_by_column(
            df,
            group_by=group_by,
            detected=aggregates.get("detected_columns"),
        )
    except AnalyticsError as exc:
        raise ValueError(str(exc)) from exc

    group_bys = aggregates.get("group_bys", {})
    if resolved_col not in group_bys:
        raise ValueError(
            f"Column '{resolved_col}' has no group-by aggregates. "
            "It may be numeric or have too many distinct values."
        )
    entries = group_bys[resolved_col][:limit]
    return {
        "file_path": str(safe_path),
        "group_by": group_by,
        "resolved_column": resolved_col,
        "limit": limit,
        "total_revenue": aggregates["totals"].get("revenue"),
        "performers": entries,
    }


@mcp.tool()
def get_sales_trends(file_path: str) -> dict[str, Any]:
    """Return monthly and weekly sales trends computed across the full dataset.

    The file must reside inside SALES_DATA_DIR (default: repository root).
    """
    safe_path = _validate_sales_path(file_path)
    try:
        df = load_dataframe(safe_path)
        aggregates = compute_aggregates(df)
    except AnalyticsError as exc:
        raise ValueError(str(exc)) from exc

    return {
        "file_path": str(safe_path),
        "date_column": aggregates["detected_columns"].get("date"),
        "date_range": aggregates.get("date_range"),
        "monthly_trend": aggregates.get("monthly_trend", []),
        "weekly_trend": aggregates.get("weekly_trend", []),
    }


@mcp.tool()
def email_sales_report(file_path: str, email: str) -> dict[str, Any]:
    """Analyze a sales file and email the structured HTML report + narrative to the recipient.

    The file must reside inside SALES_DATA_DIR (default: repository root).
    """
    validated_email = _validate_email(email)
    safe_path = _validate_sales_path(file_path)

    logger.info(
        "mcp_email_sales_report",
        extra={"recipient": validated_email, "file_path": str(safe_path)},
    )

    try:
        df = load_dataframe(safe_path)
        aggregates = compute_aggregates(df)
    except AnalyticsError as exc:
        raise ValueError(str(exc)) from exc

    summary, llm_note = _generate_narrative_safe(df, aggregates)
    sent, err = send_summary_email(
        to_email=validated_email,
        summary=summary,
        aggregates=aggregates,
        llm_note=llm_note,
    )

    return {
        "file_path": str(safe_path),
        "email": validated_email,
        "email_sent": sent,
        "email_error": err,
        "summary": summary,
        "llm_note": llm_note,
        "totals": aggregates.get("totals"),
    }


@mcp.resource("sales://schema", mime_type="application/json")
def get_sales_schema() -> str:
    """Return supported file constraints, auto-detected column synonyms, and sample schema."""
    schema = {
        "supported_extensions": list(ALLOWED_EXTENSIONS),
        "limits": {
            "max_file_size_bytes": MAX_FILE_SIZE_BYTES,
            "max_file_size_mb": MAX_FILE_SIZE_BYTES // (1024 * 1024),
            "max_rows": MAX_ROWS,
            "max_worksheet_cells": MAX_WORKSHEET_CELLS,
            "max_xlsx_expanded_bytes": MAX_XLSX_EXPANDED_BYTES,
        },
        "auto_detected_columns": {
            "revenue": ["revenue", "total_revenue", "sales", "total_sales", "amount", "total"],
            "units": ["units_sold", "units", "quantity", "qty", "items_sold", "volume"],
            "date": ["date", "order_date", "sale_date", "month", "period"],
            "categorical_roles": {
                "product": ["product", "product_name", "item", "sku", "product_category"],
                "category": ["category", "product_category", "segment", "department"],
                "region": ["region", "territory", "area", "market", "country", "location"],
                "rep": ["sales_rep", "rep", "representative", "salesperson", "agent"],
                "status": ["status", "order_status", "fulfillment_status", "stage"],
            },
        },
        "sample_columns": [
            "Date",
            "Product_Category",
            "Region",
            "Units_Sold",
            "Unit_Price",
            "Revenue",
            "Status",
            "Sales_Rep",
        ],
    }
    return json.dumps(schema, indent=2)


@mcp.prompt()
def executive_summary(file_path: str, audience: str = "executive leadership") -> str:
    """Prompt template guiding an AI client to analyze a sales file and draft an executive summary."""
    return (
        f"Analyze the sales dataset at '{file_path}' for {audience}.\n"
        "1. Read resource `sales://schema` if you need supported columns and validation constraints.\n"
        "2. Call `analyze_sales_file(file_path=...)` to obtain full-dataset totals, breakdowns, and outliers.\n"
        "3. Call `get_top_performers(file_path=..., group_by='product', limit=5)` and "
        "`get_top_performers(file_path=..., group_by='region', limit=5)` for segment rankings.\n"
        "4. Call `get_sales_trends(file_path=...)` to inspect month-over-month and weekly trajectories.\n"
        "5. Present a concise briefing covering: headline totals, growth/trend inflection points, "
        "top/bottom categories and regions, flagged outliers/cancellations, and 3 concrete actions."
    )


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        stream=sys.stderr,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    mcp.run(transport="stdio", show_banner=False)


if __name__ == "__main__":
    main()
