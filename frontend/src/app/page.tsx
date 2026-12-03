"use client";

import { useEffect, useId, useRef, useState } from "react";
import { createBackendPoll, readUploadResponse, type BackendStatus } from "./backend-status";
import { reportNarrative } from "./narrative";
import type { ReactNode } from "react";
import Image from "next/image";
import { useDropzone } from "react-dropzone";
import {
  AlertCircle,
  CheckCircle,
  Clock,
  Download,
  FileText,
  Loader2,
  Mail,
  UploadCloud,
} from "lucide-react";

interface GroupRow {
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

interface AnalyticsPayload {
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
}

interface UploadResponsePayload {
  message?: string;
  email_sent?: boolean;
  email_error?: string;
  summary?: string | null;
  llm_note?: string | null;
  analytics?: AnalyticsPayload;
  report_html?: string;
  detail?: unknown;
}

function formatCurrency(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "N/A";
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: Number.isInteger(value) ? 0 : 2,
  }).format(value);
}

function formatNumber(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "N/A";
  return new Intl.NumberFormat("en-US", {
    maximumFractionDigits: Number.isInteger(value) ? 0 : 2,
  }).format(value);
}

function extractErrorMessage(detail: unknown): string {
  if (typeof detail === "string" && detail.trim()) {
    return detail;
  }
  if (Array.isArray(detail) && detail.length > 0) {
    const messages = detail
      .map((item) => {
        if (typeof item === "string") return item;
        if (item && typeof item === "object" && "msg" in item) {
          const msg = String((item as { msg: unknown }).msg);
          const loc =
            "loc" in item && Array.isArray((item as { loc: unknown }).loc)
              ? ((item as { loc: unknown[] }).loc.slice(-1)[0] ?? "")
              : "";
          return loc ? `${String(loc)}: ${msg}` : msg;
        }
        return "";
      })
      .filter(Boolean);
    if (messages.length > 0) {
      return messages.join("; ");
    }
  }
  return "An unexpected error occurred while processing your request.";
}

