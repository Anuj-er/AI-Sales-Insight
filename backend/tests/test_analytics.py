from pathlib import Path

import pandas as pd
import pytest

from services.analytics import (
    MAX_FILE_SIZE_BYTES,
    MAX_ROWS,
    EmptyDatasetError,
    FileTooLargeError,
    InvalidFileTypeError,
    RowLimitExceededError,
    compute_aggregates,
    detect_columns,
    load_dataframe,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SAMPLE_CSV = REPO_ROOT / "upload.csv"


def test_upload_csv_aggregates_are_exact():
    df = load_dataframe(SAMPLE_CSV)
    agg = compute_aggregates(df)

    assert agg["row_count"] == 12
    assert agg["totals"]["revenue"] == 1273400.0
    assert agg["totals"]["units"] == 1110
    assert agg["date_range"] == {"start": "2026-01-05", "end": "2026-03-12"}

    categories = {row["name"]: row for row in agg["group_bys"]["Product_Category"]}
    assert categories["Electronics"]["revenue"] == 1037750.0
    assert categories["Furniture"]["revenue"] == 145000.0
    assert categories["Home Appliances"]["revenue"] == 90650.0

    regions = {row["name"]: row for row in agg["group_bys"]["Region"]}
    assert regions["North"]["revenue"] == 726500.0
    assert regions["South"]["revenue"] == 228250.0
    assert regions["West"]["revenue"] == 204250.0
    assert regions["East"]["revenue"] == 114400.0

    monthly = {row["period"]: row for row in agg["monthly_trend"]}
    assert list(monthly.keys()) == ["2026-01", "2026-02", "2026-03"]
    assert monthly["2026-01"]["revenue"] == 363250.0
    assert monthly["2026-02"]["revenue"] == 572900.0
    assert monthly["2026-03"]["revenue"] == 337250.0

    assert len(agg["weekly_trend"]) == 10
    assert agg["top_5_by_revenue"][0]["Revenue"] == 262500
    assert agg["bottom_5_by_revenue"][0]["Revenue"] == 20000


def test_column_synonym_detection_case_insensitive():
    df = pd.DataFrame(
        {
            "Order_Date": ["2026-01-01", "2026-02-01"],
            "ITEM": ["Widget", "Gadget"],
            "Territory": ["EMEA", "APAC"],
            "QTY": [10, 5],
            "SALES": [1000.0, 500.0],
        }
    )
    detected = detect_columns(df)
    assert detected["date"] == "Order_Date"
    assert detected["revenue"] == "SALES"
    assert detected["units"] == "QTY"
    assert detected["roles"]["product"] == "ITEM"
    assert detected["roles"]["region"] == "Territory"


def test_outliers_detected_with_iqr():
    df = pd.DataFrame(
        {
            "Product": [f"P{i}" for i in range(8)],
            "Revenue": [100, 105, 110, 102, 98, 104, 101, 50000],
        }
    )
    agg = compute_aggregates(df)
    outliers = agg["outliers"]["records"]
    assert len(outliers) == 1
    assert outliers[0]["Product"] == "P7"
    assert outliers[0]["Revenue"] == 50000


def test_load_dataframe_validation_errors():
    with pytest.raises(EmptyDatasetError):
        load_dataframe(b"", filename="empty.csv")

    with pytest.raises(EmptyDatasetError):
        load_dataframe(b"Date,Revenue\n", filename="headers_only.csv")

    with pytest.raises(InvalidFileTypeError):
        load_dataframe(b"hello", filename="bad.txt")

    with pytest.raises(FileTooLargeError):
        oversize = b"a" * (MAX_FILE_SIZE_BYTES + 1)
        load_dataframe(oversize, filename="huge.csv")


def test_load_dataframe_rejects_over_row_limit():
    # Generate CSV with MAX_ROWS + 1 rows quickly
    header = b"Revenue\n"
    rows = b"1\n" * (MAX_ROWS + 1)
    with pytest.raises(RowLimitExceededError):
        load_dataframe(header + rows, filename="too_many_rows.csv")


def test_duplicate_columns_return_400():
    # CSV with duplicate column names must raise InvalidFileTypeError (HTTP 400), not 500.
    csv_bytes = b"Revenue,Revenue,Units_Sold\n100,200,10\n"
    with pytest.raises(InvalidFileTypeError) as exc_info:
        load_dataframe(csv_bytes, filename="dup_cols.csv")
    assert "Duplicate" in str(exc_info.value)


def test_nan_revenue_excluded_from_avg_and_median():
    """NaN revenue rows must NOT be treated as 0 when computing mean/median."""
    from services.analytics import compute_aggregates

    # 3 rows: revenue 100, 200, NaN
    # Correct avg = (100+200)/2 = 150.0, not (100+200+0)/3 = 100.0
    csv_bytes = b"Region,Revenue,Units_Sold\nA,100,10\nB,200,20\nC,,5\n"
    df = load_dataframe(csv_bytes, filename="nan_rev.csv")
    result = compute_aggregates(df)
    totals = result["totals"]
    assert totals["average_revenue"] == 150.0, (
        f"average_revenue should be 150.0 (NaN excluded), got {totals['average_revenue']}"
    )
    assert totals["median_revenue"] == 150.0, (
        f"median_revenue should be 150.0 (NaN excluded), got {totals['median_revenue']}"
    )


def test_total_units_column_not_mistaken_for_revenue():
    """'total' synonym must NOT match 'Total_Units' as a revenue column."""
    from services.analytics import detect_columns

    # Only a Total_Units column — no genuine revenue column present.
    csv_bytes = b"Region,Total_Units\nA,100\nB,200\n"
    df = load_dataframe(csv_bytes, filename="total_units_only.csv")
    detected = detect_columns(df)
    assert detected["revenue"] is None, (
        f"revenue should be None when only 'Total_Units' exists, got {detected['revenue']!r}"
    )
