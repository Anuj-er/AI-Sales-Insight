# System Architecture

## Overview
The Sales Insight Automator uses a decoupled, containerized architecture separating the Next.js web interface from the FastAPI analytics, LLM orchestration, and email dispatch backend. A local stdio MCP server reuses the same Python analytics and reporting core for desktop AI clients.

## Components

### 1. Frontend (Next.js 16.1.6)
- **Framework:** Next.js 16.1.6 (App Router, React 19.2.3, TypeScript)
- **Styling:** Tailwind CSS v4
- **Role:** Single-page upload form and computed executive analytics dashboard (totals, top 5 products/categories, top 5 regions, monthly trend, and HTML report download).
- **Server-Side API Proxy:** `frontend/src/app/api/upload/route.ts` receives multipart form uploads from the browser, attaches the secret `X-API-Key` header server-side from `API_KEY`, and forwards requests to the FastAPI backend so the API key is never exposed in client-side JavaScript.
- **Health Check:** Calls `GET /health` on load and requests a wake when needed. Polling uses five-second intervals during a confirmed boot and 30-second intervals while waiting.

### 2. Backend (FastAPI)
- **Framework:** FastAPI (Python 3.11)
- **Shared Analytics Core (`backend/services/analytics.py`):** Validates `.csv`/`.xlsx` files (max 10 MB, max 100,000 rows), auto-detects metric/date/categorical columns case-insensitively with synonyms, and computes full-dataset totals, categorical group-bys, monthly/weekly trends, top/bottom 5 records, and IQR outliers.
- **Security:** `X-API-Key` validation via `backend/middleware/auth.py` (startup fails if `API_KEY` is unset), shared IP rate limiting (`5/hour`) via `backend/limiter.py`, and CORS configuration via `ALLOWED_ORIGINS`.

### 3. AI Middleware (Groq)
- **Provider:** Groq Cloud
- **Model:** `GROQ_MODEL` (default `openai/gpt-oss-20b`)
- **Role:** Consumes full-dataset aggregates and a small row preview from `analytics.py` (`backend/services/llm_service.py`) with exponential backoff retries. Raises `LLMServiceError` on failure; when invoked via `POST /api/upload`, the API falls back to sending the computed HTML tables with an availability note instead of failing the report.

### 4. Email Dispatch Service
- **Provider:** [Resend](https://resend.com) HTTP API (`POST https://api.resend.com/emails`) with exponential backoff retries (`backend/services/email_service.py`).
- **Role:** Builds a self-contained, styled HTML report containing KPI cards, the AI narrative (or fallback note), monthly trend table, categorical breakdowns, top/bottom records, and outlier summary.

### 5. Local MCP Server (`backend/mcp_server.py`)
- **Transport:** `stdio` only (`python -m backend.mcp_server`) via `FastMCP`.
- **Shared Core:** Directly reuses `analytics.py`, `llm_service.py`, and `email_service.py` with identical file validation.
