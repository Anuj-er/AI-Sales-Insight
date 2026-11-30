#!/usr/bin/env bash

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "=================================================="
echo "    Sales Insight Automator - Startup Script"
echo "=================================================="

cd "$SCRIPT_DIR"

echo "Checking Docker status..."
if ! docker info > /dev/null 2>&1; then
  echo "Error: Docker is not running. Please start Docker Desktop and try again."
  exit 1
fi

echo "Checking environment variables..."
if [ ! -f .env ]; then
  echo "Warning: .env file not found. Creating from .env.example..."
  cp .env.example .env
  echo "Please edit .env with your API_KEY, GROQ_API_KEY, and RESEND_API_KEY!"
fi

if docker compose version > /dev/null 2>&1; then
  COMPOSE_CMD=(docker compose)
else
  COMPOSE_CMD=(docker-compose)
fi

echo "Cleaning up any existing containers..."
"${COMPOSE_CMD[@]}" down

echo "Building and starting the containers..."
"${COMPOSE_CMD[@]}" up --build -d

echo ""
echo "=================================================="
echo "    Startup Complete!"
echo "=================================================="
echo ""
echo "Frontend:     http://localhost:3000"
echo "Backend Docs: http://localhost:8000/docs"
echo ""
echo "To view logs: ${COMPOSE_CMD[*]} logs -f"
echo "To stop:      ${COMPOSE_CMD[*]} down"
