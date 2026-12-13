"""Load the sample 835 files in samples/.

One place for finding and reading samples, so the MCP server, both
agents, the API's "Try sample file" button and the tests all resolve
them identically.

The files are synthetic, generated from x12sdk with fixed seeds by
scripts/generate_samples.py. Regenerate with:
    python -m scripts.generate_samples
"""

import logging
from pathlib import Path

from app.config import load_config
from app.models import File
from app.parser import parse

logger = logging.getLogger(__name__)

# Suffix used for sample files. Not .txt, so they are not mistaken for
# documentation, and not .edi, which is ambiguous across X12 types.
SAMPLE_SUFFIX = ".835"

# The sample offered by the frontend's "Try sample file" button: the one
# carrying all four cases spec C names.
DEFAULT_SAMPLE = "sample_03_mixed.835"


def samples_dir() -> Path:
    """Where the sample files live, from config."""
    return load_config().samples_dir


def list_samples() -> list[str]:
    """Names of the available sample files, sorted.

    Returns:
        Filenames, not paths. Empty if the directory is absent, so a
        missing samples/ is not fatal for callers that only offer
        samples as an option.
    """
    directory = samples_dir()
    if not directory.is_dir():
        logger.warning("samples directory not found: %s", directory)
        return []
    return sorted(p.name for p in directory.glob(f"*{SAMPLE_SUFFIX}"))


def read_sample(name: str = DEFAULT_SAMPLE) -> str:
    """Read one sample file's raw text.

    Args:
        name: Filename, e.g. "sample_03_mixed.835". The default is the
            mixed sample, which contains every case we demonstrate.

    Returns:
        The file's contents.

    Raises:
        ValueError: If the name is not a known sample. The message
            lists what is available, because this reaches users through
            an MCP tool and a web API.
    """
    available = list_samples()
    if name not in available:
        raise ValueError(f"unknown sample {name!r}. Available: {', '.join(available) or 'none'}")
    return (samples_dir() / name).read_text()


def load_sample(name: str = DEFAULT_SAMPLE) -> File:
    """Read and parse one sample file.

    Args:
        name: Filename, as for read_sample().

    Returns:
        The parsed File.

    Raises:
        ValueError: If the name is unknown or the file does not parse.
    """
    return parse(read_sample(name))
