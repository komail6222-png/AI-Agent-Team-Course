"""Temporary AutoGen handoff trial only; AutoGen is not a product dependency."""

import asyncio
from autogen_agentchat.agents import BaseChatAgent
from autogen_agentchat.base import Response
from autogen_agentchat.messages import TextMessage
from autogen_agentchat.conditions import MaxMessageTermination
from autogen_agentchat.teams import RoundRobinGroupChat


class Stub(BaseChatAgent):
    def __init__(self, name):
        super().__init__(name, "Deterministic framework feasibility stub")

    @property
    def produced_message_types(self):
        return (TextMessage,)

    async def on_messages(self, messages, cancellation_token):
        return Response(
            chat_message=TextMessage(content=f"{self.name}: structured handoff received", source=self.name)
        )

    async def on_reset(self, cancellation_token):
        pass


async def main():
    team = RoundRobinGroupChat(
        [Stub("Planning"), Stub("Development"), Stub("Quality")],
        termination_condition=MaxMessageTermination(4),
    )
    result = await team.run(task="approved=true; plan_version=1")
    assert [m.source for m in result.messages] == ["user", "Planning", "Development", "Quality"]
    print("AutoGen trial passed: three-agent round-robin handoff and bounded termination.")


asyncio.run(main())
