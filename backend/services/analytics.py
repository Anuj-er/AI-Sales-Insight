from __future__ import annotations

import io
import math
import re
from zipfile import ZipFile
from pathlib import Path
from typing import Any, Union

import pandas as pd

MAX_FILE_SIZE_BYTES = 10 * 1024 * 1024  # 10 MB
MAX_XLSX_EXPANDED_BYTES = 64 * 1024 * 1024
MAX_WORKSHEET_CELLS = 2_000_000
MAX_ROWS = 100_000
ALLOWED_EXTENSIONS = (".csv", ".xlsx")


class AnalyticsError(Exception):
    """Base error for dataset loading, validation, and aggregation."""

    status_code: int = 400

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        if status_code is not None:
            self.status_code = status_code


class InvalidFileTypeError(AnalyticsError):
    status_code = 400


class EmptyDatasetError(AnalyticsError):
    status_code = 400


class FileTooLargeError(AnalyticsError):
    status_code = 413


class RowLimitExceededError(AnalyticsError):
    status_code = 400


_REVENUE_SYNONYMS = [
    "revenue",
    "total_revenue",
    "sales",
    "total_sales",
    "amount",
    "total_amount",
    "total",
    "gross_sales",
    "net_sales",
    "sale_amount",
    "order_total",
    "value",
]

_UNITS_SYNONYMS = [
    "units_sold",
    "units",
    "quantity",
    "qty",
    "unit_sold",
    "items_sold",
    "volume",
    "sold_units",
]

_UNIT_PRICE_SYNONYMS = [
    "unit_price",
    "price",
    "item_price",
    "rate",
]

_DATE_SYNONYMS = [
    "date",
    "order_date",
    "sale_date",
    "sales_date",
    "transaction_date",
    "invoice_date",
    "month",
    "period",
    "created_at",
    "timestamp",
]

_ROLE_SYNONYMS: dict[str, list[str]] = {
    "product": [
        "product",
        "product_name",
        "item",
        "item_name",
        "sku",
        "product_category",
        "line_item",
    ],
    "category": [
        "category",
        "product_category",
        "sub_category",
        "subcategory",
        "segment",
        "department",
        "product_line",
    ],
    "region": [
        "region",
        "territory",
        "area",
        "market",
        "country",
        "state",
        "location",
        "zone",
        "city",
    ],
    "rep": [
        "sales_rep",
        "rep",
        "representative",
        "salesperson",
        "sales_person",
        "agent",
        "owner",
        "account_manager",
        "seller",
    ],
    "status": [
        "status",
        "order_status",
        "fulfillment_status",
        "delivery_status",
        "stage",
    ],
}


def _normalize_col(name: Any) -> str:
    text = str(name).strip().lower()
    text = re.sub(r"[\s\-/]+", "_", text)
    text = re.sub(r"_+", "_", text).strip("_")
    return text


def _to_numeric_series(series: "pd.Series | pd.DataFrame") -> pd.Series:
    # Guard: duplicate column names cause df[col] to return a DataFrame.
    if isinstance(series, pd.DataFrame):
        raise InvalidFileTypeError(
            "Duplicate column name detected; cannot convert to numeric series."
        )
    if not pd.api.types.is_numeric_dtype(series):
        series = series.astype(str).str.strip().str.replace(r"[$€£₹,]", "", regex=True)
    numeric = pd.to_numeric(series, errors="coerce")
    if numeric.isin([math.inf, -math.inf]).any():
        raise InvalidFileTypeError("Sales metrics must contain finite numbers.")
    return numeric


def _is_mostly_numeric(series: pd.Series) -> bool:
    non_null = series.dropna()
    if non_null.empty:
        return False
    numeric = _to_numeric_series(non_null)
    return float(numeric.notna().mean()) >= 0.5


def _parse_datetime_series(series: pd.Series) -> pd.Series:
    if pd.api.types.is_numeric_dtype(series):
        return pd.Series(pd.NaT, index=series.index, dtype="datetime64[ns]")
    # UTC gives timestamps with differing offsets one consistent reporting period.
    return pd.to_datetime(series, errors="coerce", format="mixed", utc=True).dt.tz_localize(None)


def _is_mostly_datetime(series: pd.Series) -> bool:
    non_null = series.dropna()
    if non_null.empty:
        return False
    parsed = _parse_datetime_series(non_null)
    return float(parsed.notna().mean()) >= 0.5


