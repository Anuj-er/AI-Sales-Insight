export interface GroupRow {
  name: string;
  row_count: number;
  revenue: number | null;
  revenue_share_pct: number | null;
  units: number | null;
}

interface TrendRow {
  period: string;
  row_count: number;
  revenue: number | null;
  units: number | null;
  revenue_mom_pct: number | null;
}

export interface AnalyticsPayload {
  row_count: number;
  column_count: number;
  columns: string[];
  detected_columns: {
    revenue: string | null;
    units: string | null;
    date: string | null;
    roles: {
      product?: string | null;
      category?: string | null;
      region?: string | null;
      rep?: string | null;
      status?: string | null;
    };
    categorical: string[];
  };
  totals: {
    revenue: number | null;
    units: number | null;
    average_revenue: number | null;
    median_revenue: number | null;
    row_count: number;
  };
  date_range: { start: string; end: string } | null;
  group_bys: Record<string, GroupRow[]>;
  top_performers: Record<string, GroupRow[]>;
  monthly_trend: TrendRow[];
  top_5_by_revenue?: Record<string, unknown>[];
  bottom_5_by_revenue?: Record<string, unknown>[];
  outliers?: { count: number; method: string; records: Record<string, unknown>[] };
}

export function formatCurrency(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "N/A";
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: Number.isInteger(value) ? 0 : 2,
  }).format(value);
}

export function formatNumber(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "N/A";
  return new Intl.NumberFormat("en-US", {
    maximumFractionDigits: Number.isInteger(value) ? 0 : 2,
  }).format(value);
}
