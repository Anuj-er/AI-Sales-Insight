# Setup & Installation

## Prerequisites
Ensure the following tools are installed on your system:
- [Docker Engine](https://docs.docker.com/engine/install/) and Docker Compose (`docker compose`)
- Git
- Python 3.11+ and Node.js 20+ (only needed for running outside Docker or running the local MCP server)

You will also need:
1. A secret `API_KEY` string shared between the Next.js server route and the FastAPI backend.
2. A **Groq API Key** from [console.groq.com](https://console.groq.com).
3. A **Resend API Key** from [resend.com](https://resend.com) and a sender address (`SENDER_EMAIL`, or `onboarding@resend.dev` for Resend sandbox testing).

---

## Local Docker Setup

### 1. Clone the Repository
```bash
git clone https://github.com/Anuj-er/AI-Sales-Insight.git
cd AI-Sales-Insight
```

### 2. Configure Environment Variables
```bash
cp .env.example .env
```
Edit `.env` with your keys:
```env
API_KEY=your_secure_api_key_here
GROQ_API_KEY=your_groq_api_key_here
RESEND_API_KEY=your_resend_api_key_here
SENDER_EMAIL=onboarding@resend.dev
ALLOWED_ORIGINS=http://localhost:3000,http://localhost:3001,https://ai-sales-in.vercel.app
NEXT_PUBLIC_API_URL=http://localhost:8000
PORT=8000
```

### 3. Spin Up the Stack
```bash
docker compose up --build -d
```
Or use the helper script:
```bash
./start.sh
```

### 4. Verify Locally
- **Frontend UI:** `http://localhost:3000`
- **Backend Health:** `http://localhost:8000/health`
- **Swagger UI:** `http://localhost:8000/docs`

To stop the stack:
```bash
docker compose down
```

---

## Running Tests Locally

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt pytest flake8
pytest backend/tests -v
```

For the local stdio MCP setup with Claude Desktop, see [backend/README.md](../backend/README.md).
