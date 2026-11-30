# Sales Insight Automator

A containerized sales analytics and reporting application with a Next.js upload dashboard, FastAPI processing backend, Groq narrative generation, Resend HTML email delivery, and a sandboxed local stdio MCP server.

**Stack:** Next.js 16 (React 19, TypeScript, Tailwind CSS v4) | FastAPI (Python 3.11, pandas, openpyxl, slowapi) | Groq (`llama-3.1-8b-instant`) | Resend HTTP API | FastMCP (`stdio`) | Docker Compose | Caddy | Terraform (AWS EC2)

---

## Features

- **Validated Spreadsheet Ingestion:** Accepts `.csv` and `.xlsx` uploads up to 10 MB and 100,000 rows (`backend/services/analytics.py`). Rejects empty files, invalid extensions, and duplicate column headers with HTTP `400`/`413`.
- **Full-Dataset Analytics:** Auto-detects revenue, units, unit price, date, and categorical columns case-insensitively with synonym matching and unit-column safeguards. Computes total revenue and units, non-null mean/median revenue, categorical group-bys (capped at top 50 + `Other` bucket), monthly (MoM %) and weekly trends, top/bottom 5 revenue rows, and IQR outliers.
- **Resilient AI Executive Summaries:** Prompts Groq (`llama-3.1-8b-instant`) using full-dataset aggregates and a sample preview (`backend/services/llm_service.py`) with exponential backoff retries. If Groq is unconfigured or unavailable, the API falls back to returning and emailing computed tables with an availability note instead of failing or emailing error text.
- **Formatted HTML Email & Browser Report:** Builds a self-contained HTML report (`backend/services/email_service.py`) and dispatches it via Resend with retries on `429`/`5xx`. The web UI displays KPI cards, product/region rankings, monthly trend tables, an amber warning state if analytics succeed while email fails, and a client-side `Download Report` button.
- **Local Stdio MCP Server:** Exposes analytics, trends, top performers, and report emailing over local `stdio` (`backend/mcp_server.py`) while enforcing a `SALES_DATA_DIR` path sandbox.
- **Security Controls:** Server-side `X-API-Key` injection in the Next.js `/api/upload` proxy route (`frontend/src/app/api/upload/route.ts`), startup failure when backend `API_KEY` is unset, `EmailStr` recipient validation, and `5/hour` per-IP rate limiting.

---

## Architecture

```text
+--------------------+     POST /api/upload      +-------------------------------+
|   Browser UI       | ------------------------> | Next.js App Router            |
|   (Next.js 16)     |                           | frontend/src/app/api/upload   |
|                    |     GET /health (direct)  | injects X-API-Key server-side |
+--------------------+ -------------------+      +---------------+---------------+
                                          |                      |
                                          v                      v  POST /api/upload
                                   +------+----------------------+------+
                                   | Caddy Reverse Proxy (:80 / :443)   |
                                   +------------------+-----------------+
                                                      |
                                                      v
+--------------------+     stdio (FastMCP)     +------+-------------------------+
| Local AI Client    | ----------------------> | Shared Python Analytics Core   |
| (Claude Desktop)   |                         | backend/services/analytics.py  |
+--------------------+                         +--+-------------+---------------+
                                                  |             |
                                    Groq API      |             | Resend HTTP API
                                    (threadpool)  v             v (threadpool)
                                          +-------+----+   +----+--------+
                                          | Groq Cloud |   |   Resend    |
                                          +------------+   +-------------+
```

The FastAPI upload route (`backend/routes/upload.py`) offloads synchronous Groq and Resend calls via `asyncio.to_thread` so the event loop remains non-blocking. Both the HTTP API and the local MCP server share the same parsing, validation, analytics, LLM, and HTML email modules.

---

## Quick Start (Local)

### Prerequisites

- Docker Engine and Docker Compose (`docker compose`)
- Python 3.11+ and Node.js 20+ (only required for running services outside Docker or running the local MCP server)

### 1. Docker Compose

```bash
git clone https://github.com/Anuj-er/AI-Sales-Insight.git
cd AI-Sales-Insight
cp .env.example .env
```

