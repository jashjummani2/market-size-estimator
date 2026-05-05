"""
LangGraph workflow:

  START → scrape_node → [error?] → END
                      ↓ (ok)
              research_node
                      ↓
               analyze_node
                      ↓
                    END
"""

from langgraph.graph import StateGraph, START, END
from .state import AgentState
from .nodes import scrape_node, research_node, analyze_node


def _route_after_scrape(state: AgentState) -> str:
    return "error" if state.get("error") else "ok"


def build_graph():
    g = StateGraph(AgentState)

    g.add_node("scrape", scrape_node)
    g.add_node("research", research_node)
    g.add_node("analyze", analyze_node)

    g.add_edge(START, "scrape")
    g.add_conditional_edges(
        "scrape",
        _route_after_scrape,
        {"ok": "research", "error": END},
    )
    g.add_edge("research", "analyze")
    g.add_edge("analyze", END)

    return g.compile()


# Module-level singleton — import this in main.py
agent_graph = build_graph()
