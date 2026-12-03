from contextlib import asynccontextmanager
import logging
import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from limiter import limiter
from middleware.auth import validate_api_key_configured
from middleware.upload_limit import UploadBodyLimit
from routes import upload


def _configure_logging() -> None:
    log_level = os.getenv("LOG_LEVEL", "INFO").upper()
    logging.basicConfig(
        level=getattr(logging, log_level, logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )


_configure_logging()
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    validate_api_key_configured()
    if not os.getenv("GROQ_API_KEY", "").strip():
        logger.warning("GROQ_API_KEY is not set; LLM narratives will use table-only fallback.")
    if not os.getenv("RESEND_API_KEY", "").strip():
        logger.warning("RESEND_API_KEY is not set; email delivery will be disabled.")
    logger.info("sales_insight_api_started")
    yield
    logger.info("sales_insight_api_stopped")


app = FastAPI(
    title="Sales Insight Automator API",
    description="API for parsing sales data and generating AI summaries.",
    version="1.0.0",
    lifespan=lifespan,
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.add_middleware(UploadBodyLimit)

# CORS configuration
allowed_origins = [
    origin.strip()
    for origin in os.getenv(
        "ALLOWED_ORIGINS",
        "http://localhost:3000,http://localhost:3001,https://ai-sales-in.vercel.app",
    ).split(",")
    if origin.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(upload.router, prefix="/api")


@app.get("/")
def root():
    return {"status": "Sales Insight Automator API is running"}


@app.get("/health")
def health_check():
    return {"status": "healthy"}
