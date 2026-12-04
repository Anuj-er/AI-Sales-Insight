# AI Sales Insight

Upload a sales spreadsheet and get an executive brief, a breakdown of the numbers, and an HTML report you can share. [Open the dashboard](https://ai-sales-in.vercel.app)

## Try it with sample sales

1. Download the [sample CSV](upload.csv) and choose it in the dashboard. You can also upload your own CSV or XLSX workbook.
2. Enter a recipient email and select **Generate & send report** once the backend is ready. The first visit can take longer while the server starts.
3. Review the revenue and unit totals, product and regional rankings, and monthly changes. The **Executive brief** explains the results. Select **Download PDF** to save a paginated copy directly from your browser.

Analytics use the full dataset. Groq receives computed metrics and a small row preview. If narrative generation fails, the tables are still available. If email delivery fails, the dashboard shows the reason and keeps the report available for download.

## Prepare your spreadsheet

Use a header row with distinct column names. The parser recognizes common names such as `Amount` for revenue, `Qty` for units, and `Territory` for region. Include a date column for monthly and weekly trends. For XLSX, put the data on the first worksheet.

The backend accepts up to 100,000 rows and 10 MiB per file. The hosted upload form is also subject to Vercel’s request limit. If a large file is rejected, try a smaller extract or use the local setup.

## Run locally

From the repository root, create a local configuration file:

```sh
cp .env.example .env
```

Set `API_KEY` to a private value shared by the frontend server and backend. Leave `DOMAIN` empty for local HTTP. Configure the optional integrations you want to use:

| Setting | Purpose |
| --- | --- |
| `GROQ_API_KEY` | Generates the executive brief. |
| `GROQ_MODEL` | Overrides the default `openai/gpt-oss-20b` model. |
| `RESEND_API_KEY` | Enables email delivery. |
| `SENDER_EMAIL` | Sets the sending address. Use a verified domain to reach other recipients. The default Resend test sender can email only the account owner. |

Start the application with Docker Compose:

```sh
docker compose up --build -d
```

Open the [local dashboard](http://localhost:3000). The backend exposes [health status](http://localhost:8000/health) and [interactive API docs](http://localhost:8000/docs). Run `docker compose down` when finished.

## How production runs

The Next.js frontend runs on Vercel. Its upload route attaches the API key server-side and forwards the spreadsheet to FastAPI on EC2. Caddy handles HTTPS. The backend computes the analytics, requests the narrative from Groq, and sends the report through Resend.

When the backend is offline, the frontend calls its wake route. An AWS Lambda starts the stopped instance, systemd brings up the backend and Caddy, and the dashboard checks readiness before enabling uploads. Production uses manual stop. [Wake configuration](lambda/wake/README.md)

The optional MCP server runs locally over stdio and uses the same analytics code. Set `SALES_DATA_DIR` to the directory containing the files it may read. [Local MCP setup](backend/README.md)

## Run the tests

Use Python 3.11 and a supported Node.js 20+ release. From the repository root:

```sh
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt pytest
python -m pytest backend/tests lambda/wake/tests -q

cd frontend
npm ci
npm test
npm run lint
npm run build
```

The tests use fake provider responses and EC2 clients. For request fields and response examples, see the [API reference](documentation/api.md).
