#!/usr/bin/env bash
# Start the Sales Insight backend + Caddy on EC2 boot.
# Run by the sales-insight.service systemd unit, installed by
# terraform/user_data.sh. Exits quietly if the repo is not there yet
# (first deploy is done by scripts/deploy.sh, which starts the stack
# itself); on every later boot — including after a wake-on-demand start —
# this brings the stack back up with no SSH needed.
set -euo pipefail

REPO_DIR="${REPO_DIR:-$HOME/AI-Sales-Insight}"

if [ ! -f "$REPO_DIR/docker-compose.yml" ]; then
  echo "start-on-boot: no repo at $REPO_DIR yet, skipping" >&2
  exit 0
fi

if [ ! -f "$REPO_DIR/.env" ]; then
  echo "start-on-boot: no .env at $REPO_DIR, skipping" >&2
  exit 0
fi

cd "$REPO_DIR"
# deploy.sh builds the image. A normal wake only needs the existing services.
docker compose up -d backend caddy
