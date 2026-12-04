import { jsPDF } from "jspdf";
import { formatCurrency, formatNumber, type AnalyticsPayload } from "./report-data";

type Block = { kind: "heading" | "paragraph"; text: string } |
  { kind: "table"; rows: string[][] };

// Read the backend's sanitized Markdown from an inert template, including list and table structure.
export function narrativeBlocks(report?: string, fallback?: string | null): Block[] {
  const template = document.createElement("template");
  template.innerHTML = report || "";
  const root = template.content.querySelector(".email-body");
  if (!root) return fallback ? [{ kind: "paragraph", text: fallback }] : [];
  const blocks: Block[] = [];
  for (const node of root.children) {
    if (node instanceof HTMLTableElement) {
      blocks.push({ kind: "table", rows: Array.from(node.rows, row =>
        Array.from(row.cells, cell => cell.textContent.trim())) });
    } else if (node.tagName === "UL" || node.tagName === "OL") {
      Array.from(node.children).forEach((li, i) => blocks.push({
        kind: "paragraph", text: (node.tagName === "OL" ? `${i + 1}. ` : "• ") + li.textContent.trim(),
      }));
    } else if (node.textContent.trim()) {
      blocks.push({ kind: /^H[1-4]$/.test(node.tagName) ? "heading" : "paragraph", text: node.textContent.trim() });
    }
  }
  return blocks;
}

const ink = "#183D33";
const muted = "#50665C";
const edge = 42;
const lineHeight = 14;

