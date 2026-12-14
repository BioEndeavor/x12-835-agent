"""Fixtures shared by the graph tests.

The one that matters is fake_model: build_graph() includes the explain node,
which calls a chat model, so any test that invokes the graph would otherwise
make a real paid API call. Every such test must take this fixture.
"""

from typing import Any

import pytest


class FakeReply:
    """Stands in for a LangChain AIMessage."""

    def __init__(self, content: str) -> None:
        """Hold the content the model would have returned."""
        self.content = content


class FakeModel:
    """Records the prompts it was given and returns a fixed sentence."""

    def __init__(self) -> None:
        """Start with no recorded calls."""
        self.prompts: list[Any] = []

    def invoke(self, messages: Any) -> FakeReply:
        """Record the messages and answer."""
        self.prompts.append(messages)
        return FakeReply("  The payer did not pay this in full.  ")


@pytest.fixture
def fake_model(monkeypatch: pytest.MonkeyPatch) -> FakeModel:
    """Replace the chat model so no test calls an API."""
    model = FakeModel()
    # Accepts the optional per-run model override the API passes.
    monkeypatch.setattr("app.explain_node._model", lambda name=None: model)
    return model


def thread(name: str) -> dict[str, dict[str, str]]:
    """Build the config a checkpointed graph requires.

    Once build_graph() has a checkpointer, invoke() refuses to run without a
    thread_id: it is the key the state is saved under. Each test uses its own
    so saved runs cannot leak between tests.

    Args:
        name: Anything unique to this test.

    Returns:
        The config dict LangGraph expects.
    """
    return {"configurable": {"thread_id": name}}
