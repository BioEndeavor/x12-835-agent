"""Turn an HTTP upload into 835 text, or say clearly why it cannot.

Kept out of app/main.py so it can be tested without starting a server, and
because the routes should read as routes.

SPEC G: files are processed IN MEMORY ONLY and never written to disk. There
is no tempfile here and no upload directory in the project. The bytes are
read, decoded, checked and handed on as a string.
"""

import logging

from fastapi import UploadFile

from app.samples import DEFAULT_SAMPLE, list_samples, read_sample

logger = logging.getLogger(__name__)

# An 835 is plain text and small - the bundled samples are a few kilobytes.
# A larger upload is a mistake or an attack, and refusing it before decoding
# keeps it from being held in memory at all.
MAX_UPLOAD_BYTES = 5 * 1024 * 1024

# Every 835 begins with an interchange header. Checking for it turns "a
# parser error deep in the file" into "that is not an 835".
X12_PREFIX = "ISA"


def text_from_bytes(raw: bytes, source: str) -> str:
    """Decode uploaded bytes into 835 text, refusing anything that is not one.

    Args:
        raw: The uploaded bytes.
        source: A label for messages, usually the filename.

    Returns:
        The decoded text, with surrounding whitespace stripped.

    Raises:
        ValueError: If the upload is empty, larger than MAX_UPLOAD_BYTES,
            not valid UTF-8, or does not begin with an ISA segment. The
            message is written to be shown to the user.
    """
    # Size first: an oversized upload must be refused before it is decoded
    # into a string twice its size in memory.
    if len(raw) > MAX_UPLOAD_BYTES:
        raise ValueError(f"{source} is too large: the limit is {MAX_UPLOAD_BYTES} bytes.")
    if not raw.strip():
        raise ValueError(f"{source} is empty.")
    try:
        text = raw.decode("utf-8").strip()
    except UnicodeDecodeError as exc:
        # A PDF or an image reaches here. Converting to ValueError keeps the
        # route's single except clause enough, and names the file.
        raise ValueError(f"{source} is not text; an 835 is a plain text file.") from exc
    if not text.startswith(X12_PREFIX):
        raise ValueError(f"{source} does not start with an ISA segment, so it is not an 835.")
    return text


def text_from_sample(name: str | None) -> tuple[str, str]:
    """Read a bundled sample as the analysis input.

    Args:
        name: The sample filename, or None for the default sample.

    Returns:
        A pair of (text, source label).

    Raises:
        ValueError: If the named sample does not exist. The message lists
            the samples that do.
    """
    wanted = name or DEFAULT_SAMPLE
    available = list_samples()
    if wanted not in available:
        raise ValueError(f"No sample called {wanted!r}. Available: {', '.join(available)}.")
    return read_sample(wanted), wanted


async def read_upload(upload: UploadFile | None, sample: str | None) -> tuple[str, str]:
    """Get 835 text from whichever input the caller supplied.

    Reads one byte more than the limit, so an oversized upload is detected
    without reading all of it.

    Args:
        upload: An uploaded file, or None.
        sample: A bundled sample name, used when there is no upload.

    Returns:
        A pair of (text, source label).

    Raises:
        ValueError: With a message meant for the user. The route turns it
            into a 400 in one place.
    """
    if upload is not None and upload.filename:
        raw = await upload.read(MAX_UPLOAD_BYTES + 1)
        return text_from_bytes(raw, upload.filename), upload.filename
    return text_from_sample(sample)
