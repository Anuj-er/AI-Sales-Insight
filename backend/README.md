# Sales Insight Automator — Backend & Local MCP Server

FastAPI backend and local **stdio** Model Context Protocol (MCP) server for parsing sales data (`.csv` / `.xlsx`), computing full-dataset analytics, generating AI executive summaries via Groq, and delivering styled HTML reports via Resend.

## Backend API

- Entry point: `main.py`
- Endpoint: `POST /api/upload` (requires `X-API-Key`, rate-limited to `5/hour` per IP, 10 MB / 100,000-row limits)
- Health check: `GET /health`
- Startup requires `API_KEY`. Narrative generation uses `GROQ_API_KEY` and defaults to `openai/gpt-oss-20b`. `GROQ_MODEL` can override it. Email uses `RESEND_API_KEY` and requires a verified sender for recipients outside the Resend test account.

## Local MCP Server (stdio only)

The MCP server runs locally over **stdio** (not HTTP/hosted) and reuses `backend/services/analytics.py`, `backend/services/llm_service.py`, and `backend/services/email_service.py`.

### Path Sandbox

All MCP tools that accept a `file_path` argument enforce a **path sandbox**: only files inside the configured data directory are accessible.

- **Default sandbox:** the repository root (the directory containing `backend/`).
- **Override:** set the `SALES_DATA_DIR` environment variable to any absolute path.
- Paths are resolved (symlinks expanded) before comparison, so symlink traversal is not possible.
- Paths outside the sandbox are rejected with `ValueError: Access denied: … is outside the allowed data directory`.

```json
{
  "mcpServers": {
    "sales-insight-automator": {
      "env": {
        "SALES_DATA_DIR": "/Users/you/my-sales-data"
      }
    }
  }
}
```

### Exposed Capabilities

- **Tools**:
  - `analyze_sales_file(file_path, email=None)` — Computes full-dataset totals, categorical breakdowns, trends, top/bottom 5 records, outliers, and optional Groq narrative; emails the HTML report only if `email` is provided.
  - `get_top_performers(file_path, group_by="product", limit=5)` — Ranks segments by revenue/units (`product`, `category`, `region`, `rep`, `status`, or any column name).
  - `get_sales_trends(file_path)` — Returns monthly (with MoM %) and weekly trends.
  - `email_sales_report(file_path, email)` — Sends the structured HTML report and narrative via Resend.
- **Resource**: `sales://schema` — Supported file formats, size/row limits, and auto-detected column synonyms.
- **Prompt**: `executive_summary` — Structured analysis workflow for executive briefings.

### Setup & Run Manually

```bash
cd /Users/anujsiwach/GithubProjects/AI-Sales-Insight
.venv/bin/python -m backend.mcp_server
```

### Claude Desktop Configuration (`claude_desktop_config.json`)

Add the following entry to `~/Library/Application Support/Claude/claude_desktop_config.json` (macOS) or `%APPDATA%\Claude\claude_desktop_config.json` (Windows):

```json
{
  "mcpServers": {
    "sales-insight-automator": {
      "command": "/Users/anujsiwach/GithubProjects/AI-Sales-Insight/.venv/bin/python",
      "args": [
        "-m",
        "backend.mcp_server"
      ],
      "env": {
        "PYTHONPATH": "/Users/anujsiwach/GithubProjects/AI-Sales-Insight",
        "GROQ_API_KEY": "your_groq_api_key_here",
        "RESEND_API_KEY": "your_resend_api_key_here",
        "SENDER_EMAIL": "onboarding@resend.dev"
      }
    }
  }
}
```

> Replace the placeholder API keys with your real `GROQ_API_KEY` and `RESEND_API_KEY` (and verified `SENDER_EMAIL`).

### Sample Test Questions for Claude Desktop

1. *"Analyze `/Users/anujsiwach/GithubProjects/AI-Sales-Insight/upload.csv` and summarize total revenue, total units sold, and any anomalies."*
2. *"Using `get_top_performers`, what are the top 3 product categories and top 3 regions in `/Users/anujsiwach/GithubProjects/AI-Sales-Insight/upload.csv`?"*
3. *"Show me the monthly and weekly sales trends for `/Users/anujsiwach/GithubProjects/AI-Sales-Insight/upload.csv` using `get_sales_trends`."*
4. *"Check `sales://schema` and tell me what column names and limits are supported."*
5. *"Generate an executive summary report for `/Users/anujsiwach/GithubProjects/AI-Sales-Insight/upload.csv` and email it to `me@example.com`."*