def _json_safe(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, pd.Timestamp):
        if pd.isna(value):
            return None
        return value.strftime("%Y-%m-%d")
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        return round(value, 4) if abs(value - round(value, 2)) > 1e-6 else round(value, 2)
    if hasattr(value, "item"):
        try:
            return _json_safe(value.item())
        except Exception:
            pass
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    return value


def validate_file_extension(filename: str | None) -> str:
    if not filename or not filename.strip():
        raise InvalidFileTypeError("Filename is required.")
    ext = Path(filename.strip()).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise InvalidFileTypeError(
            "Invalid file type. Please upload a .csv or .xlsx file."
        )
    return ext


def load_dataframe(
    source: Union[str, Path, bytes],
    filename: str | None = None,
    max_bytes: int = MAX_FILE_SIZE_BYTES,
    max_rows: int = MAX_ROWS,
) -> pd.DataFrame:
    """Load and validate a CSV or XLSX sales dataset from a path or raw bytes."""
    if isinstance(source, (str, Path)):
        path = Path(source).expanduser()
        if not path.exists() or not path.is_file():
            raise InvalidFileTypeError(f"File not found: {path}")
        ext = validate_file_extension(path.name)
        size = path.stat().st_size
        if size == 0:
            raise EmptyDatasetError("The uploaded file is empty.")
        if size > max_bytes:
            raise FileTooLargeError(
                f"File exceeds the maximum allowed size of {max_bytes // (1024 * 1024)} MB."
            )
        raw_bytes = path.read_bytes()
    elif isinstance(source, (bytes, bytearray)):
        ext = validate_file_extension(filename)
        raw_bytes = bytes(source)
        if len(raw_bytes) == 0:
            raise EmptyDatasetError("The uploaded file is empty.")
        if len(raw_bytes) > max_bytes:
            raise FileTooLargeError(
                f"File exceeds the maximum allowed size of {max_bytes // (1024 * 1024)} MB."
            )
    else:
        raise InvalidFileTypeError("Unsupported data source.")

    try:
        buffer = io.BytesIO(raw_bytes)
        if ext == ".csv":
            header = pd.read_csv(buffer, header=None, nrows=1, dtype=str, keep_default_na=False)
            buffer.seek(0)
            chunks = []
            row_count = 0
            with pd.read_csv(buffer, chunksize=max_rows + 1) as reader:
                for chunk in reader:
                    if not isinstance(chunk.index, pd.RangeIndex):
                        raise InvalidFileTypeError("A CSV row contains more fields than the header.")
                    chunk = chunk.dropna(how="all")
                    row_count += len(chunk)
                    if row_count > max_rows:
                        raise RowLimitExceededError(f"Dataset exceeds the limit of {max_rows:,} rows.")
                    chunks.append(chunk)
            df = chunks[0] if len(chunks) == 1 else pd.concat(chunks, ignore_index=True)
        else:
            with ZipFile(buffer) as archive:
                if sum(entry.file_size for entry in archive.infolist()) > MAX_XLSX_EXPANDED_BYTES:
                    raise FileTooLargeError("Expanded workbook exceeds the 64 MiB limit.")
            with pd.ExcelFile(buffer, engine="openpyxl") as workbook:
                # Bound the rectangular allocation pandas makes for a sparse sheet.
                sheet = workbook.book.worksheets[0]
                sheet.reset_dimensions()
                width = 0
                data_rows = 0
                for row_number, row in enumerate(sheet.values, start=1):
                    width = max(width, len(row), 1)
                    if row_number * width > MAX_WORKSHEET_CELLS:
                        raise FileTooLargeError("Worksheet exceeds the 2 million cell limit.")
                    if row_number > 1 and any(value is not None for value in row):
                        data_rows += 1
                        if data_rows > max_rows:
                            raise RowLimitExceededError(f"Dataset exceeds the limit of {max_rows:,} rows.")
                header = workbook.parse(header=None, nrows=1, dtype=str, keep_default_na=False)
                df = workbook.parse().dropna(how="all")
    except AnalyticsError:
        raise
    except pd.errors.EmptyDataError as exc:
        raise EmptyDatasetError("The uploaded file is empty.") from exc
    except Exception as exc:
        raise InvalidFileTypeError(f"Unable to parse {ext} file.") from exc

    if df.empty or header.empty:
        raise EmptyDatasetError("The uploaded file is empty.")

    # Inspect the original header before pandas renames duplicate columns.
    names = header.iloc[0].astype(str).str.strip()
    df.columns = [str(col).strip() for col in df.columns]
    if names[names != ""].duplicated().any() or df.columns.has_duplicates:
        raise InvalidFileTypeError("Duplicate column names detected. Please rename the duplicate columns.")

    return df


