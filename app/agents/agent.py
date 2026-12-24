"""An agent: one role with a fixed system prompt and a fixed list of actions."""

from collections.abc import Sequence
from dataclasses import dataclass

from app.adapters.llm.provider import LLMAnswer, LLMProvider
from app.domain.agent_output import AgentAnswer
from app.domain.step_context import StepOutput
from app.domain.task import TaskConstraints
from app.errors import UnknownActionError
from app.prompts.step_request import build_step_request


@dataclass(frozen=True)
class AgentDefinition:
    name: str
    actions: tuple[str, ...]
    system_prompt: str


class Agent:
    def __init__(self, definition: AgentDefinition, provider: LLMProvider) -> None:
        self._definition = definition
        self._provider = provider

    @property
    def name(self) -> str:
        return self._definition.name

    @property
    def actions(self) -> tuple[str, ...]:
        return self._definition.actions

    async def run(
        self,
        action: str,
        instruction: str,
        constraints: TaskConstraints,
        dependency_outputs: Sequence[StepOutput],
    ) -> LLMAnswer[AgentAnswer]:
        """Makes one LLM call for one step and returns its checked answer."""
        if action not in self.actions:
            raise UnknownActionError(self.name, action)

        return await self._provider.generate_answer(
            system_prompt=self._definition.system_prompt,
            user_prompt=build_step_request(action, instruction, constraints, dependency_outputs),
            answer_type=AgentAnswer,
        )
