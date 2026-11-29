"""Small framework trial: approved handoff, two repairs, terminal failure."""

from typing import TypedDict
from langgraph.graph import StateGraph, START, END


class Trial(TypedDict):
    approved: bool
    repairs: int
    builds: int
    checked: int


def development(state):
    if not state["approved"]:
        raise ValueError("Approval required")
    return {"builds": state["builds"] + 1}


def quality(state):
    return {"checked": state["checked"] + 1}


def repair(state):
    return {"repairs": state["repairs"] + 1}


graph = StateGraph(Trial)
graph.add_node("Development", development)
graph.add_node("Quality", quality)
graph.add_node("repair", repair)
graph.add_edge(START, "Development")
graph.add_edge("Development", "Quality")
graph.add_conditional_edges("Quality", lambda s: "repair" if s["repairs"] < 2 else END)
graph.add_edge("repair", "Development")
workflow = graph.compile()
result = workflow.invoke({"approved": True, "repairs": 0, "builds": 0, "checked": 0})
assert result["builds"] == result["checked"] == 3 and result["repairs"] == 2
try:
    workflow.invoke({"approved": False, "repairs": 0, "builds": 0, "checked": 0})
except ValueError:
    print("LangGraph trial passed: approval guard, structured state, three checks / two repairs.")
else:
    raise AssertionError("Approval bypassed")