def _find_best_column(
    df: pd.DataFrame,
    synonyms: list[str],
    exclude: set[str],
    *,
    require_numeric: bool = False,
    require_datetime: bool = False,
    allow_substring: bool = True,
    substring_blocklist: tuple[str, ...] = (),
) -> str | None:
    norm_to_cols: dict[str, list[str]] = {}
    for col in df.columns:
        if col in exclude:
            continue
        norm = _normalize_col(col)
        norm_to_cols.setdefault(norm, []).append(col)

    def _valid(col: str) -> bool:
        if require_numeric and not _is_mostly_numeric(df[col]):
            return False
        if require_datetime and not _is_mostly_datetime(df[col]):
            return False
        return True

    # 1. Exact synonym match in priority order
    for syn in synonyms:
        for col in norm_to_cols.get(syn, []):
            if _valid(col):
                return col

    # 2. Substring match fallback (only on tokens that aren't blocked)
    if allow_substring:
        for syn in synonyms:
            for col in df.columns:
                if col in exclude:
                    continue
                norm = _normalize_col(col)
                if any(blk in norm for blk in substring_blocklist):
                    continue
                if syn in norm and _valid(col):
                    return col

    return None


def detect_columns(df: pd.DataFrame) -> dict[str, Any]:
    """Case-insensitively auto-detect metric, date, and categorical columns."""
    used: set[str] = set()

    date_col = _find_best_column(
        df,
        _DATE_SYNONYMS,
        used,
        require_datetime=True,
        allow_substring=True,
    )
    if date_col:
        used.add(date_col)

    unit_price_col = _find_best_column(
        df,
        _UNIT_PRICE_SYNONYMS,
        used,
        require_numeric=True,
        allow_substring=False,
    )
    if unit_price_col:
        used.add(unit_price_col)

    revenue_col = _find_best_column(
        df,
        _REVENUE_SYNONYMS,
        used,
        require_numeric=True,
        allow_substring=True,
        # Block bare short synonyms like "total"/"value" from matching
        # quantity-flavoured columns (e.g. Total_Units, qty_count).
        substring_blocklist=("unit_price", "price", "rep", "person", "tax", "unit", "qty", "quantity", "count", "volume", "items_sold"),
    )
    if revenue_col:
        used.add(revenue_col)

    units_col = _find_best_column(
        df,
        _UNITS_SYNONYMS,
        used,
        require_numeric=True,
        allow_substring=True,
        substring_blocklist=("unit_price", "price"),
    )
    if units_col:
        used.add(units_col)

    # Detect semantic categorical roles independently (product & category can share
    # e.g. Product_Category if only one exists, while preferring distinct matches).
    roles: dict[str, str | None] = {}
    for role, synonyms in _ROLE_SYNONYMS.items():
        match = _find_best_column(
            df,
            synonyms,
            used,
            require_numeric=False,
            allow_substring=True,
        )
        roles[role] = match

    # All categorical columns (exclude date and numeric metric columns)
    categorical_cols: list[str] = []
    role_col_set = {col for col in roles.values() if col is not None}
    for col in df.columns:
        if col in used:
            continue
        series = df[col]
        is_text_or_cat = (
            pd.api.types.is_object_dtype(series)
            or pd.api.types.is_string_dtype(series)
            or isinstance(series.dtype, pd.CategoricalDtype)
            or pd.api.types.is_bool_dtype(series)
        )
        if is_text_or_cat or col in role_col_set:
            categorical_cols.append(col)

    return {
        "revenue": revenue_col,
        "units": units_col,
        "unit_price": unit_price_col,
        "date": date_col,
        "roles": roles,
        "categorical": categorical_cols,
    }


def resolve_group_by_column(
    df: pd.DataFrame,
    group_by: str,
    detected: dict[str, Any] | None = None,
) -> str:
    """Resolve a semantic role name ('product', 'region', etc.) or column name to an actual column."""
    if detected is None:
        detected = detect_columns(df)

    # Exact column name match first (case-sensitive then case-insensitive)
    if group_by in df.columns:
        return group_by

    target_norm = _normalize_col(group_by)
    for col in df.columns:
        if _normalize_col(col) == target_norm:
            return col

    # Semantic role match
    roles = detected.get("roles", {})
    if target_norm in roles and roles[target_norm]:
        return roles[target_norm]

    # Synonym match against role synonyms
    for role, synonyms in _ROLE_SYNONYMS.items():
        if target_norm == role or target_norm in synonyms:
            if roles.get(role):
                return roles[role]

    available = ", ".join(detected.get("categorical", []) or list(df.columns))
    raise AnalyticsError(
        f"Could not find group_by column '{group_by}'. Available columns: {available}"
    )


