"""
Gemini API client wrapper with exponential backoff retry for transient errors
(such as HTTP 503 UNAVAILABLE or 429 rate-limit spikes).
"""

import random
import time
from typing import Optional

from google import genai
from google.genai import types
from google.genai.errors import APIError

from src.config import get_gemini_api_key, get_gemini_model

RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


def _is_retryable_error(exc: Exception) -> bool:
    """Determine whether an exception is a transient error worth retrying."""
    if isinstance(exc, (ConnectionError, TimeoutError)):
        return True
    if isinstance(exc, APIError):
        code = getattr(exc, "code", None)
        if code in RETRYABLE_STATUS_CODES:
            return True
        msg = str(exc).upper()
        if any(token in msg for token in ("503", "UNAVAILABLE", "OVERLOADED", "429", "RESOURCE_EXHAUSTED")):
            return True
    return False


def call_gemini(
    prompt: str,
    system_instruction: Optional[str] = None,
    temperature: float = 0.0,
    max_retries: int = 4,
    base_delay: float = 1.5,
) -> str:
    """
    Call Gemini with exponential backoff + jitter on transient failures.
    Uses temperature=0.0 by default for deterministic, reproducible SQL generation.
    """
    client = genai.Client(api_key=get_gemini_api_key())
    model_name = get_gemini_model()

    config = types.GenerateContentConfig(
        system_instruction=system_instruction,
        temperature=temperature,
    )

    last_error: Optional[Exception] = None
    for attempt in range(max_retries + 1):
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=config,
            )
            text = (response.text or "").strip()
            if not text:
                raise RuntimeError("Gemini returned an empty response.")
            return text
        except Exception as exc:
            last_error = exc
            if attempt < max_retries and _is_retryable_error(exc):
                delay = base_delay * (2 ** attempt) + random.uniform(0.0, 0.5)
                print(
                    f"[LLM retry {attempt + 1}/{max_retries}] Transient error ({exc}). "
                    f"Waiting {delay:.1f}s..."
                )
                time.sleep(delay)
                continue
            raise

    raise RuntimeError(f"Gemini call failed after retries: {last_error}")
