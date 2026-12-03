import asyncio
import json
import os
from pathlib import Path
from unittest.mock import patch

import pytest
from fastmcp import Client

from mcp_server import (
    _SALES_DATA_DIR,
    analyze_sales_file,
    executive_summary,
    get_sales_schema,
    get_sales_trends,
    get_top_performers,
    mcp,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SAMPLE_CSV = str(REPO_ROOT / "upload.csv")


def test_mcp_analyze_sales_file_without_emailing(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)

    with patch("mcp_server.send_summary_email") as mock_email:
        res = analyze_sales_file(SAMPLE_CSV)

    mock_email.assert_not_called()
    assert res["email_sent"] is False
    assert res["analytics"]["row_count"] == 12
    assert res["analytics"]["totals"]["revenue"] == 1273400.0
    assert res["analytics"]["totals"]["units"] == 1110
    assert res["llm_note"] is not None


def test_mcp_get_top_performers_and_trends():
    top_products = get_top_performers(SAMPLE_CSV, group_by="product", limit=5)
    assert top_products["resolved_column"] == "Product_Category"
    assert top_products["performers"][0]["name"] == "Electronics"
    assert top_products["performers"][0]["revenue"] == 1037750.0

    top_regions = get_top_performers(SAMPLE_CSV, group_by="region", limit=2)
    assert top_regions["resolved_column"] == "Region"
    assert len(top_regions["performers"]) == 2
    assert top_regions["performers"][0]["name"] == "North"

    trends = get_sales_trends(SAMPLE_CSV)
    assert trends["date_column"] == "Date"
    assert len(trends["monthly_trend"]) == 3
    assert len(trends["weekly_trend"]) == 10


def test_mcp_validates_invalid_path_and_extension():
    # A path outside SALES_DATA_DIR must be rejected with Access denied before file checks.
    with pytest.raises(ValueError, match="Access denied|File not found"):
        analyze_sales_file("/nonexistent/path/data.csv")

    # A file inside SALES_DATA_DIR but with wrong extension must fail extension check.
    with pytest.raises(ValueError, match="Invalid file type"):
        get_sales_trends(str(REPO_ROOT / "README.md"))


def test_mcp_path_sandbox_rejects_outside_sales_data_dir(tmp_path):
    """Files outside SALES_DATA_DIR must be rejected even if they exist and have valid extensions."""
    # Create a valid-looking CSV outside the sales data dir
    evil_csv = tmp_path / "evil.csv"
    evil_csv.write_text("Revenue\n100\n")

    # Confirm the file is outside the sandbox
    assert not str(evil_csv).startswith(str(_SALES_DATA_DIR))

    with pytest.raises(ValueError, match="Access denied"):
        analyze_sales_file(str(evil_csv))

    with pytest.raises(ValueError, match="Access denied"):
        get_sales_trends(str(evil_csv))


def test_mcp_resource_prompt_and_client_registration():
    schema = json.loads(get_sales_schema())
    assert ".csv" in schema["supported_extensions"]
    assert schema["limits"]["max_rows"] == 100000

    prompt_text = executive_summary(SAMPLE_CSV)
    assert "analyze_sales_file" in prompt_text

    async def _inspect():
        async with Client(mcp) as client:
            tools = await client.list_tools()
            resources = await client.list_resources()
            prompts = await client.list_prompts()
            return (
                {t.name for t in tools},
                {str(r.uri) for r in resources},
                {p.name for p in prompts},
            )

    tool_names, resource_uris, prompt_names = asyncio.run(_inspect())
    assert tool_names == {
        "analyze_sales_file",
        "get_top_performers",
        "get_sales_trends",
        "email_sales_report",
    }
    assert "sales://schema" in resource_uris
    assert "executive_summary" in prompt_names


def test_get_top_performers_raises_on_missing_group_by_column():
    """get_top_performers must raise ValueError when the resolved column has no group-by aggregates
    (e.g. a numeric column, or a high-cardinality column skipped by M1)."""
    # Upload.csv has a revenue numeric column; asking to group_by='revenue' should
    # fail because numeric columns are not group-by dimensions.
    with pytest.raises(ValueError, match="no group-by aggregates"):
        get_top_performers(SAMPLE_CSV, group_by="revenue", limit=5)


def test_rankings_above_50_exclude_combined_bucket(tmp_path, monkeypatch):
    monkeypatch.setattr("mcp_server._SALES_DATA_DIR", tmp_path)
    path = tmp_path / "ranking.csv"
    path.write_text("Product,Amount\n" + "".join(f"p{i},{i}\n" for i in range(80)))
    rows = get_top_performers(str(path), "product", 60)["performers"]
    assert len(rows) == 60 and rows[-1]["name"] == "p20"
