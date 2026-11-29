# ADR 001 Choose LangGraph for workflow orchestration

Status: accepted on 7 October 2026.

The three-agent SPMP requires structured handoffs, explicit human approval, a loop bounded to two repairs, and durable checkpoints. The user authorized a short feasibility check and immediate selection, without implementing two production frameworks.

## Feasibility evidence

- `uv run python scripts/feasibility_langgraph.py` passed: a typed StateGraph rejected unapproved input and routed an initial build plus exactly two repair/test cycles before termination.
- `uv run --no-project --with autogen-agentchat python scripts/feasibility_autogen.py` passed: three deterministic BaseChatAgent stubs handed off through RoundRobinGroupChat with bounded termination. AutoGen was installed in an isolated uv cache environment for this trial only.

The trials were deliberately narrow, with no live model calls or generated-code execution. They do not constitute performance benchmarks or prove one framework universally superior.

## Decision

Select **LangGraph**. Its state/edge model maps directly to our deterministic approval, Quality and repair transitions, and integrates ordinary Python functions without requiring a conversation-driven team for the controller. AutoGen supports ordered team handoffs, but this particular workflow would still need a separate application state machine and approval/version controls. This is an engineering inference from the trial and documented APIs.

The production graph routes Development, Quality testing and Quality documentation. The latter two nodes are stages of the same Quality agent, not separate agents. Planning runs before the approval boundary. SQLAlchemy/MySQL stores authoritative checkpoints and approval audit records; LangGraph memory is not treated as durable persistence.

Restarting an interrupted execution marks it needs-review rather than automatically repeating unknown side effects. Resuming blocked sandbox checks uses the same persisted source checkpoint and repair count. Single application process and single execution worker are explicit prototype constraints.

Sources: [LangGraph Graph API](https://docs.langchain.com/oss/python/langgraph/graph-api), [AutoGen Teams](https://microsoft.github.io/autogen/stable/user-guide/agentchat-user-guide/tutorial/teams.html).
