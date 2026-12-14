"""Wire the nodes into a graph and compile it.

SPEC F's full flow is:

    parse -> analyse -> needs_review? -> human_review -> explain
          -> draft_appeal -> END

Steps 12 to 15 add it a piece at a time. This file holds only the shape; the
work is in app/graph_nodes.py and the rules are in app/analysis.py and
app/explain.py, neither of which imports LangGraph.
"""

import logging
import sys
from typing import Any

from langgraph.graph import END, START, StateGraph

from app.graph_nodes import (
    ANALYSE,
    EXPLAIN,
    PARSE,
    AgentState,
    analyse_node,
    explain_node,
    parse_node,
    route_after_parse,
)
from app.samples import DEFAULT_SAMPLE


def build_graph() -> Any:
    """Wire the nodes into a graph and compile it.

    Returns:
        A compiled graph. Call .invoke({"sample": "..."}) on it. The explain
        node calls a model, so this needs an API key for MODEL's provider.
    """
    builder = StateGraph(AgentState)
    builder.add_node(PARSE, parse_node)
    builder.add_node(ANALYSE, analyse_node)
    builder.add_node(EXPLAIN, explain_node)
    builder.add_edge(START, PARSE)
    # A conditional edge: the function decides which of these names runs next.
    builder.add_conditional_edges(PARSE, route_after_parse, {ANALYSE: ANALYSE, END: END})
    builder.add_edge(ANALYSE, EXPLAIN)
    builder.add_edge(EXPLAIN, END)
    return builder.compile()


def main() -> None:
    """Run the graph from the command line and print each node as it finishes.

    .stream() yields one update per node, so you can watch the flow instead of
    only seeing the final state. Usage:

        python -m app.graph_agent                     # the default sample
        python -m app.graph_agent sample_01_simple.835
    """
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    sample = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_SAMPLE

    for update in build_graph().stream({"sample": sample}):
        for node, changes in update.items():
            print(f"\n=== node: {node} ===")
            for key, value in changes.items():
                print(f"  {key}: {_short(value)}")
            if "report" in changes:
                print("\n" + changes["report"])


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
