import hmac
import os

from fastapi import HTTPException, Security, status
from fastapi.security import APIKeyHeader

API_KEY_NAME = "X-API-Key"
api_key_header = APIKeyHeader(name=API_KEY_NAME, auto_error=False)


def validate_api_key_configured() -> str:
    """Ensure API_KEY is set and non-empty; raise RuntimeError on startup if missing."""
    expected = os.getenv("API_KEY", "").strip()
    if not expected:
        raise RuntimeError(
            "API_KEY environment variable is not set. Refusing to start without API_KEY."
        )
    return expected


def get_api_key(api_key_header_val: str | None = Security(api_key_header)) -> str:
    expected_api_key = os.getenv("API_KEY", "").strip()
    if not expected_api_key:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Server API_KEY is not configured.",
        )

    if api_key_header_val and hmac.compare_digest(api_key_header_val.encode(), expected_api_key.encode()):
        return api_key_header_val

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or missing API Key",
    )
