"""Central configuration for the Text-to-SQL Data Analyst Agent."""

import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = PROJECT_ROOT / "data" / "ecommerce.db"

# Load local .env if present (does not overwrite existing env vars,
# so Streamlit Cloud secrets bridged into os.environ always take precedence).
load_dotenv(PROJECT_ROOT / ".env", override=False)


def get_gemini_api_key() -> str:
    """Read GEMINI_API_KEY lazily at runtime (supports Streamlit secrets bridging)."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key or api_key == "your_gemini_api_key_here":
        raise ValueError(
            "GEMINI_API_KEY is not set. Add your real key to .env locally "
            "or to Streamlit Secrets when deployed."
        )
    return api_key


def get_gemini_model() -> str:
    """Return the configured Gemini model name."""
    return os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