def _aggregate_frame(
    work_df: pd.DataFrame,
    group_col: str | list[str],
    has_revenue: bool,
    has_units: bool,
    total_revenue: float | None,
    sort_by_period: bool = False,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    grouped = work_df.groupby(group_col, dropna=False, sort=sort_by_period)
    table = grouped.size().to_frame("row_count")
    table["revenue"] = grouped["_rev"].sum() if has_revenue else None
    table["units"] = grouped["_units"].sum() if has_units else None
    if not sort_by_period:
        metric = "revenue" if has_revenue else "units"
        keys = [metric, "row_count"] if has_revenue or has_units else ["row_count"]
        table = table.sort_values(keys, ascending=False, kind="stable")
    if limit is not None and len(table) > limit:
        top, rest = table.iloc[:limit].copy(), table.iloc[limit:]
        label = "Other"
        while label in top.index:
            label += " (remaining)"
        top.loc[label] = {
            "row_count": int(rest["row_count"].sum()),
            "revenue": rest["revenue"].sum() if has_revenue else None,
            "units": rest["units"].sum() if has_units else None,
        }
        table = top
    if has_revenue and total_revenue:
        table["revenue_share_pct"] = table["revenue"] / total_revenue * 100
    else:
        table["revenue_share_pct"] = 0.0 if has_revenue else None
    if table.isin([math.inf, -math.inf]).any().any():
        raise InvalidFileTypeError("Grouped metrics exceed the supported numeric range.")
    for column in ("revenue", "units", "revenue_share_pct"):
        if pd.api.types.is_numeric_dtype(table[column]):
            table[column] = table[column].map(lambda value: round(value, 2))
    table.index.name = "name"
    return table.reset_index().to_dict("records")


def _serialize_records(frame: pd.DataFrame) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for _, row in frame.iterrows():
        records.append({str(col): _json_safe(row[col]) for col in frame.columns})
    return records


def compute_aggregates(
    df: pd.DataFrame,
    detected: dict[str, Any] | None = None,
    *,
    group_limit: int = 50,
) -> dict[str, Any]:
    """Compute full-dataset totals, categorical group-bys, trends, top/bottom 5, and outliers."""
    if df.empty:
        raise EmptyDatasetError("The uploaded file is empty.")

    if detected is None:
        detected = detect_columns(df)

    rev_col = detected.get("revenue")
    units_col = detected.get("units")
    date_col = detected.get("date")
    cat_cols: list[str] = detected.get("categorical", [])
    roles: dict[str, str | None] = detected.get("roles", {})

    work = pd.DataFrame(index=df.index)
    has_revenue = rev_col is not None
    has_units = units_col is not None

    if has_revenue:
        rev_numeric = _to_numeric_series(df[rev_col]).astype(float)
        work["_rev"] = rev_numeric
        revenue_sum = float(work["_rev"].sum())
        total_revenue = round(revenue_sum, 2)
        # Use dropna so NaN rows don't drag the mean/median toward 0
        rev_valid = rev_numeric.dropna()
        avg_revenue = (
            round(float(rev_valid.mean()), 2) if not rev_valid.empty else None
        )
        median_revenue = (
            round(float(rev_valid.median()), 2) if not rev_valid.empty else None
        )
    else:
        revenue_sum = None
        total_revenue = None
        avg_revenue = None
        median_revenue = None

    if has_units:
        work["_units"] = _to_numeric_series(df[units_col]).astype(float)
        units_sum = float(work["_units"].sum())
        total_units: int | float | None = (
            int(units_sum) if units_sum.is_integer() else round(units_sum, 2)
        )
    else:
        total_units = None

    if any(value is not None and not math.isfinite(value) for value in (total_revenue, total_units, avg_revenue, median_revenue)):
        raise InvalidFileTypeError("Combined sales metrics exceed the supported numeric range.")

    # Retain named business dimensions even when they contain many distinct values.
    group_bys: dict[str, list[dict[str, Any]]] = {}
    for col in cat_cols:
        labels = df[col].astype("string").fillna("Unknown").str.strip().replace("", "Unknown")
        cardinality = labels.nunique()
        if col not in roles.values() and (cardinality > 50 or (cardinality > 10 and cardinality / len(df) > 0.20)):
            continue
        group_bys[col] = _aggregate_frame(
            work.assign(_grp=labels), "_grp", has_revenue, has_units, revenue_sum, limit=group_limit
        )

    top_performers: dict[str, list[dict[str, Any]]] = {}
    for role, col in roles.items():
        if col and col in group_bys:
            top_performers[role] = group_bys[col][:5]

    # Monthly and weekly trends if date column exists
    date_range: dict[str, str] | None = None
    monthly_trend: list[dict[str, Any]] = []
    weekly_trend: list[dict[str, Any]] = []

    if date_col:
        parsed_dates = _parse_datetime_series(df[date_col])
        valid_mask = parsed_dates.notna()
        if valid_mask.any():
            dated = work.loc[valid_mask].copy()
            dated["_dt"] = parsed_dates.loc[valid_mask]
            date_range = {
                "start": dated["_dt"].min().strftime("%Y-%m-%d"),
                "end": dated["_dt"].max().strftime("%Y-%m-%d"),
            }

            dated["_month"] = dated["_dt"].dt.to_period("M").astype(str)
            m_rows = _aggregate_frame(
                dated,
                "_month",
                has_revenue=has_revenue,
                has_units=has_units,
                total_revenue=revenue_sum,
                sort_by_period=True,
            )
            previous_month = None
            prev_rev: float | None = None
            for item in m_rows:
                period = item.pop("name")
                rev = item.get("revenue")
                mom_pct: float | None = None
                month = pd.Period(period, freq="M")
                if previous_month == month - 1 and rev is not None and prev_rev:
                    mom_pct = round(((rev - prev_rev) / abs(prev_rev)) * 100.0, 2)
                    if not math.isfinite(mom_pct):
                        raise InvalidFileTypeError("Monthly change exceeds the supported numeric range.")
                monthly_trend.append(
                    {
                        "period": period,
                        **item,
                        "revenue_mom_pct": mom_pct,
                    }
                )
                previous_month = month
                prev_rev = rev

            dated["_week_period"] = dated["_dt"].dt.to_period("W-SUN")
            dated["_week_start"] = dated["_week_period"].apply(
                lambda p: p.start_time.strftime("%Y-%m-%d")
            )
            w_rows = _aggregate_frame(
                dated,
                "_week_start",
                has_revenue=has_revenue,
                has_units=has_units,
                total_revenue=revenue_sum,
                sort_by_period=True,
            )
            for item in w_rows:
                period = item.pop("name")
                weekly_trend.append({"period": period, **item})

    # Top 5 and bottom 5 records by revenue (fallback to units if no revenue column)
    sort_col = "_rev" if has_revenue else ("_units" if has_units else None)
    if sort_col:
        ranked = work[sort_col].dropna()
        top_5_by_revenue = _serialize_records(df.loc[ranked.nlargest(5).index])
        bottom_5_by_revenue = _serialize_records(df.loc[ranked.nsmallest(5).index])
    else:
        top_5_by_revenue = []
        bottom_5_by_revenue = []

    # Outliers (IQR + negative values on primary numeric metric)
    outlier_metric_col = rev_col if has_revenue else units_col
    outlier_work_col = "_rev" if has_revenue else ("_units" if has_units else None)
    outlier_bounds: dict[str, float] | None = None
    outlier_records: list[dict[str, Any]] = []

    outlier_count = 0
    if outlier_work_col:
        series = work[outlier_work_col].dropna()
        negative = series < 0
        flags = negative.copy()
        below = above = pd.Series(False, index=series.index)
        if len(series) >= 4:
            q1, q3 = series.quantile([0.25, 0.75])
            iqr = q3 - q1
            lower, upper = q1 - 1.5 * iqr, q3 + 1.5 * iqr
            bounds = {"q1": q1, "q3": q3, "iqr": iqr, "lower": lower, "upper": upper}
            if not all(math.isfinite(value) for value in bounds.values()):
                raise InvalidFileTypeError("Outlier bounds exceed the supported numeric range.")
            outlier_bounds = {name: round(float(value), 2) for name, value in bounds.items()}
            below, above = series < lower, series > upper
            flags |= below | above
        outlier_count = int(flags.sum())
        for idx in series[flags].head(50).index:
            rec = {str(c): _json_safe(df.at[idx, c]) for c in df.columns}
            reasons = []
            if negative.at[idx]:
                reasons.append("Negative value")
            if below.at[idx]:
                reasons.append("Below IQR lower bound")
            if above.at[idx]:
                reasons.append("Above IQR upper bound")
            rec["_outlier_reason"] = "; ".join(reasons)
            outlier_records.append(rec)

    return {
        "row_count": int(len(df)),
        "column_count": int(len(df.columns)),
        "columns": [str(c) for c in df.columns],
        "detected_columns": detected,
        "totals": {
            "revenue": total_revenue,
            "units": total_units,
            "average_revenue": avg_revenue,
            "median_revenue": median_revenue,
            "row_count": int(len(df)),
        },
        "date_range": date_range,
        "group_bys": group_bys,
        "top_performers": top_performers,
        "monthly_trend": monthly_trend,
        "weekly_trend": weekly_trend,
        "top_5_by_revenue": top_5_by_revenue,
        "bottom_5_by_revenue": bottom_5_by_revenue,
        "outliers": {
            "metric": outlier_metric_col,
            "method": "IQR (1.5x)",
            "bounds": outlier_bounds,
            "count": outlier_count,
            "records": outlier_records,
        },
    }


def format_aggregates_for_prompt(aggregates: dict[str, Any], df: pd.DataFrame) -> str:
    """Format full-dataset aggregates and a small sample preview into concise text for an LLM."""
    totals = aggregates.get("totals", {})
    detected = aggregates.get("detected_columns", {})
    rank_metric = "Revenue" if detected.get("revenue") else "Units"
    lines = [
        f"Dataset Rows: {aggregates.get('row_count', 0)}",
        f"Columns: {', '.join(str(col)[:80] for col in df.columns[:30])}",
        f"Detected Revenue Column: {detected.get('revenue') or 'None'}",
        f"Detected Units Column: {detected.get('units') or 'None'}",
        f"Detected Date Column: {detected.get('date') or 'None'}",
        f"Total Revenue: {totals.get('revenue') if totals.get('revenue') is not None else 'N/A'}",
        f"Total Units Sold: {totals.get('units') if totals.get('units') is not None else 'N/A'}",
        f"Average Revenue per Record: {totals.get('average_revenue') if totals.get('average_revenue') is not None else 'N/A'}",
    ]
    if aggregates.get("date_range"):
        dr = aggregates["date_range"]
        lines.append(f"Date Range: {dr['start']} to {dr['end']}")

    for col, entries in aggregates.get("group_bys", {}).items():
        lines.append(f"\nBreakdown by {col} (top 10):")
        for item in entries[:10]:
            parts = [f"- {item['name']}: rows={item['row_count']}"]
            if item.get("revenue") is not None:
                parts.append(f"revenue={item['revenue']} ({item.get('revenue_share_pct', 0)}%)")
            if item.get("units") is not None:
                parts.append(f"units={item['units']}")
            lines.append(" | ".join(parts))

    if aggregates.get("monthly_trend"):
        lines.append("\nMonthly Trend (latest 24 observed months):")
        for m in aggregates["monthly_trend"][-24:]:
            mom = f", MoM={m['revenue_mom_pct']}%" if m.get("revenue_mom_pct") is not None else ""
            lines.append(
                f"- {m['period']}: revenue={m.get('revenue')}, units={m.get('units')}, rows={m['row_count']}{mom}"
            )

    if aggregates.get("top_5_by_revenue"):
        lines.append(f"\nTop 5 Records by {rank_metric}:")
        for rec in aggregates["top_5_by_revenue"]:
            lines.append(f"- {rec}")

    if aggregates.get("bottom_5_by_revenue"):
        lines.append(f"\nBottom 5 Records by {rank_metric}:")
        for rec in aggregates["bottom_5_by_revenue"]:
            lines.append(f"- {rec}")

    outliers = aggregates.get("outliers", {}).get("records", [])
    lines.append(f"\nOutliers Detected ({aggregates.get('outliers', {}).get('count', len(outliers))}):")
    for out in outliers[:10]:
        lines.append(f"- {out}")

    lines.append("\nSample Rows (up to 15):")
    lines.append(df.iloc[:15, :30].to_csv(index=False)[:2500])

    return "\n".join(line[:2500] for line in lines)[:16000]
