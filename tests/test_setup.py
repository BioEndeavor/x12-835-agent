"""Step 1 tests: the environment is really usable.

These guard the setup itself, so a broken install fails loudly here
rather than confusingly inside the parser or an agent later on.
"""

import sys

from app import config, versions


def test_python_is_new_enough() -> None:
    """x12sdk and langgraph both need 3.11+."""
    assert sys.version_info >= versions.MIN_PYTHON


def test_all_required_packages_installed() -> None:
    """Every package in requirements.txt resolves to a version."""
    missing = [n for n, v in versions.installed_versions().items() if v == "NOT INSTALLED"]
    assert missing == [], f"not installed: {missing}"


def test_x12sdk_can_generate_an_835() -> None:
    """The library works, not merely imports."""
    ok, detail = versions.x12sdk_works()
    assert ok, detail


def test_config_defaults_when_env_is_absent(monkeypatch) -> None:
    """Missing MODEL / REVIEW_THRESHOLD fall back, they do not crash."""
    monkeypatch.delenv("MODEL", raising=False)
    monkeypatch.delenv("REVIEW_THRESHOLD", raising=False)
    cfg = config.load_config()
    assert cfg.model == config.DEFAULT_MODEL
    assert cfg.review_threshold == config.DEFAULT_REVIEW_THRESHOLD


def test_config_reads_env(monkeypatch) -> None:
    """Values set in the environment win over the defaults."""
    monkeypatch.setenv("MODEL", "openai:gpt-test")
    monkeypatch.setenv("REVIEW_THRESHOLD", "1250.5")
    cfg = config.load_config()
    assert cfg.model == "openai:gpt-test"
    assert cfg.review_threshold == 1250.5


def test_config_rejects_a_non_numeric_threshold(monkeypatch) -> None:
    """A typo in .env must be a clear error, not a silent default."""
    monkeypatch.setenv("REVIEW_THRESHOLD", "five hundred")
    try:
        config.load_config()
    except ValueError as exc:
        assert "REVIEW_THRESHOLD" in str(exc)
    else:
        raise AssertionError("expected a ValueError")