Edit `.env` and set at least `API_KEY`, `GROQ_API_KEY`, and `RESEND_API_KEY` (leave `DOMAIN=` empty for local HTTP):

```bash
docker compose up --build -d
```

Or use the startup helper script:

```bash
./start.sh
```

Local endpoints:

- Web UI: `http://localhost:3000`
- Backend Health: `http://localhost:8000/health` (or `http://localhost/health` via Caddy when host port `80` is free)
- Swagger UI: `http://localhost:8000/docs`

Stop the stack:

```bash
docker compose down
```

Note: `docker-compose.yml` mounts `./backend:/app` for local hot-reload convenience. Remove or comment out that bind-mount before building a standalone production backend image.

### 2. Local Development (Without Docker)

**Backend:**

```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt

export API_KEY="dev-local-key"
export GROQ_API_KEY="your_groq_api_key"
export RESEND_API_KEY="your_resend_api_key"
export SENDER_EMAIL="onboarding@resend.dev"

PYTHONPATH=backend uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

**Frontend (in a second terminal):**

```bash
cd frontend
npm ci
API_KEY="dev-local-key" BACKEND_URL="http://localhost:8000" NEXT_PUBLIC_API_URL="http://localhost:8000" npm run dev
```

### Sample Dataset

The repository includes [upload.csv](upload.csv) (12 Q1 2026 sales rows across Electronics, Home Appliances, and Furniture; total revenue `1273400.0`, total units `1110`) for testing uploads and MCP queries.

---

## Environment Variables

See [.env.example](.env.example) for a template. Never commit `.env`.

| Variable | Required | Default | Scope | Description |
| --- | --- | --- | --- | --- |
| `API_KEY` | Yes | None | Backend, Next.js server route | Shared secret sent in `X-API-Key`. Backend refuses startup if unset. |
| `GROQ_API_KEY` | Recommended | None | Backend, Local MCP | Groq API key for `llama-3.1-8b-instant`. Missing key triggers table-only fallback. |
| `RESEND_API_KEY` | Recommended | None | Backend, Local MCP | Resend HTTP API key for sending HTML email reports. |
| `SENDER_EMAIL` | Optional | `onboarding@resend.dev` | Backend, Local MCP | Sender address accepted by Resend. |
| `ALLOWED_ORIGINS` | Optional | `http://localhost:3000,http://localhost:3001,https://ai-sales-in.vercel.app` | Backend | Comma-separated CORS allowed origins. |
| `DOMAIN` | Optional | `:80` (via Compose) | Caddy reverse proxy | Bare hostname for auto-HTTPS via ACME (for example `sales-api.anujer.tech`); when empty or unset, Caddy serves plain HTTP on `:80`. |
| `PORT` | Optional | `8000` | Backend | FastAPI Uvicorn listening port. |
| `NEXT_PUBLIC_API_URL` | Optional | `http://localhost:8000` | Frontend (browser) | Public backend base URL (no `/api` suffix) used for `/health` polling and fallback forwarding. |
| `BACKEND_URL` | Optional | `http://backend:8000` (Compose) | Next.js server route | Internal backend URL used by `POST /api/upload` when proxying uploads. |
| `SALES_DATA_DIR` | Optional | Repository root | Local MCP server | Root directory allowlist enforced by `backend/mcp_server.py`. |

---

## API Reference Summary

Full schema and error documentation are in [documentation/api.md](documentation/api.md).

### `GET /health` (FastAPI Backend)

Returns service health without authentication:

```json
{
  "status": "healthy"
}
```

### `POST /api/upload` (Next.js Server Proxy -> FastAPI Backend)

- **Browser to Next.js:** `POST /api/upload` (`multipart/form-data` with `file` and `email`). No API key is sent from the browser; `frontend/src/app/api/upload/route.ts` injects `X-API-Key` server-side.
- **Direct FastAPI call:** `POST http://localhost:8000/api/upload` with `X-API-Key` header (rate-limited to `5/hour` per IP).

Example direct request using the bundled sample file:

```bash
curl -X POST http://localhost:8000/api/upload \
  -H "X-API-Key: dev-local-key" \
  -F "email=recipient@example.com" \
  -F "file=@upload.csv"
```

Example `200 OK` response shape:

