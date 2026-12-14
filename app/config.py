"""Central configuration, loaded once from the environment.

Every tunable value in the project is read here so that no module has to
hard-code a model name, threshold or path. See .env.example for the keys.
"""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

# Load .env from the project root, whatever directory we were started in.
PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")

# Default model if .env does not set one. Kept here, not inline, so the
# string appears exactly once in the codebase.
DEFAULT_MODEL = "anthropic:claude-haiku-5-5"

# Default dollar amount above which a denial needs human sign-off.
DEFAULT_REVIEW_THRESHOLD = 500.0


# Separates provider from model name in MODEL, e.g. "anthropic:claude-...".
MODEL_SEPARATOR = ":"
DEFAULT_PROVIDER = "anthropic"


def split_model_id(model: str) -> tuple[str, str]:
    """Split a "provider:model" string into its two parts.

    MODEL in .env is written in LangChain's form, "anthropic:claude-haiku-5-5",
    because init_chat_model() in Step 13 reads it directly. The raw Anthropic
    SDK wants only the model name, so the custom agent has to strip the prefix.

    Args:
        model: The MODEL value, with or without a provider prefix.

    Returns:
        A pair of (provider, model_name). A string with no separator is
        treated as a bare model name belonging to DEFAULT_PROVIDER, so
        "claude-haiku-5-5" gives ("anthropic", "claude-haiku-5-5").

    Raises:
        ValueError: If model is empty, or either side of the separator is
            blank - "anthropic:" names no model and would fail far away
            from here, inside the API call.
    """
    if not model or model.strip() == "":
        raise ValueError("MODEL is empty")
    model = model.strip()
    if MODEL_SEPARATOR not in model:
        return DEFAULT_PROVIDER, model
    provider, model_name = model.split(MODEL_SEPARATOR, 1)
    if not provider or not model_name:
        raise ValueError(f"MODEL must be 'provider:model', got {model!r}")
    return provider.strip(), model_name.strip()


@dataclass(frozen=True)
class Config:
    """Resolved settings for one run of the app."""

    anthropic_api_key: str | None
    openai_api_key: str | None
    model: str
    review_threshold: float
    samples_dir: Path


def load_config() -> Config:
    """Read settings from the environment.

    Returns:
        A frozen Config. Missing API keys are allowed here and only
        reported when an agent actually needs to call a model, so that
        the parser and tests run without any keys present.

    Raises:
        ValueError: If REVIEW_THRESHOLD is set but is not a number.
    """
    raw_threshold = os.getenv("REVIEW_THRESHOLD")
    if raw_threshold is None or raw_threshold.strip() == "":
        threshold = DEFAULT_REVIEW_THRESHOLD
    else:
        try:
            threshold = float(raw_threshold)
        except ValueError as exc:
            raise ValueError(f"REVIEW_THRESHOLD must be a number, got {raw_threshold!r}") from exc

    return Config(
        anthropic_api_key=os.getenv("ANTHROPIC_API_KEY"),
        openai_api_key=os.getenv("OPENAI_API_KEY"),
        model=os.getenv("MODEL") or DEFAULT_MODEL,
        review_threshold=threshold,
        samples_dir=PROJECT_ROOT / "samples",
    )
