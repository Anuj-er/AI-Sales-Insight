import asyncio
import logging

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import EmailStr

from limiter import limiter
from middleware.auth import get_api_key
from services.analytics import (
    MAX_FILE_SIZE_BYTES,
    AnalyticsError,
    FileTooLargeError,
    compute_aggregates,
    load_dataframe,
    validate_file_extension,
)
from services.email_service import build_report_html, send_summary_email
from services.llm_service import LLMServiceError, generate_sales_summary

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Sales Analysis"])

@router.post("/upload")
@limiter.limit("5/hour")
async def upload_sales_data(
    request: Request,
    file: UploadFile = File(...),
    email: EmailStr = Form(...),
    api_key: str = Depends(get_api_key),
):
    recipient = str(email)

    try:
        validate_file_extension(file.filename)
        if file.size is not None and file.size > MAX_FILE_SIZE_BYTES:
            raise FileTooLargeError("File exceeds the maximum allowed size of 10 MiB.")
        content = await file.read(MAX_FILE_SIZE_BYTES + 1)
        df = await asyncio.to_thread(load_dataframe, content, filename=file.filename)
        aggregates = await asyncio.to_thread(compute_aggregates, df)
    except AnalyticsError as exc:
        logger.warning(
            "upload_validation_failed",
            extra={"status_code": exc.status_code, "detail": str(exc)},
        )
        raise HTTPException(status_code=exc.status_code, detail=str(exc))

    summary: str | None = None
    llm_note: str | None = None
    try:
        # generate_sales_summary is synchronous (blocking Groq HTTP + retries).
        # Run it in a thread pool so the async event loop stays unblocked.
        summary = await asyncio.to_thread(generate_sales_summary, df, aggregates=aggregates)
    except LLMServiceError as exc:
        logger.warning("Narrative unavailable: %s", exc)
        llm_note = f"{exc.public_note} The computed sales tables are included."

    report_html = build_report_html(
        aggregates=aggregates,
        summary=summary,
        llm_note=llm_note,
    )

    # send_summary_email is synchronous (blocking httpx.post + retries).
    # Run it in a thread pool so the async event loop stays unblocked.
    email_sent, email_error = await asyncio.to_thread(
        send_summary_email,
        to_email=recipient,
        summary=summary,
        aggregates=aggregates,
        llm_note=llm_note,
        report_html=report_html,
    )

    if not email_sent:
        return {
            "message": f"Analytics computed. {email_error}",
            "email_sent": False,
            "email_error": email_error,
            "summary": summary,
            "llm_note": llm_note,
            "analytics": aggregates,
            "report_html": report_html,
        }

    message = (
        f"Summary generated and sent to {recipient} successfully."
        if summary
        else f"Analytics tables sent to {recipient} (AI narrative unavailable)."
    )
    return {
        "message": message,
        "email_sent": True,
        "summary": summary,
        "llm_note": llm_note,
        "analytics": aggregates,
        "report_html": report_html,
    }
