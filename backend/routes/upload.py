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

_CHUNK_SIZE = 64 * 1024  # 64 KB


async def _read_upload_bounded(request: Request, file: UploadFile) -> bytes:
    """Enforce the 10 MB limit before loading the upload payload into memory."""
    validate_file_extension(file.filename)

    content_length_hdr = request.headers.get("content-length")
    if content_length_hdr:
        try:
            content_length = int(content_length_hdr)
            # Allow modest multipart boundary + form field overhead
            if content_length > MAX_FILE_SIZE_BYTES + (64 * 1024):
                raise FileTooLargeError("File exceeds the maximum allowed size of 10 MB.")
        except ValueError:
            pass

    if getattr(file, "size", None) is not None and file.size > MAX_FILE_SIZE_BYTES:
        raise FileTooLargeError("File exceeds the maximum allowed size of 10 MB.")

    chunks: list[bytes] = []
    total_bytes = 0
    while True:
        chunk = await file.read(_CHUNK_SIZE)
        if not chunk:
            break
        total_bytes += len(chunk)
        if total_bytes > MAX_FILE_SIZE_BYTES:
            raise FileTooLargeError("File exceeds the maximum allowed size of 10 MB.")
        chunks.append(chunk)

    return b"".join(chunks)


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
        content = await _read_upload_bounded(request, file)
        df = load_dataframe(content, filename=file.filename)
        aggregates = compute_aggregates(df)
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
        logger.error("upload_llm_failed", extra={"error": str(exc)})
        llm_note = (
            "AI narrative generation is currently unavailable. "
            "Full computed sales metrics and breakdown tables are included below."
        )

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
            "message": f"Summary generated successfully, but failed to send email. Reason: {email_error}",
            "email_sent": False,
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