```json
{
  "message": "Summary generated and sent to recipient@example.com successfully.",
  "email_sent": true,
  "summary": "...",
  "llm_note": null,
  "analytics": {
    "row_count": 12,
    "column_count": 8,
    "columns": ["Date", "Product_Category", "Region", "Units_Sold", "Unit_Price", "Revenue", "Status", "Sales_Rep"],
    "detected_columns": {},
    "totals": {
      "revenue": 1273400.0,
      "units": 1110,
      "average_revenue": 106116.67,
      "median_revenue": 81500.0,
      "row_count": 12
    },
    "date_range": {"start": "2026-01-05", "end": "2026-03-12"},
    "group_bys": {},
    "top_performers": {},
    "monthly_trend": [],
    "weekly_trend": [],
    "top_5_by_revenue": [],
    "bottom_5_by_revenue": [],
    "outliers": {}
  },
  "report_html": "<!DOCTYPE html>..."
}
```

Error codes: `400` (empty, malformed, invalid extension, duplicate column names, >100,000 rows), `401` (invalid `X-API-Key`), `413` (>10 MB), `422` (invalid email/form fields), `429` (rate limit), `500`/`502`.

---

## Local MCP Usage (stdio)

The MCP server runs locally over `stdio` only (no HTTP listener) and reuses `backend/services/analytics.py`, `llm_service.py`, and `email_service.py`. See [backend/README.md](backend/README.md) for detailed examples.

### Path Sandbox

All file-accepting tools resolve symlinks and reject paths outside `SALES_DATA_DIR` (defaults to the repository root) with `ValueError: Access denied: ...`.

### Exposed Capabilities

- **Tools:**
  - `analyze_sales_file(file_path, email=None)` — Computes full-dataset analytics and optional Groq summary; emails HTML report only if `email` is provided.
  - `get_top_performers(file_path, group_by="product", limit=5)` — Ranks segments by revenue/units (`limit` 1–100); raises `ValueError` if the resolved column has no group-by aggregates.
  - `get_sales_trends(file_path)` — Returns monthly (with MoM %) and weekly trends.
  - `email_sales_report(file_path, email)` — Logs recipient/path and sends the styled HTML report via Resend.
- **Resource:** `sales://schema` — Supported extensions, size/row limits, and column synonyms.
- **Prompt:** `executive_summary` — Structured prompt guiding desktop clients through schema, analysis, rankings, and trend calls.

### Claude Desktop Config (`claude_desktop_config.json`)

```json
{
  "mcpServers": {
    "sales-insight-automator": {
      "command": "/path/to/AI-Sales-Insight/.venv/bin/python",
      "args": [
        "-m",
        "backend.mcp_server"
      ],
      "env": {
        "PYTHONPATH": "/path/to/AI-Sales-Insight",
        "SALES_DATA_DIR": "/path/to/AI-Sales-Insight",
        "GROQ_API_KEY": "your_groq_api_key_here",
        "RESEND_API_KEY": "your_resend_api_key_here",
        "SENDER_EMAIL": "onboarding@resend.dev"
      }
    }
  }
}
```

---

## Testing & Verification

```bash
# Backend syntax & lint
python -m py_compile backend/main.py backend/mcp_server.py backend/routes/upload.py backend/services/analytics.py backend/services/llm_service.py backend/services/email_service.py
flake8 backend --count --select=E9,F63,F7,F82 --show-source --statistics

# Backend test suite (28 tests)
pytest backend/tests -v
# Wake Lambda tests (6 tests, no AWS calls — the EC2 client is faked)
python -m pytest lambda/wake/tests -v

# Frontend lint & production build
cd frontend
npm run lint
npm run build
```

What the 28 pytest tests cover:

- `backend/tests/test_analytics.py` (8 tests): Exact aggregates on `upload.csv` (`revenue: 1273400.0`, `units: 1110`), case-insensitive synonym matching, IQR outlier detection, invalid/empty file errors, `100,000`-row limit enforcement, duplicate column rejection (`400`), `NaN` exclusion from mean/median, and preventing `Total_Units` from matching revenue synonyms.
- `backend/tests/test_api.py` (10 tests): Startup failure when `API_KEY` is missing, `GET /health`, `X-API-Key` auth enforcement, `400`/`413`/`422` validation responses, successful mocked upload flow, and LLM failure fallback (still sends HTML tables with fallback note).
- `backend/tests/test_llm_and_email.py` (4 tests): Groq missing-key error, Groq retry exhaustion, Resend `503` retry backoff recovery, and HTML report table/fallback rendering.
- `backend/tests/test_mcp_server.py` (6 tests): `analyze_sales_file` without emailing, `get_top_performers` and `get_sales_trends`, invalid path/extension rejection, `SALES_DATA_DIR` path sandbox enforcement, FastMCP tool/resource/prompt registration, and error handling for non-groupable columns.

---

## AWS Deployment (Deployment Reference Only)

**Note:** This repository provides Terraform and shell scripts for self-hosting on AWS EC2, paired with a Vercel frontend. No AWS resources are provisioned by this codebase automatically, and no live AWS backend URL is claimed here.

Infrastructure definitions live in [terraform/main.tf](terraform/main.tf), [terraform/variables.tf](terraform/variables.tf), [terraform/outputs.tf](terraform/outputs.tf), and [terraform/user_data.sh](terraform/user_data.sh).

### Infrastructure & Cost (`ap-south-1`)

- **Compute & OS:** Single Ubuntu 24.04 EC2 instance (`t3.micro` default; `-var="instance_type=t2.micro"` optional) with 8 GB `gp3` root EBS volume, IMDSv2 required, and an Elastic IP.
- **Security Group:** Port `22` (restricted to `var.my_ip`), port `80`, and port `443`. Port `8000` is **not** exposed publicly — all external traffic goes through Caddy on ports `80`/`443`.
- **Estimated AWS Cost:** `t3.micro` (~`$7.60/month`) + 8 GB `gp3` (~`$0.65/month`) is approximately `~$8.25/month` (`t2.micro` qualifies for `$0/month` during the 12-month AWS Free Tier if eligible).

### Provision & Deploy Commands

1. **Provision EC2 and Elastic IP:**

   ```bash
   cd terraform
   terraform init
   terraform apply -var="my_ip=$(curl -s https://checkip.amazonaws.com)/32"
   cd ..
   ```

2. **Configure `.env` and DNS:**
   - For HTTP-only access via `http://<EIP>`, keep `DOMAIN=` empty in `.env`. Caddy binds `:80` (`DOMAIN=${DOMAIN:-:80}`).
   - For automatic HTTPS via ACME, point an `A` record (for example `sales-api.anujer.tech`) at the Terraform `public_ip` output and set `DOMAIN=sales-api.anujer.tech` in `.env`.

3. **Deploy Backend + Caddy to EC2:**

   ```bash
   ./scripts/deploy.sh <EC2_ELASTIC_IP>
   ```

   (`scripts/deploy.sh` checks for a clean working tree on the instance, fast-forward pulls `main`, copies `.env`, starts `backend` and `caddy`, and polls `/health`.)

4. **Configure Vercel Frontend:**
   - Set `NEXT_PUBLIC_API_URL` to `https://<your-domain>` (or `http://<EIP>` for HTTP-only). Do not use `http://<EIP>:8000`, as port `8000` is blocked by the security group.
   - Set server-side `API_KEY` matching the backend `.env`.

### Portability & Terraform State Warning

Terraform state is stored locally in `terraform/terraform.tfstate` (gitignored). Back up `terraform.tfstate` before switching machines or AWS accounts so Terraform can still manage or destroy your resources.

To migrate or tear down:

```bash
./scripts/destroy.sh -var="my_ip=$(curl -s https://checkip.amazonaws.com)/32"
```

### Wake-on-Demand (recommended for a low-traffic site)

Instead of leaving the EC2 instance running 24/7 (~$8.25/month), the
instance stays **stopped** and wakes only when someone visits the site,
then stops itself after 20 minutes with no uploads. The bill is then
about $0.65/month for the 8 GB disk, plus ~$0.011 for each hour the
server is actually on — a 10-minute visit costs about $0.002. The
Lambda that does the waking is in AWS Lambda's free tier (1M
requests/month free).

How it works:

```text
Visitor -> Vercel frontend -> GET /health fails (EC2 stopped)
       -> POST /api/wake (Vercel server route, secret is server-side only)
       -> Lambda Function URL (checks x-wake-secret, then StartInstances
          only if the instance is stopped; pending/running = no-op)
       -> EC2 boots -> systemd sales-insight.service runs
          scripts/start-on-boot.sh -> docker compose up -d backend caddy
       -> frontend polls GET /health every 5s for up to 120s, shows
          "Backend is waking up — about 60 seconds", upload is disabled
          until /health is ready
       -> after 20 minutes with no POST /api/upload, cron runs
          scripts/idle-stop.sh every 5 minutes and the instance stops
          itself with shutdown -h now
```

Setup (after the EC2 steps above — nothing here creates AWS resources
automatically):

1. Deploy the Lambda by hand: see [lambda/wake/README.md](lambda/wake/README.md)
   for the IAM role, function, Function URL, and env vars. The Lambda
   can only `StartInstances` / `DescribeInstances` on that one instance.
2. Set these Vercel environment variables (server-side only, never
   `NEXT_PUBLIC_*`, never in git):
   - `WAKE_URL` — the Lambda Function URL
   - `WAKE_SECRET` — the same long random string set on the Lambda
3. No code change is needed on the EC2 side for wake-on-demand:
   `terraform/user_data.sh` installs the systemd service and the
   idle-stop cron on first boot, and `terraform/main.tf` passes
   `var.idle_minutes` (default 20) into it. Redeploy with
   `terraform apply` if you change `idle_minutes`.

If `WAKE_URL` is not set on Vercel, wake-on-demand is off: the frontend
shows the backend as waking and retries `/health` every 30s, but no EC2
start is issued. If a user takes longer than 20 minutes to fill out the
form after waking, the server may stop before they submit — the submit
button will show the wake message again and they can retry after it
wakes.

Manual stop / start: AWS Console → EC2 → Instance state → Stop / Start,
or `aws ec2 stop-instances --instance-ids <id>`. Starting from the
console also boots Docker automatically via the systemd service above.

---

## Project Structure

```text
AI-Sales-Insight/
├── backend/
│   ├── __init__.py
│   ├── Dockerfile
│   ├── README.md
│   ├── limiter.py
│   ├── main.py
│   ├── mcp_server.py
│   ├── requirements.txt
│   ├── middleware/auth.py
│   ├── routes/upload.py
│   ├── services/
│   │   ├── analytics.py
│   │   ├── email_service.py
│   │   └── llm_service.py
│   └── tests/
│       ├── conftest.py
│       ├── test_analytics.py
│       ├── test_api.py
│       ├── test_llm_and_email.py
│       └── test_mcp_server.py
├── frontend/
│   ├── Dockerfile
│   ├── eslint.config.mjs
│   ├── next.config.ts
│   ├── package.json
│   ├── tsconfig.json
│   └── src/app/
│       ├── api/upload/route.ts
│       ├── api/wake/route.ts
│       ├── globals.css
│       ├── layout.tsx
│       └── page.tsx
├── documentation/
│   ├── api.md
│   ├── architecture.md
│   └── setup.md
├── lambda/wake/
│   ├── README.md
│   ├── handler.py
│   ├── iam-policy.json
│   ├── requirements.txt
│   └── tests/test_handler.py
├── scripts/
│   ├── deploy.sh
│   ├── destroy.sh
│   ├── idle-stop.sh
│   └── start-on-boot.sh
├── terraform/
│   ├── main.tf
│   ├── outputs.tf
│   ├── sales-insight.service
│   ├── user_data.sh
│   └── variables.tf
├── Caddyfile
├── CONTRIBUTING.md
├── LICENSE
├── README.md
├── .env.example
├── .gitignore
├── docker-compose.yml
├── start.sh
└── upload.csv
```

---

## Documentation

- [Architecture Overview](documentation/architecture.md)
- [API Reference](documentation/api.md)
- [Setup Guide](documentation/setup.md)
- [Backend & Local MCP Guide](backend/README.md)

## Contributing & License

- Contributions: see [CONTRIBUTING.md](CONTRIBUTING.md).
- License: MIT — see [LICENSE](LICENSE).
