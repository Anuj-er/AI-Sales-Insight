#!/usr/bin/env bash
set -euo pipefail

if [ $# -lt 1 ]; then
  echo "Usage: $0 <EC2_ELASTIC_IP> [SSH_KEY_PATH]" >&2
  exit 1
fi

EIP="$1"
SSH_KEY="${2:-${SSH_KEY:-$HOME/.ssh/id_ed25519}}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
ENV_FILE="$REPO_ROOT/.env"
REPO_URL="https://github.com/Anuj-er/AI-Sales-Insight.git"
REMOTE_DIR="AI-Sales-Insight"

if [ ! -f "$ENV_FILE" ]; then
  echo "Error: $ENV_FILE not found. Run: cp .env.example .env and fill in your secrets." >&2
  exit 1
fi

SSH_OPTS=(-o StrictHostKeyChecking=accept-new -o ConnectTimeout=10)
if [ -f "$SSH_KEY" ]; then
  SSH_OPTS+=(-i "$SSH_KEY")
fi

echo "Waiting for SSH and Docker on ubuntu@$EIP..."
for i in $(seq 1 24); do
  if ssh "${SSH_OPTS[@]}" "ubuntu@$EIP" "docker compose version >/dev/null 2>&1" 2>/dev/null; then
    echo "Docker and Compose are ready."
    break
  fi
  if [ "$i" -eq 24 ]; then
    echo "Error: Timed out waiting for SSH/Docker on $EIP." >&2
    exit 1
  fi
  sleep 5
done

echo "Cloning or updating $REPO_URL on $EIP..."
ssh "${SSH_OPTS[@]}" "ubuntu@$EIP" bash -s -- "$REPO_URL" "$REMOTE_DIR" <<'REMOTE_GIT'
set -euo pipefail
REPO_URL="$1"
REMOTE_DIR="$2"
if [ -d "$HOME/$REMOTE_DIR/.git" ]; then
  cd "$HOME/$REMOTE_DIR"
  # Fail fast with a clear message if the working tree is dirty
  if ! git diff --quiet || ! git diff --cached --quiet; then
    echo "Error: Working tree in $HOME/$REMOTE_DIR has uncommitted changes." >&2
    echo "Run 'git stash' on the remote or discard changes before deploying." >&2
    exit 1
  fi
  git fetch origin main
  git checkout main
  if ! git pull --ff-only origin main; then
    echo "Error: 'git pull --ff-only' failed — the remote branch has diverged." >&2
    echo "Resolve the conflict on ubuntu@<EIP>:~/$REMOTE_DIR before redeploying." >&2
    exit 1
  fi
else
  git clone "$REPO_URL" "$HOME/$REMOTE_DIR"
fi
REMOTE_GIT

echo "Copying .env to ubuntu@$EIP:~/$REMOTE_DIR/.env..."
scp "${SSH_OPTS[@]}" "$ENV_FILE" "ubuntu@$EIP:~/$REMOTE_DIR/.env"

echo "Starting backend and Caddy with Docker Compose..."
ssh "${SSH_OPTS[@]}" "ubuntu@$EIP" "cd ~/$REMOTE_DIR && docker compose up -d --build backend caddy"

DOMAIN_VAL="$(grep -E '^DOMAIN=' "$ENV_FILE" | head -n1 | cut -d'=' -f2- | tr -d '[:space:]"'\''' || true)"
if [ -n "$DOMAIN_VAL" ]; then
  BACKEND_URL="https://$DOMAIN_VAL"
else
  BACKEND_URL="http://$EIP"
fi

echo "Waiting for GET /health to return 200 OK..."
for i in $(seq 1 24); do
  if [ -n "$DOMAIN_VAL" ]; then
    if curl -fsS --max-time 5 "$BACKEND_URL/health" >/dev/null 2>&1 || \
       curl -fsSk --max-time 5 --resolve "$DOMAIN_VAL:443:$EIP" "$BACKEND_URL/health" >/dev/null 2>&1; then
      echo "Backend health check passed."
      break
    fi
  else
    if curl -fsS --max-time 5 "$BACKEND_URL/health" >/dev/null 2>&1; then
      echo "Backend health check passed."
      break
    fi
  fi

  if [ "$i" -eq 24 ]; then
    echo "Error: Backend /health check did not succeed in time." >&2
    exit 1
  fi
  sleep 5
done

echo ""
echo "=================================================="
echo "Deployment complete!"
echo "Backend URL: $BACKEND_URL"
echo "Health URL:  $BACKEND_URL/health"
echo "API Docs:    $BACKEND_URL/docs"
echo "=================================================="