export default function Home() {
  const [file, setFile] = useState<File | null>(null);
  const [email, setEmail] = useState("");
  const [status, setStatus] = useState<"idle" | "loading" | "success" | "warning" | "error">("idle");
  const [message, setMessage] = useState("");
  const [result, setResult] = useState<(UploadResponsePayload & { narrative: ReactNode }) | null>(null);
  const [backendStatus, setBackendStatus] = useState<BackendStatus>("checking");
  const [healthCheckId, setHealthCheckId] = useState(0);

  const emailInputRef = useRef<HTMLInputElement>(null);
  const emailHelpId = useId();
  const productTableCaptionId = useId();
  const regionTableCaptionId = useId();
  const trendTableCaptionId = useId();

  useEffect(() => {
    const controller = new AbortController();
    const baseUrl = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000").replace(/\/+$/, "");
    const poll = createBackendPoll(baseUrl, controller.signal);
    let timer: ReturnType<typeof setTimeout>;

    async function check() {
      try {
        const { status, delay } = await poll();
        if (controller.signal.aborted) return;
        setBackendStatus(status);
        if (delay) timer = setTimeout(check, delay);
      } catch (error) {
        if (!controller.signal.aborted) throw error;
      }
    }
    void check();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [healthCheckId]);

  const retryHealth = () => {
    setBackendStatus("checking");
    setHealthCheckId(previous => previous + 1);
  };

  const onDrop = (acceptedFiles: File[]) => {
    if (acceptedFiles.length > 0) {
      setFile(acceptedFiles[0]);
      if (status === "error" || status === "warning") {
        setStatus("idle");
        setMessage("");
      }
    }
  };

  const { getRootProps, getInputProps, isDragActive } = useDropzone({
    onDrop,
    accept: {
      "text/csv": [".csv"],
      "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": [".xlsx"],
    },
    disabled: status === "loading",
    maxFiles: 1,
    maxSize: 10 * 1024 * 1024,
    onDropRejected: () => {
      setFile(null);
      setStatus("error");
      setMessage("Select one CSV or XLSX file up to 10 MiB.");
    },
  });

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (backendStatus !== "ready") {
      setStatus("error");
      setMessage(
        "The backend is still waking up — please wait until it is ready, then submit again. " +
          "It usually takes about 60 seconds from the first visit."
      );
      return;
    }
    if (!file) {
      setStatus("error");
      setMessage("Please select a .csv or .xlsx sales file before submitting.");
      return;
    }
    if (!email.trim()) {
      setStatus("error");
      setMessage("Please provide a valid recipient email address.");
      emailInputRef.current?.focus();
      return;
    }

    setStatus("loading");
    setMessage("");
    setResult(null);

    const formData = new FormData();
    formData.append("file", file, file.name);
    formData.append("email", email.trim());

    try {
      const response = await fetch("/api/upload", {
        method: "POST",
        body: formData,
      });

      if ([502, 503, 504].includes(response.status)) retryHealth();
      const data = await readUploadResponse(response) as UploadResponsePayload;
      if (!response.ok) {
        setStatus("error");
        setMessage(extractErrorMessage(data.detail ?? data.message));
        return;
      }

      setResult({ ...data, narrative: data.summary ? reportNarrative(data.report_html) : null });
      if (data.email_sent === false && data.analytics) {
        // Analytics succeeded but email delivery failed — warning, not success
        setStatus("warning");
        setMessage(`Analytics computed. ${data.email_error || "Email delivery could not be confirmed."}`);
      } else {
        setStatus("success");
        setMessage(
          data.message || "Summary successfully generated and sent! Check your inbox."
        );
      }
      setBackendStatus("ready");
    } catch (error) {
      setStatus("error");
      if (error instanceof TypeError) {
        retryHealth();
        setMessage("The connection ended before delivery was confirmed. Check your inbox before resubmitting.");
      } else {
        setMessage(error instanceof Error ? error.message : "The upload could not be confirmed.");
      }
    }
  };

  const handleDownloadReport = () => {
    if (!result) return;
    const content = result.report_html || result.summary || JSON.stringify(result.analytics, null, 2);
    const blob = new Blob([content], { type: result.report_html ? "text/html;charset=utf-8" : "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = result.report_html ? "sales-insight-report.html" : "sales-insight-report.txt";
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  };

  const analytics = result?.analytics;
  const productColName =
    analytics?.detected_columns.roles.product ||
    analytics?.detected_columns.roles.category ||
    analytics?.detected_columns.categorical?.[0] ||
    null;
  const productRows: GroupRow[] =
    (productColName ? analytics?.group_bys[productColName]?.slice(0, 5) : undefined) ||
    analytics?.top_performers?.product ||
    analytics?.top_performers?.category ||
    [];

  const regionColName = analytics?.detected_columns.roles.region || null;
  const regionRows: GroupRow[] =
    (regionColName ? analytics?.group_bys[regionColName]?.slice(0, 5) : undefined) ||
    analytics?.top_performers?.region ||
    [];

  const monthlyTrend = analytics?.monthly_trend || [];

  return (
    <main className="min-h-screen bg-linear-to-b from-emerald-50 via-slate-50 to-slate-50 flex flex-col items-center px-4 py-8 sm:px-6 sm:py-12">
      <header className="w-full max-w-xl mb-6">
        <div className="flex items-center gap-3 mb-6">
          <Image src="/logo.png" alt="" width={40} height={40} className="rounded-xl" />
          <span className="text-sm font-semibold tracking-tight text-slate-800">Sales Insight Automator</span>
        </div>
        <h1 className="text-3xl sm:text-4xl font-semibold tracking-tight text-slate-950">Create a sales report</h1>
        <p className="mt-2 max-w-lg text-base leading-relaxed text-slate-600">
          Upload a spreadsheet to review sales trends and top performers, then download your report or receive it by email.
        </p>
      </header>

      {/* Wake-on-demand notice */}
      {(backendStatus === "waking" || backendStatus === "waiting") && (
        <div
          role="status"
          aria-live="polite"
          className="w-full max-w-xl mb-4 flex items-center gap-2.5 px-4 py-3 rounded-xl bg-amber-50 border border-amber-200 text-amber-900 text-xs"
        >
          <Clock className="w-4 h-4 shrink-0 text-amber-600" aria-hidden="true" />
          <span>
            {backendStatus === "waking"
              ? "The backend is starting. You can fill out the form while it boots."
              : "The backend is unavailable. Checking again in 30 seconds."}
          </span>
          {backendStatus === "waiting" && (
            <button type="button" onClick={retryHealth} className="underline">Check now</button>
          )}
        </div>
      )}
      {backendStatus === "checking" && (
        <div
          role="status"
          aria-live="polite"
          className="w-full max-w-xl mb-4 flex items-center gap-2.5 px-4 py-3 rounded-xl bg-slate-50 border border-slate-200 text-slate-700 text-xs"
        >
          <Loader2 className="w-4 h-4 shrink-0 animate-spin" aria-hidden="true" />
          <span>Checking if the backend is up…</span>
        </div>
      )}

      {/* Upload Form Card */}
      <section
        aria-label="Upload sales dataset"
        className="w-full max-w-xl bg-white rounded-2xl border border-slate-200 shadow-lg shadow-slate-900/5 p-5 sm:p-8"
      >
        <form onSubmit={handleSubmit} noValidate className="space-y-5">
          {/* File upload zone */}
          <div className="space-y-1.5">
            <span className="block text-xs font-semibold text-slate-600 uppercase tracking-wider">
              Data File <span aria-hidden="true">*</span>
            </span>
            <div
              {...getRootProps()}
              className={`rounded-xl p-6 flex flex-col items-center justify-center cursor-pointer transition-all duration-200 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-emerald-600 ${
                isDragActive
                  ? "border-2 border-emerald-400 bg-emerald-50"
                  : file
                  ? "border border-slate-300 bg-slate-50"
                  : "border-2 border-dashed border-emerald-700/35 bg-emerald-50/40 hover:bg-emerald-50 hover:border-emerald-600"
              }`}
            >
              <input {...getInputProps({ "aria-label": "Upload CSV or XLSX sales file" })} />
              {file ? (
                <div className="flex items-center gap-3 w-full">
                  <div className="w-9 h-9 rounded-lg bg-emerald-50 border border-emerald-200 flex items-center justify-center shrink-0">
                    <FileText className="w-4 h-4 text-emerald-600" aria-hidden="true" />
                  </div>
                  <div className="min-w-0 flex-1">
                    <p className="text-sm font-medium text-slate-800 truncate">{file.name}</p>
                    <p className="text-xs text-slate-500 mt-0.5">
                      {(file.size / 1024).toFixed(1)} KB &middot; click to change
                    </p>
                  </div>
                </div>
              ) : (
                <>
                  <div
                    className={`w-10 h-10 rounded-xl flex items-center justify-center mb-3 ${
                      isDragActive ? "bg-emerald-100" : "bg-slate-100"
                    }`}
                  >
                    <UploadCloud
                      className={`w-5 h-5 ${isDragActive ? "text-emerald-600" : "text-slate-500"}`}
                      aria-hidden="true"
                    />
                  </div>
                  <p className="text-sm font-medium text-slate-700">
                    {isDragActive ? "Release to upload" : "Choose a file or drag it here"}
                  </p>
                  <p className="text-xs text-slate-500 mt-1">
                    CSV or XLSX &middot; up to 10 MiB, subject to the host’s upload limit
                  </p>
                </>
              )}
            </div>
          </div>

          {/* Email input */}
          <div className="space-y-1.5">
            <label
              htmlFor="email"
              className="block text-xs font-semibold text-slate-600 uppercase tracking-wider"
            >
              Recipient Email <span aria-hidden="true">*</span>
            </label>
            <p id={emailHelpId} className="text-xs text-slate-500">
              Executive summary and tables will be sent to this address.
            </p>
            <div className="relative">
              <Mail
                className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-slate-400 pointer-events-none"
                aria-hidden="true"
              />
              <input
                ref={emailInputRef}
                type="email"
                id="email"
                name="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="executive@company.com"
                autoComplete="email"
                autoCorrect="off"
                autoCapitalize="none"
                spellCheck={false}
                aria-describedby={emailHelpId}
                className="w-full min-h-12 pl-9 pr-4 py-2.5 text-base sm:text-sm border border-slate-300 rounded-xl bg-white text-slate-900 placeholder-slate-400 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-emerald-600 transition-all"
                required
              />
            </div>
          </div>

          {/* Submit */}
          <button
            type="submit"
            disabled={status === "loading" || backendStatus !== "ready"}
            className="w-full min-h-12 bg-emerald-800 hover:bg-emerald-900 active:bg-emerald-950 text-white text-sm font-medium py-2.5 px-4 rounded-xl flex items-center justify-center gap-2 transition-all duration-150 disabled:opacity-50 disabled:cursor-not-allowed focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-emerald-600"
          >
            {status === "loading" ? (
              <>
                <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" />
                Processing…
              </>
            ) : backendStatus !== "ready" ? (
              "Waiting for backend…"
            ) : (
              "Generate & send report"
            )}
          </button>

          {/* Status feedback */}
          {status !== "idle" && status !== "loading" && (
            <div
              role={status === "error" ? "alert" : "status"}
              aria-live={status === "error" ? "assertive" : "polite"}
              className={`flex items-start gap-2.5 p-3.5 rounded-xl text-sm border ${
                status === "success"
                  ? "bg-emerald-50 border-emerald-200 text-emerald-900"
                  : status === "warning"
                    ? "bg-amber-50 border-amber-200 text-amber-900"
                    : "bg-red-50 border-red-200 text-red-800"
              }`}
            >
              {status === "success" ? (
                <CheckCircle className="w-4 h-4 shrink-0 mt-0.5 text-emerald-700" aria-hidden="true" />
              ) : (
                <AlertCircle className={`w-4 h-4 shrink-0 mt-0.5 ${status === "warning" ? "text-amber-700" : "text-red-700"}`} aria-hidden="true" />
              )}
              <span className="leading-relaxed">{message}</span>
            </div>
          )}
        </form>
      </section>

      {/* Computed Results & Tables */}
      {analytics && (
        <section
          aria-label="Computed sales report"
          className="w-full max-w-4xl mt-8 bg-white rounded-2xl border border-slate-200 shadow-lg shadow-slate-900/5 p-5 sm:p-8 space-y-6"
        >
          <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 border-b border-slate-200 pb-4">
            <div>
              <h2 className="text-lg font-semibold text-slate-900">Executive Sales Summary</h2>
              <p className="text-xs text-slate-500 mt-0.5">
                Full-dataset analytics across {formatNumber(analytics.row_count)} rows
                {analytics.date_range
                  ? ` (${analytics.date_range.start} to ${analytics.date_range.end})`
                  : ""}
              </p>
            </div>
            <button
              type="button"
              onClick={handleDownloadReport}
              className="min-h-11 inline-flex items-center justify-center gap-2 px-4 py-2 rounded-xl border border-slate-300 bg-white hover:bg-slate-50 text-slate-800 text-sm font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-emerald-600"
            >
              <Download className="w-4 h-4" aria-hidden="true" />
              Download Report
            </button>
          </div>

          {/* Totals KPI Grid */}
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            <div className="rounded-xl bg-slate-50 border border-slate-200 p-4">
              <p className="text-xs font-medium text-slate-500 uppercase tracking-wider">
                Total Revenue
              </p>
              <p className="text-lg font-bold text-slate-900 mt-1">
                {formatCurrency(analytics.totals.revenue)}
              </p>
            </div>
            <div className="rounded-xl bg-slate-50 border border-slate-200 p-4">
              <p className="text-xs font-medium text-slate-500 uppercase tracking-wider">
                Total Units
              </p>
              <p className="text-lg font-bold text-slate-900 mt-1">
                {formatNumber(analytics.totals.units)}
              </p>
            </div>
            <div className="rounded-xl bg-slate-50 border border-slate-200 p-4">
              <p className="text-xs font-medium text-slate-500 uppercase tracking-wider">
                Total Rows
              </p>
              <p className="text-lg font-bold text-slate-900 mt-1">
                {formatNumber(analytics.totals.row_count)}
              </p>
            </div>
            <div className="rounded-xl bg-slate-50 border border-slate-200 p-4">
              <p className="text-xs font-medium text-slate-500 uppercase tracking-wider">
                Avg Revenue
              </p>
              <p className="text-lg font-bold text-slate-900 mt-1">
                {formatCurrency(analytics.totals.average_revenue)}
              </p>
            </div>
          </div>

          {/* LLM Narrative or Fallback Note */}
          {result?.summary ? (
            <section aria-labelledby="narrative-title" className="rounded-xl border border-slate-200 border-t-4 border-t-emerald-700 bg-white p-5 sm:p-7">
              <h3 id="narrative-title" className="mb-4 text-xl font-semibold tracking-tight text-slate-950">Executive brief</h3>
              <div className="sales-narrative">
                {result.narrative ?? <p className="whitespace-pre-wrap">{result.summary}</p>}
              </div>
            </section>
          ) : result?.llm_note ? (
            <div
              role="status"
              className="rounded-xl bg-amber-50 border border-amber-200 p-4 text-sm text-amber-900"
            >
              <strong>Note:</strong> {result.llm_note}
            </div>
          ) : null}

          {/* Top 5 Products / Categories and Top 5 Regions */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
            {productRows.length > 0 && (
              <div
                tabIndex={0}
                role="region"
                aria-labelledby={productTableCaptionId}
                className="overflow-x-auto rounded-xl border border-slate-200"
              >
                <table className="w-full text-left border-collapse">
                  <caption
                    id={productTableCaptionId}
                    className="px-4 py-3 text-sm font-semibold text-slate-900 bg-slate-50 border-b border-slate-200 text-left"
                  >
                    Top 5 {productColName || "Products"}
                  </caption>
                  <thead className="bg-slate-50 text-xs uppercase text-slate-600">
                    <tr>
                      <th scope="col" className="px-4 py-2.5 border-b border-slate-200">
                        Name
                      </th>
                      <th scope="col" className="px-4 py-2.5 border-b border-slate-200 text-right">
                        Revenue
                      </th>
                      <th scope="col" className="px-4 py-2.5 border-b border-slate-200 text-right">
                        Units
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-200 text-sm">
                    {productRows.map((row) => (
                      <tr key={row.name} className="bg-white">
                        <th scope="row" className="px-4 py-2.5 font-medium text-slate-900">
                          {row.name}
                        </th>
                        <td className="px-4 py-2.5 text-right text-slate-700">
                          {formatCurrency(row.revenue)}
                        </td>
                        <td className="px-4 py-2.5 text-right text-slate-700">
                          {formatNumber(row.units)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            {regionRows.length > 0 && (
              <div
                tabIndex={0}
                role="region"
                aria-labelledby={regionTableCaptionId}
                className="overflow-x-auto rounded-xl border border-slate-200"
              >
                <table className="w-full text-left border-collapse">
                  <caption
                    id={regionTableCaptionId}
                    className="px-4 py-3 text-sm font-semibold text-slate-900 bg-slate-50 border-b border-slate-200 text-left"
                  >
                    Top 5 {regionColName || "Regions"}
                  </caption>
                  <thead className="bg-slate-50 text-xs uppercase text-slate-600">
                    <tr>
                      <th scope="col" className="px-4 py-2.5 border-b border-slate-200">
                        Region
                      </th>
                      <th scope="col" className="px-4 py-2.5 border-b border-slate-200 text-right">
                        Revenue
                      </th>
                      <th scope="col" className="px-4 py-2.5 border-b border-slate-200 text-right">
                        Share
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-200 text-sm">
                    {regionRows.map((row) => (
                      <tr key={row.name} className="bg-white">
                        <th scope="row" className="px-4 py-2.5 font-medium text-slate-900">
                          {row.name}
                        </th>
                        <td className="px-4 py-2.5 text-right text-slate-700">
                          {formatCurrency(row.revenue)}
                        </td>
                        <td className="px-4 py-2.5 text-right text-slate-700">
                          {row.revenue_share_pct !== null ? `${row.revenue_share_pct.toFixed(1)}%` : "N/A"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {/* Monthly Trend Table */}
          {monthlyTrend.length > 0 && (
            <div
              tabIndex={0}
              role="region"
              aria-labelledby={trendTableCaptionId}
              className="overflow-x-auto rounded-xl border border-slate-200"
            >
              <table className="w-full text-left border-collapse">
                <caption
                  id={trendTableCaptionId}
                  className="px-4 py-3 text-sm font-semibold text-slate-900 bg-slate-50 border-b border-slate-200 text-left"
                >
                  Monthly Trend
                </caption>
                <thead className="bg-slate-50 text-xs uppercase text-slate-600">
                  <tr>
                    <th scope="col" className="px-4 py-2.5 border-b border-slate-200">
                      Month
                    </th>
                    <th scope="col" className="px-4 py-2.5 border-b border-slate-200 text-right">
                      Revenue
                    </th>
                    <th scope="col" className="px-4 py-2.5 border-b border-slate-200 text-right">
                      MoM Change
                    </th>
                    <th scope="col" className="px-4 py-2.5 border-b border-slate-200 text-right">
                      Units
                    </th>
                    <th scope="col" className="px-4 py-2.5 border-b border-slate-200 text-right">
                      Orders
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-200 text-sm">
                  {monthlyTrend.map((row) => (
                    <tr key={row.period} className="bg-white">
                      <th scope="row" className="px-4 py-2.5 font-medium text-slate-900">
                        {row.period}
                      </th>
                      <td className="px-4 py-2.5 text-right text-slate-700">
                        {formatCurrency(row.revenue)}
                      </td>
                      <td className="px-4 py-2.5 text-right text-slate-700">
                        {row.revenue_mom_pct !== null
                          ? `${row.revenue_mom_pct >= 0 ? "+" : ""}${row.revenue_mom_pct.toFixed(1)}%`
                          : "—"}
                      </td>
                      <td className="px-4 py-2.5 text-right text-slate-700">
                        {formatNumber(row.units)}
                      </td>
                      <td className="px-4 py-2.5 text-right text-slate-700">
                        {formatNumber(row.row_count)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

    </main>
  );
}
