# API Documentation

## Authentication
All backend endpoints under `/api/` require the `X-API-Key` header matching the backend `API_KEY` environment variable.
- **Header Key:** `X-API-Key`
- **Browser Proxy:** In the Next.js frontend, browser requests post to `/api/upload` (`frontend/src/app/api/upload/route.ts`), which attaches `X-API-Key` server-side from `API_KEY` before forwarding to `${BACKEND_URL}/api/upload`.

---

## Endpoints

### 1. Health Check
**Endpoint:** `GET /health`

**Response (`200 OK`):**
```json
{
  "status": "healthy"
}
```

### 2. File Upload & Sales Analysis
**Endpoint:** `POST /api/upload`

**Rate Limit:** `5/hour` per client IP.

**Content-Type:** `multipart/form-data`

**Request Body:**
| Key | Type | Description | Required |
| --- | --- | --- | --- |
| `file` | File | Sales data file (`.csv` or `.xlsx`, max 10 MB, max 100,000 rows). | Yes |
| `email` | Email string | Valid recipient email address. | Yes |

**Success Response (`200 OK`):**
```json
{
  "message": "Summary generated and sent to target@example.com successfully.",
  "email_sent": true,
  "summary": "...",
  "llm_note": null,
  "analytics": {
    "row_count": 12,
    "totals": {},
    "group_bys": {},
    "monthly_trend": [],
    "weekly_trend": [],
    "top_5_by_revenue": [],
    "bottom_5_by_revenue": [],
    "outliers": {}
  },
  "report_html": "<!DOCTYPE html>..."
}
```
If the Groq LLM call fails, the endpoint still sends the computed HTML analytics tables with a fallback `llm_note` and returns `200 OK`. If email delivery fails, `email_sent` is `false` and `message` includes the failure reason alongside the computed `analytics` and `report_html`.

**Error Responses:**
- `400 Bad Request`: Empty file, invalid/missing extension (must be `.csv` or `.xlsx`), malformed file, or dataset exceeding 100,000 rows.
- `401 Unauthorized`: Missing or invalid `X-API-Key`.
- `413 Payload Too Large`: Uploaded file exceeds 10 MB.
- `422 Unprocessable Entity`: Missing required fields or invalid email address format.
- `429 Too Many Requests`: Rate limit exceeded (5 requests/hour per IP).
- `500 Internal Server Error`: Unexpected server error or unconfigured server `API_KEY`.

---

## Interactive API Docs
- **Local Development:** `http://localhost:8000/docs`
