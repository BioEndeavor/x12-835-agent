"""Print the installed version of every package the project depends on.

CLAUDE.md requires this: library APIs (LangGraph, MCP, Anthropic) change
often, so we confirm which versions we are actually coding against rather
than trusting requirements.txt to have been applied.

Run with:  python -m app.versions
"""

import logging
import sys
from importlib.metadata import PackageNotFoundError, version

logger = logging.getLogger(__name__)

# Distribution names as they appear on PyPI, in install order.
PACKAGES: tuple[str, ...] = (
    "x12sdk",
    "mcp",
    "anthropic",
    "langchain",
    "langchain-core",
    "langchain-anthropic",
    "langchain-openai",
    "langgraph",
    "langchain-mcp-adapters",
    "fastapi",
    "uvicorn",
    "python-multipart",
    "python-dotenv",
    "pytest",
)

MIN_PYTHON = (3, 11)


def installed_versions() -> dict[str, str]:
    """Look up the installed version of each required package.

    Returns:
        Package name -> version string, or "NOT INSTALLED" if missing.
    """
    found: dict[str, str] = {}
    for name in PACKAGES:
        try:
            found[name] = version(name)
        except PackageNotFoundError:
            found[name] = "NOT INSTALLED"
    return found


def x12sdk_works() -> tuple[bool, str]:
    """Prove x12sdk can generate an 835, not just that it imports.

    A package that imports but cannot build a transaction is useless to
    us, so we generate one file and check it starts with an ISA segment.

    Returns:
        (ok, detail) where detail is the first segment or the error text.
    """
    try:
        from x12sdk.generate import generate_835

        # seed fixes the random data so this check is reproducible.
        text = generate_835(seed=1, claims=1)
    except Exception as exc:  # noqa: BLE001 - we report any failure mode
        return False, f"{type(exc).__name__}: {exc}"

    first_segment = text.split("~", 1)[0]
    if not first_segment.startswith("ISA"):
        return False, f"expected an ISA segment, got: {first_segment[:40]!r}"
    return True, first_segment


def main() -> int:
    """Print the version report. Returns a shell exit code."""
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    py = sys.version_info
    py_ok = (py.major, py.minor) >= MIN_PYTHON
    logger.info(
        "Python %d.%d.%d  %s",
        py.major,
        py.minor,
        py.micro,
        "OK" if py_ok else "TOO OLD (need 3.11+)",
    )
    logger.info("")

    missing = []
    for name, ver in installed_versions().items():
        logger.info("%-26s %s", name, ver)
        if ver == "NOT INSTALLED":
            missing.append(name)

    logger.info("")
    ok, detail = x12sdk_works()
    logger.info("x12sdk 835 smoke test: %s", "PASS" if ok else "FAIL")
    logger.info("  %s", detail)

    if missing:
        logger.info("")
        logger.info("Missing packages: %s", ", ".join(missing))

    return 0 if (py_ok and ok and not missing) else 1


if __name__ == "__main__":
    raise SystemExit(main())
