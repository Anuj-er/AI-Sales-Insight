import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"

for p in (str(BACKEND_DIR), str(REPO_ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)


@pytest.fixture(autouse=True)
def _default_env(monkeypatch):
    monkeypatch.setenv("API_KEY", "test-api-key")
    # Reset slowapi in-memory counters between tests so rate limit doesn't bleed across tests
    from limiter import limiter

    if hasattr(limiter, "_storage") and hasattr(limiter._storage, "reset"):
        limiter._storage.reset()
