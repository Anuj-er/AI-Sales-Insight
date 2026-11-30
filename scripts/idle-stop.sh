#!/usr/bin/env bash
# Stop this EC2 instance after it has been idle for IDLE_MINUTES.
#
# Idle means: no POST /api/upload in the backend container logs in the
# last IDLE_MINUTES minutes. GET /health does NOT count as activity —
# the Docker healthcheck hits /health every 30s, and the frontend wake
# polling hits it too, so counting health checks would keep the server
# on forever.
#
# A grace period also applies: if the backend container started less
# than IDLE_MINUTES ago, do nothing, so a freshly woken server is never
# stopped before a user has had a chance to upload.
#
# Stopping is done with `shutdown -h now`. On an EC2 instance whose
# shutdown behaviour is "stop" (the default), that stops the instance
# without terminating it, and it can be woken again by the Lambda.
# No AWS credentials or IAM role are needed for this path.
#
# Installed by terraform/user_data.sh as a cron job every 5 minutes.
# Run by hand to test the logic without stopping anything:
#   DRY_RUN=1 ./scripts/idle-stop.sh
set -uo pipefail

IDLE_MINUTES="${IDLE_MINUTES:-20}"
DRY_RUN="${DRY_RUN:-0}"
REPO_DIR="${REPO_DIR:-$HOME/AI-Sales-Insight}"
LOG_TAG="idle-stop"

log() {
  echo "$(date -u '+%Y-%m-%dT%H:%M:%SZ') [$LOG_TAG] $*" >&2
  logger -t "$LOG_TAG" "$*" 2>/dev/null || true
}

if [ ! -f "$REPO_DIR/docker-compose.yml" ]; then
  log "no docker-compose.yml at $REPO_DIR; nothing to stop"
  exit 0
fi

BACKEND_CONTAINER="$(docker compose -f "$REPO_DIR/docker-compose.yml" ps -q backend 2>/dev/null | head -n1)"
if [ -z "$BACKEND_CONTAINER" ]; then
  log "backend container is not running; nothing to stop"
  exit 0
fi

# Grace period: do not stop a container that started recently.
STARTED_AT="$(docker inspect -f '{{.State.StartedAt}}' "$BACKEND_CONTAINER" 2>/dev/null || true)"
if [ -n "$STARTED_AT" ]; then
  STARTED_EPOCH="$(date -d "$STARTED_AT" +%s 2>/dev/null || echo 0)"
  NOW_EPOCH="$(date +%s)"
  AGE_MINUTES=$(( (NOW_EPOCH - STARTED_EPOCH) / 60 ))
  if [ "$AGE_MINUTES" -lt "$IDLE_MINUTES" ]; then
    log "backend started ${AGE_MINUTES}m ago (< ${IDLE_MINUTES}m grace); staying on"
    exit 0
  fi
fi

# Activity check: any upload in the last IDLE_MINUTES?
if docker compose -f "$REPO_DIR/docker-compose.yml" logs --since "${IDLE_MINUTES}m" backend 2>/dev/null | grep -q 'POST /api/upload'; then
  log "upload activity in the last ${IDLE_MINUTES}m; staying on"
  exit 0
fi

log "no upload activity in the last ${IDLE_MINUTES}m; stopping this instance"
if [ "$DRY_RUN" = "1" ]; then
  log "DRY_RUN=1 — would have run: shutdown -h now"
  exit 0
fi

# Stop (not terminate) this instance.
sudo shutdown -h now
