"""Wire the nodes into a graph and compile it.

SPEC F's full flow is:

    parse -> analyse -> needs_review? -> human_review -> explain
          -> draft_appeal -> END

Steps 12 to 15 add it a piece at a time. This file holds only the shape; the
work is in app/graph_nodes.py and the rules are in app/analysis.py and
app/explain.py, neither of which imports LangGraph.
"""

import json
import logging
import sys
from typing import Any

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

from app.explain_node import explain_node
from app.graph_nodes import (
    analyse_node,
    parse_node,
    route_after_analyse,
    route_after_parse,
    route_after_review,
)
from app.graph_state import ANALYSE, EXPLAIN, HUMAN_REVIEW, PARSE, AgentState
from app.review import human_review_node
from app.samples import DEFAULT_SAMPLE


def build_graph(checkpointer: Any | None = None) -> Any:
    """Wire the nodes into a graph and compile it.

    Args:
        checkpointer: Where paused runs are saved. REQUIRED for human review:
            without one, interrupt() has nowhere to store the state and the
            run cannot be resumed. Defaults to an in-memory saver, which is
            fine for a demo and loses everything when the process exits.

    Returns:
        A compiled graph. Call .invoke({"sample": "..."}, config=...) on it.
        The explain node calls a model, so this needs an API key for MODEL's
        provider.
    """
    builder = StateGraph(AgentState)
    builder.add_node(PARSE, parse_node)
    builder.add_node(ANALYSE, analyse_node)
    builder.add_node(HUMAN_REVIEW, human_review_node)
    builder.add_node(EXPLAIN, explain_node)
    builder.add_edge(START, PARSE)
    # Conditional edges: the function returns the name of the next node.
    builder.add_conditional_edges(PARSE, route_after_parse, {ANALYSE: ANALYSE, END: END})
    builder.add_conditional_edges(
        ANALYSE, route_after_analyse, {HUMAN_REVIEW: HUMAN_REVIEW, EXPLAIN: EXPLAIN}
    )
    builder.add_conditional_edges(HUMAN_REVIEW, route_after_review, {EXPLAIN: EXPLAIN, END: END})
    builder.add_edge(EXPLAIN, END)
    return builder.compile(checkpointer=checkpointer or InMemorySaver())


def main() -> None:
    """Run the graph from the command line, pausing for approval if needed.

    .stream() yields one update per node, so you can watch the flow instead of
    only seeing the final state. Usage:

        python -m app.graph_agent                     # the default sample
        python -m app.graph_agent sample_01_simple.835
    """
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    sample = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_SAMPLE
    graph = build_graph()
    # Every run needs a thread id now: it is the key the checkpointer saves
    # under, and the handle used to resume a paused run.
    config = {"configurable": {"thread_id": f"cli-{sample}"}}

    _run(graph, {"sample": sample}, config)
    if graph.get_state(config).interrupts:
        decision = _ask(graph.get_state(config).interrupts[0].value)
        _run(graph, Command(resume=decision), config)


def _run(graph: Any, payload: Any, config: dict[str, Any]) -> None:
    """Stream one pass of the graph and print each node as it finishes."""
    for update in graph.stream(payload, config=config):
        for node, changes in update.items():
            # An interrupt arrives as a tuple of Interrupt objects, not a dict
            # of state changes, so it cannot be printed the same way.
            if node == "__interrupt__":
                continue
            print(f"\n=== node: {node} ===")
            for key, value in changes.items():
                print(f"  {key}: {_short(value)}")
            if "report" in changes:
                print("\n" + changes["report"])


def _ask(request: dict[str, Any]) -> dict[str, Any]:
    """Show the reviewer what is pending and read their decision."""
    print("\n=== AWAITING HUMAN REVIEW ===")
    print(json.dumps(request, indent=2))
    answer = input("\nApprove these next steps? [y/N] ").strip().lower()
    return {"approved": answer in {"y", "yes"}, "note": "decided at the command line"}


def _short(value: Any) -> str:
    """Describe a state value in one line, however big it is."""
    if isinstance(value, tuple | list):
        return f"{len(value)} item(s)"
    if isinstance(value, dict):
        return f"{len(value)} key(s)"
    text = str(value)
    return text if len(text) <= 70 else text[:67] + "..."


if __name__ == "__main__":
    main()
