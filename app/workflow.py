"""Explicit LangGraph routing; approvals and checkpoints live in the database."""

from typing import TypedDict

from langgraph.graph import END, START, StateGraph


class WorkflowContext(TypedDict):
    run_id: str
    outcome: str
    resume_tests: bool


def build_graph(service):
    graph = StateGraph(WorkflowContext)
    graph.add_node("Development", lambda s: service.generate(s["run_id"]))
    graph.add_node("Quality", lambda s: service.test(s["run_id"]))
    graph.add_node("Quality_documentation", lambda s: service.document(s["run_id"]))
    graph.add_conditional_edges(START, lambda s: "Quality" if s["resume_tests"] else "Development")
    graph.add_conditional_edges("Development", lambda s: END if s["outcome"] == "blocked" else "Quality")
    graph.add_conditional_edges(
        "Quality",
        lambda s: {
            "repair": "Development",
            "passed": "Quality_documentation",
            "blocked": END,
            "needs_review": END,
        }[s["outcome"]],
    )
    graph.add_edge("Quality_documentation", END)
    return graph.compile()
