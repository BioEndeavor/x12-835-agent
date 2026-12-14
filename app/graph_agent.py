"""Wire the nodes into a graph and compile it.

SPEC F's full flow is:

    parse -> analyse -> needs_review? -> human_review -> explain
          -> draft_appeal -> END

Steps 12 to 15 add it a piece at a time. This file holds only the shape; the
work is in app/graph_nodes.py and the rules are in app/analysis.py and
app/explain.py, neither of which imports LangGraph.
"""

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
