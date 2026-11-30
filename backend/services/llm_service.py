import logging
import os
import time
from typing import Any

import pandas as pd
from groq import Groq

from services.analytics import compute_aggregates, format_aggregates_for_prompt

logger = logging.getLogger(__name__)

DEFAULT_GROQ_MODEL = "llama-3.1-8b-instant"


class LLMServiceError(RuntimeError):
    """Raised when the LLM narrative cannot be generated."""


def generate_sales_summary(
    df: pd.DataFrame,
    aggregates: dict[str, Any] | None = None,
    *,
    max_retries: int = 3,
    base_delay: float = 1.0,
) -> str:
    """Generate an executive narrative using Groq with exponential backoff retries."""
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not api_key:
        raise LLMServiceError("GROQ_API_KEY environment variable is not set.")

    if aggregates is None:
        aggregates = compute_aggregates(df)

    client = Groq(api_key=api_key)
    context = format_aggregates_for_prompt(aggregates, df)

    prompt = f"""
You are a senior sales analyst. Summarize the following sales dataset into a professional narrative for executive leadership using the full-dataset metrics below.

{context}

Please provide a concise, insightful summary focusing on key trends, top and bottom performers, category and regional drivers, anomalies/outliers, and actionable recommendations. Keep it executive-ready and strictly grounded in the numbers provided.
"""

    last_error: Exception | None = None
    for attempt in range(1, max_retries + 1):
        try:
            chat_completion = client.chat.completions.create(
                messages=[{"role": "user", "content": prompt}],
                model=DEFAULT_GROQ_MODEL,
            )
            content = (
                chat_completion.choices[0].message.content
                if chat_completion and chat_completion.choices
                else None
            )
            if not content or not content.strip():
                raise LLMServiceError("Groq API returned an empty summary.")
            logger.info(
                "llm_summary_generated",
                extra={"attempt": attempt, "rows": aggregates.get("row_count")},
            )
            return content.strip()
        except Exception as exc:
            last_error = exc
            logger.warning(
                "llm_attempt_failed",
                extra={"attempt": attempt, "max_retries": max_retries, "error": str(exc)},
            )
            if attempt < max_retries:
                time.sleep(base_delay * (2 ** (attempt - 1)))

    raise LLMServiceError(f"Failed to generate summary after {max_retries} attempts: {last_error}") from last_error