export function createReportPdf(data: AnalyticsPayload, narrative: Block[]) {
  const pdf = new jsPDF({ unit: "pt", format: "a4", compress: true, putOnlyUsedFonts: true });
  pdf.setProperties({ title: "Executive sales brief", author: "Sales Insight Automator" });
  const width = pdf.internal.pageSize.getWidth();
  const height = pdf.internal.pageSize.getHeight();
  const content = width - edge * 2;
  const bottom = height - 49;
  let y = 0;

  function font(size: number, color = ink, family = "helvetica", style = "normal") {
    pdf.setFont(family, style).setFontSize(size).setTextColor(color);
  }

  function page() {
    if (y) pdf.addPage();
    font(9, muted, "helvetica", "bold");
    pdf.text("SALES INSIGHT AUTOMATOR", edge, 34);
    pdf.setDrawColor("#B9CBBF").line(edge, 45, width - edge, 45);
    y = 67;
  }

  function space(points: number) {
    if (y + points > bottom) page();
  }

  // The standard PDF fonts cover Western text. Use the browser's fallback fonts
  // for lines in other scripts so names from the spreadsheet remain legible.
  function line(text: string, x: number, baseline: number, maxWidth: number, right = false) {
    if (/[^\x20-\xff\u2013-\u2014\u2018-\u201a\u201c-\u201e\u2022\u2026\u20ac]/u.test(text)) {
      const canvas = document.createElement("canvas");
      const size = pdf.getFontSize();
      const scale = 2;
      const ctx = canvas.getContext("2d");
      if (!ctx) throw new Error("PDF lettering unavailable");
      const face = pdf.getFont().fontStyle === "bold" ? "bold" : "normal";
      const cssFont = `${face} ${size}px sans-serif`;
      ctx.font = cssFont;
      const w = Math.min(maxWidth, Math.max(1, ctx.measureText(text).width + 2));
      canvas.width = Math.ceil(w * scale);
      canvas.height = Math.ceil(size * 1.8 * scale);
      ctx.scale(scale, scale);
      ctx.font = cssFont;
      ctx.fillStyle = pdf.getTextColor();
      ctx.fillText(text, 0, size * 1.25, w);
      pdf.addImage(canvas.toDataURL("image/png"), "PNG", right ? x - w : x, baseline - size * 1.25, w, canvas.height / scale);
    } else {
      pdf.text(text, x, baseline, { align: right ? "right" : "left", maxWidth: 0 });
    }
  }

  function wrap(text: string, available: number): string[] {
    return pdf.splitTextToSize(text.replace(/\s+/gu, " ").replace(/\u2011/g, "-").trim(), available);
  }

  function paragraph(text: string, heading = false) {
    font(heading ? 17 : 10.5, heading ? ink : "#35483E", heading ? "times" : "helvetica", heading ? "bold" : "normal");
    const lines = wrap(text, content);
    const leading = heading ? 20 : 15;
    if (heading) { space(leading + 35); y += 5; }
    for (const part of lines) {
      space(leading);
      font(heading ? 17 : 10.5, heading ? ink : "#35483E", heading ? "times" : "helvetica", heading ? "bold" : "normal");
      line(part, edge, y, content);
      y += leading;
    }
    y += heading ? 2 : 5;
  }

  function table(headers: string[], rows: string[][], numeric = false) {
    if (!headers.length || !rows.length) return;
    const widths = headers.map((_, i) => numeric && headers.length > 1
      ? content * (i === 0 ? 0.32 : 0.68 / (headers.length - 1)) : content / headers.length);
    function row(values: string[], header: boolean) {
      font(9, ink, "helvetica", header ? "bold" : "normal");
      const cells = widths.map((w, i) => wrap(values[i] || "", w - 12));
      const count = Math.max(1, ...cells.map(c => c.length));
      let offset = 0;
      while (offset < count) {
        if (bottom - y < lineHeight + 9) {
          page();
          if (!header && headerHeight < bottom - y - 40) row(headers, true);
        }
        const n = Math.min(count - offset, Math.floor((bottom - y - 9) / lineHeight));
        const depth = n * lineHeight + 9;
        if (header) pdf.setFillColor("#E8F0E9").rect(edge, y, content, depth, "F");
        font(9, ink, "helvetica", header ? "bold" : "normal");
        let x = edge;
        cells.forEach((cell, i) => {
          const right = numeric && i > 0;
          cell.slice(offset, offset + n).forEach((part, j) =>
            line(part, right ? x + widths[i] - 6 : x + 6, y + 14 + j * lineHeight, widths[i] - 12, right));
          x += widths[i];
        });
        y += depth;
        pdf.setDrawColor("#D5DFD7").line(edge, y, width - edge, y);
        offset += n;
      }
    }
    font(9, ink, "helvetica", "bold");
    const headerHeight = 9 + lineHeight * Math.max(1, ...headers.map((h, i) => wrap(h, widths[i] - 12).length));
    space(headerHeight + lineHeight + 9);
    row(headers, true);
    rows.forEach(values => row(values, false));
    y += 12;
  }

  page();
  font(36, ink, "times");
  pdf.text("Executive sales brief", edge, y + 16);
  y += 38;
  font(10, muted);
  pdf.text(data.date_range ? `${data.date_range.start}  to  ${data.date_range.end}` : "Sales performance overview", edge, y);
  y += 16;
  pdf.setFillColor("#153E34").rect(edge, y, content, 83, "F");
  font(10, "#DCEBE0");
  pdf.text("TOTAL REVENUE", edge + 16, y + 23);
  font(32, "#FFFFFF", "times");
  pdf.text(formatCurrency(data.totals.revenue), edge + 16, y + 62, { maxWidth: content - 32 });
  y += 103;
  const metrics = [["Total units", formatNumber(data.totals.units)], ["Records", formatNumber(data.row_count)],
    ["Avg revenue / record", formatCurrency(data.totals.average_revenue)]];
  metrics.forEach(([label, value], i) => {
    const x = edge + i * content / 3;
    font(9, muted); pdf.text(label, x, y);
    font(15, ink, "helvetica", "bold");
    pdf.setFontSize(Math.min(15, 15 * (content / 3 - 8) / pdf.getTextWidth(value)));
    pdf.text(value, x, y + 20);
  });
  y += 42;

  if (narrative.length) {
    paragraph("Executive brief", true);
    for (const block of narrative) {
      if (block.kind === "table") table(block.rows[0] || [], block.rows.slice(1));
      else paragraph(block.text, block.kind === "heading");
    }
  }
  if (data.monthly_trend.length) {
    paragraph("Monthly sales trend", true);
    table(["Month", "Revenue", "MoM", "Units", "Orders"], data.monthly_trend.map(r => [
      r.period, formatCurrency(r.revenue), r.revenue_mom_pct == null ? "—" : `${r.revenue_mom_pct.toFixed(1)}%`,
      formatNumber(r.units), formatNumber(r.row_count),
    ]), true);
  }
  for (const [name, entries] of Object.entries(data.group_bys)) {
    if (!entries.length) continue;
    paragraph(`Top performers by ${name}`, true);
    table(["Segment", "Revenue", "Share", "Units", "Orders"], entries.slice(0, 5).map(r => [
      r.name, formatCurrency(r.revenue), r.revenue_share_pct == null ? "N/A" : `${r.revenue_share_pct.toFixed(1)}%`,
      formatNumber(r.units), formatNumber(r.row_count),
    ]), true);
  }
  const metric = data.totals.revenue == null ? "units" : "revenue";
  const cols = data.columns.slice(0, 6);
  const records = (title: string, rows?: Record<string, unknown>[]) => {
    if (!rows?.length) return;
    paragraph(title, true);
    table(cols, rows.slice(0, 5).map(r => cols.map(c => String(r[c] ?? ""))));
  };
  records(`Top 5 records by ${metric}`, data.top_5_by_revenue);
  records(`Bottom 5 records by ${metric}`, data.bottom_5_by_revenue);
  if (data.outliers?.count) records(`Detected outliers (${data.outliers.count} via ${data.outliers.method})`, data.outliers.records);
  else if (data.outliers) paragraph("Outlier check: No statistical outliers detected in the primary metric.");

  const pages = pdf.getNumberOfPages();
  for (let i = 1; i <= pages; i++) {
    pdf.setPage(i);
    pdf.setDrawColor("#C5D0C7").line(edge, height - 36, width - edge, height - 36);
    font(9, muted);
    pdf.text("Executive sales brief", edge, height - 22);
    pdf.text(`${i} / ${pages}`, width - edge, height - 22, { align: "right" });
  }
  return pdf;
}
